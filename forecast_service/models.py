"""Forecasting models behind one small interface, so a model can be added or swapped by name."""

import warnings
from dataclasses import dataclass
from typing import Protocol

import numpy as np
from statsmodels.tsa.forecasting.theta import ThetaModel
from statsmodels.tsa.holtwinters import ExponentialSmoothing

SEASON = 12
MIN_MONTHS_FOR_SEASON = 36
INTERVAL_COVERAGE = 0.80
SIMULATED_PATHS = 500


class ForecastError(Exception):
    """The model could not produce a usable forecast for this series."""


@dataclass(frozen=True)
class ModelForecast:
    """Total demand over the horizon, with the limits of the 80% interval."""

    total: float
    lower: float
    upper: float
    detail: str


class ForecastModel(Protocol):
    """Contract every model must meet. Nothing outside this file depends on statsmodels."""

    name: str

    def forecast(self, history: np.ndarray, horizon: int) -> ModelForecast: ...


class EtsModel:
    """Exponential smoothing. The form (level, trend, season) is picked per item by AIC."""

    name = "ets-v1"

    def __init__(self, seed: int = 42) -> None:
        self._seed = seed

    @staticmethod
    def _candidates(history: np.ndarray) -> list[tuple[str, dict]]:
        forms: list[tuple[str, dict]] = [
            ("simple", {"trend": None}),
            ("damped trend", {"trend": "add", "damped_trend": True}),
        ]
        if history.size >= MIN_MONTHS_FOR_SEASON:
            seasonal = {"trend": "add", "damped_trend": True, "seasonal_periods": SEASON}
            forms.append(("damped trend + additive season", {**seasonal, "seasonal": "add"}))
            if (history > 0).all():
                forms.append(
                    ("damped trend + multiplicative season", {**seasonal, "seasonal": "mul"})
                )
        return forms

    def forecast(self, history: np.ndarray, horizon: int) -> ModelForecast:
        best, best_name = None, ""
        for form_name, options in self._candidates(history):
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    fitted = ExponentialSmoothing(
                        history, initialization_method="estimated", **options
                    ).fit()
            except (ValueError, FloatingPointError, np.linalg.LinAlgError):
                continue
            if np.isfinite(fitted.aic) and (best is None or fitted.aic < best.aic):
                best, best_name = fitted, form_name
        if best is None:
            raise ForecastError("no ETS form could be fitted")

        total = float(np.sum(best.forecast(horizon)))
        paths = best.simulate(
            horizon, repetitions=SIMULATED_PATHS, error="add", random_state=self._seed
        )
        totals = np.asarray(paths).reshape(horizon, -1).sum(axis=0)
        tail = (1 - INTERVAL_COVERAGE) / 2
        lower, upper = np.quantile(totals, [tail, 1 - tail])
        return _bounded(total, float(lower), float(upper), best_name)


class ThetaForecastModel:
    """Theta method. A second real provider, used to prove that the model can be swapped."""

    name = "theta-v1"

    def forecast(self, history: np.ndarray, horizon: int) -> ModelForecast:
        seasonal = history.size >= MIN_MONTHS_FOR_SEASON
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                fitted = ThetaModel(
                    history,
                    period=SEASON,
                    deseasonalize=seasonal,
                    method="additive",
                ).fit()
                limits = fitted.prediction_intervals(horizon, alpha=1 - INTERVAL_COVERAGE)
                total = float(np.sum(fitted.forecast(horizon)))
        except (ValueError, FloatingPointError, np.linalg.LinAlgError) as error:
            raise ForecastError("theta model could not be fitted") from error
        half_widths = (limits["upper"] - limits["lower"]).to_numpy() / 2
        # Monthly errors treated as independent, so half widths add in quadrature.
        half = float(np.sqrt(np.sum(half_widths**2)))
        return _bounded(total, total - half, total + half, "theta")


def _bounded(total: float, lower: float, upper: float, detail: str) -> ModelForecast:
    """Demand cannot be negative, and the forecast must sit inside its own interval."""
    if not np.isfinite([total, lower, upper]).all():
        raise ForecastError("model returned a non-finite number")
    total = max(total, 0.0)
    return ModelForecast(total, min(max(lower, 0.0), total), max(upper, total), detail)


def build_registry(seed: int = 42) -> dict[str, ForecastModel]:
    """All models the service offers, by version name."""
    models: list[ForecastModel] = [EtsModel(seed), ThetaForecastModel()]
    return {model.name: model for model in models}
