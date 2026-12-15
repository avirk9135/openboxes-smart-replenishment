"""Adapter that serves stored, checked forecasts and falls back to the average."""

import sqlite3
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime

from replenishment.ai.forecaster import DemandForecaster
from replenishment.data.forecast_repository import ForecastRepository
from replenishment.domain.models import DemandEstimate, ForecastStatus, Source, StockRule

USABLE = (ForecastStatus.AUTO_ACCEPTED, ForecastStatus.ACCEPTED)


class MlDemandForecaster:
    """Never calls the model: it reads demand_forecast, so a dead service cannot block a page."""

    def __init__(self, forecasts: ForecastRepository, fallback: DemandForecaster) -> None:
        self._forecasts = forecasts
        self._fallback = fallback

    def forecast(
        self, location_id: str, rules: Sequence[StockRule], now: datetime
    ) -> dict[str, DemandEstimate]:
        estimates = self._fallback.forecast(location_id, rules, now)
        stored = self._forecasts.latest_valid(location_id, now)
        for rule in rules:
            if rule.forecast_mode == "AI_ASSISTED":
                average = estimates[rule.product_id]
                estimates[rule.product_id] = _choose(stored.get(rule.product_id), average)
        return estimates


def _choose(row: sqlite3.Row | None, average: DemandEstimate) -> DemandEstimate:
    """Use the stored forecast only when its status allows it."""
    if row is None:
        return replace(average, source=Source.AI_UNAVAILABLE)
    details = {
        "lower": row["lower_80"],
        "upper": row["upper_80"],
        "confidence": row["confidence_score"],
        "demand_class": row["demand_class"],
        "model_version": row["model_version"],
        "forecast_id": row["id"],
    }
    if row["method"] == "AVERAGE":
        return replace(average, demand_class=row["demand_class"])
    if row["status"] in USABLE:
        return DemandEstimate(row["quantity_forecast"], Source.AI, **details)
    if row["status"] == ForecastStatus.EDITED:
        return DemandEstimate(row["quantity_final"], Source.EDITED, **details)
    if row["status"] == ForecastStatus.REJECTED:
        return replace(average, **details)
    return replace(average, source=Source.AWAITING_REVIEW, **details)
