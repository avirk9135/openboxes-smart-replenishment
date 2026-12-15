"""ForecastRefreshJob: the nightly batch that asks the Forecast Service for new forecasts."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from replenishment.ai.service_client import ForecastServiceClient, ForecastServiceError, in_chunks
from replenishment.data.demand_repository import DemandRepository
from replenishment.data.event_log import EventLog
from replenishment.data.forecast_repository import ForecastRepository, new_id
from replenishment.data.stock_repository import StockRepository
from replenishment.domain.models import (
    DAYS_PER_MONTH,
    HORIZON_MONTHS,
    ForecastResult,
    ForecastStatus,
)
from replenishment.rules import guardrail
from replenishment.rules.input_validation import InputError, check_history

VALID_FOR = timedelta(hours=36)
RETENTION = timedelta(days=730)
SAME_FORECAST_TOLERANCE = 0.01
NOT_MODELLED = frozenset({"INTERMITTENT", "LUMPY", "INSUFFICIENT_HISTORY"})
REVIEWED = frozenset({ForecastStatus.ACCEPTED, ForecastStatus.EDITED, ForecastStatus.REJECTED})


@dataclass(frozen=True)
class RunSummary:
    status: str
    processed: int
    failed: int
    error: str


class ForecastRefreshJob:
    def __init__(
        self,
        stock: StockRepository,
        demand: DemandRepository,
        forecasts: ForecastRepository,
        client: ForecastServiceClient,
        log: EventLog,
        clock: Callable[[], datetime],
        limits: guardrail.GuardrailLimits | None = None,
    ) -> None:
        self._stock = stock
        self._demand = demand
        self._forecasts = forecasts
        self._client = client
        self._log = log
        self._clock = clock
        self._limits = limits or guardrail.GuardrailLimits()

    def run(self, location_id: str, only_product: str | None = None) -> RunSummary:
        """Refresh every AI_ASSISTED item of a depot, or one item when regenerating."""
        now = self._clock()
        model = self._forecasts.active_model()
        if model is None:
            reason = "no model has passed the backtest gate"
            run_id = self._forecasts.start_run(None, location_id, now)
            self._forecasts.finish_run(run_id, "FAILED", 0, 0, reason, now)
            self._log.write("run_skipped", run_id=run_id, reason=reason)
            return RunSummary("FAILED", 0, 0, reason)
        run_id = self._forecasts.start_run(model["id"], location_id, now)
        rows, errors = [], []
        histories = self._histories(location_id, only_product, now)
        ready = {}
        for product_id, history in histories.items():
            try:
                if history:
                    check_history(history)
                    ready[product_id] = history
                else:
                    rows.append(self._average_row(product_id, "INSUFFICIENT_HISTORY"))
            except InputError as error:
                errors.append(str(error))
                self._log.write("input_rejected", run_id=run_id, product_id=product_id,
                                reason=str(error))
        for chunk in in_chunks(ready):
            chunk_rows, chunk_errors = self._forecast_chunk(run_id, model["name"], location_id,
                                                            chunk)
            rows += chunk_rows
            errors += chunk_errors

        shared = {
            "location_id": location_id,
            "model_version_id": model["id"],
            "run_id": run_id,
            "horizon_days": HORIZON_MONTHS * DAYS_PER_MONTH,
            "expires_at": (now + VALID_FOR).isoformat(),
            "date_created": now.isoformat(),
        }
        previous = self._forecasts.latest_valid(location_id, now)
        new_rows = []
        for row in rows:
            old = previous.get(row["product_id"])
            if only_product is None and _decision_still_applies(old, row, model["name"]):
                self._forecasts.renew(old["id"], now + VALID_FOR)
            else:
                new_rows.append({"id": new_id(), **shared, **row})
        self._forecasts.save_forecasts(new_rows)

        failed = len(histories) - len(rows)
        status = "SUCCESS" if not failed else "PARTIAL" if rows else "FAILED"
        summary = RunSummary(status, len(rows), failed, "; ".join(sorted(set(errors))))
        self._forecasts.finish_run(run_id, status, summary.processed, failed, summary.error,
                                   self._clock())
        self._log.write("run_finished", run_id=run_id, status=status, processed=len(rows),
                        failed=failed, error=summary.error)
        return summary

    def purge(self) -> int:
        """Delete forecasts older than the retention period."""
        return self._forecasts.purge_before(self._clock() - RETENTION)

    def _histories(self, location_id, only_product, now) -> dict[str, list[float]]:
        wanted = [
            rule.product_id
            for rule in self._stock.stock_rules(location_id, now.date())
            if rule.forecast_mode == "AI_ASSISTED" and only_product in (None, rule.product_id)
        ]
        history = self._demand.monthly_history(location_id, now.date())
        return {product_id: history.get(product_id, []) for product_id in wanted}

    def _forecast_chunk(self, run_id, model_name, location_id, chunk):
        """Call the service for one chunk; a failure here never stops the other chunks."""
        request_id = new_id()
        try:
            result = self._client.forecast_batch(
                request_id, model_name, HORIZON_MONTHS, location_id, chunk
            )
        except ForecastServiceError as error:
            self._log.write("ai_call_failed", request_id=request_id, run_id=run_id,
                            kind=error.kind, reason=str(error), items=len(chunk))
            return [], [str(error)]
        rows, errors = [], []
        for forecast in result.forecasts:
            if forecast.product_id in chunk:
                rows.append(self._model_row(request_id, forecast, chunk[forecast.product_id],
                                            model_name))
        for failure in result.failures:
            if failure.product_id in chunk and failure.demand_class in NOT_MODELLED:
                rows.append(self._average_row(failure.product_id, failure.demand_class))
            else:
                errors.append(failure.reason)
                self._log.write("item_failed", request_id=request_id, run_id=run_id,
                                product_id=failure.product_id, reason=failure.reason)
        return rows, errors

    def _model_row(self, request_id, forecast: ForecastResult, history, model_name) -> dict:
        verdict = guardrail.check(forecast, peak_quarter(history), model_name, self._limits)
        self._log.write(
            "ai_forecast",
            request_id=request_id,
            product_id=forecast.product_id,
            input=history,
            output={"quantity": forecast.quantity, "lower": forecast.lower,
                    "upper": forecast.upper, "demand_class": forecast.demand_class},
            confidence=round(verdict.confidence, 3),
            latency_ms=forecast.latency_ms,
            model_version=forecast.model_version,
            status=verdict.status,
            flags=verdict.flags,
        )
        return {
            "product_id": forecast.product_id,
            "demand_class": forecast.demand_class,
            "method": "MODEL",
            "quantity_forecast": forecast.quantity,
            "lower_80": forecast.lower,
            "upper_80": forecast.upper,
            "confidence_score": verdict.confidence,
            "validation_flags": ",".join(verdict.flags),
            "status": verdict.status,
        }

    @staticmethod
    def _average_row(product_id: str, demand_class: str) -> dict:
        return {
            "product_id": product_id,
            "demand_class": demand_class,
            "method": "AVERAGE",
            "quantity_forecast": None,
            "lower_80": None,
            "upper_80": None,
            "confidence_score": None,
            "validation_flags": "",
            "status": ForecastStatus.AUTO_ACCEPTED,
        }


def peak_quarter(history: list[float]) -> float:
    """Highest total of any three months in a row."""
    last_start = max(len(history) - HORIZON_MONTHS, 0)
    return max(sum(history[i : i + HORIZON_MONTHS]) for i in range(last_start + 1))


def _decision_still_applies(old, new: dict, model_name: str) -> bool:
    """Keep a reviewer's decision while the model still says the same thing."""
    if old is None or old["status"] not in REVIEWED or new["quantity_forecast"] is None:
        return False
    gap = abs(new["quantity_forecast"] - old["quantity_forecast"])
    unchanged = gap <= SAME_FORECAST_TOLERANCE * max(old["quantity_forecast"], 1.0)
    return old["model_version"] == model_name and unchanged
