"""Backtest gate: a model is activated only if it beats the average on held-out data (REQ-08)."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from replenishment.ai.service_client import ForecastServiceClient
from replenishment.data.demand_repository import DemandRepository
from replenishment.data.event_log import EventLog
from replenishment.data.forecast_repository import ForecastRepository, new_id
from replenishment.domain.models import HORIZON_MONTHS
from replenishment.services.forecast_refresh_job import CHUNK_SIZE

REQUIRED_IMPROVEMENT = 0.10
HELD_OUT_QUARTERS = 2
MONTHS_IN_AVERAGE = 12


class GateNotPassed(Exception):
    """The model was not better enough than the 12-month average."""


@dataclass(frozen=True)
class BacktestScore:
    model_wape: float
    baseline_wape: float
    items: int

    @property
    def passed(self) -> bool:
        return self.model_wape <= (1 - REQUIRED_IMPROVEMENT) * self.baseline_wape


class ModelGate:
    def __init__(
        self,
        demand: DemandRepository,
        forecasts: ForecastRepository,
        client: ForecastServiceClient,
        log: EventLog,
        clock: Callable[[], datetime],
    ) -> None:
        self._demand = demand
        self._forecasts = forecasts
        self._client = client
        self._log = log
        self._clock = clock

    def backtest(self, model_name: str, location_id: str) -> BacktestScore:
        """Hide the last quarters, forecast them, and compare with what really happened."""
        histories = self._demand.monthly_history(location_id, self._clock().date())
        model_error = baseline_error = actual_total = 0.0
        items = 0
        for quarter in range(1, HELD_OUT_QUARTERS + 1):
            cut = quarter * HORIZON_MONTHS
            past = {p: h[:-cut] for p, h in histories.items() if len(h) > cut}
            for start in range(0, len(past), CHUNK_SIZE):
                chunk = dict(list(past.items())[start : start + CHUNK_SIZE])
                answer = self._client.forecast_batch(
                    new_id(), model_name, HORIZON_MONTHS, location_id, chunk
                )
                for forecast in answer.forecasts:
                    seen = past[forecast.product_id]
                    end = len(seen) + HORIZON_MONTHS
                    actual = sum(histories[forecast.product_id][len(seen) : end])
                    average = sum(seen[-MONTHS_IN_AVERAGE:]) / MONTHS_IN_AVERAGE
                    model_error += abs(forecast.quantity - actual)
                    baseline_error += abs(average * HORIZON_MONTHS - actual)
                    actual_total += actual
                    items += 1
        if not actual_total:
            raise GateNotPassed("not enough history to test the model")
        return BacktestScore(model_error / actual_total, baseline_error / actual_total, items)

    def activate(self, model_name: str, location_id: str) -> BacktestScore:
        """Test the model, store the score, and switch it on only if it passed."""
        score = self.backtest(model_name, location_id)
        self._forecasts.save_backtest(
            model_name, score.model_wape, score.baseline_wape, self._clock()
        )
        self._log.write("model_gate", model_version=model_name, passed=score.passed,
                        model_wape=round(score.model_wape, 4),
                        baseline_wape=round(score.baseline_wape, 4))
        if not score.passed:
            raise GateNotPassed(
                f"{model_name}: WAPE {score.model_wape:.1%} against {score.baseline_wape:.1%} "
                f"for the average; at least {REQUIRED_IMPROVEMENT:.0%} better is required"
            )
        self._forecasts.activate(model_name)
        return score
