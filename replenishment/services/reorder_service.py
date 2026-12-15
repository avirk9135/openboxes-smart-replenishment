"""The reorder part of OpenBoxes' DashboardService, now fed by a DemandForecaster."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from replenishment.ai.forecaster import DemandForecaster
from replenishment.data.demand_repository import DemandRepository
from replenishment.data.stock_repository import StockRepository
from replenishment.domain.models import ReorderLine, StockRule
from replenishment.rules.reorder import quantity_to_order, target_stock


@dataclass(frozen=True)
class ReportFilter:
    category: str = ""
    source: str = ""
    below_reorder_only: bool = False


class ReorderService:
    def __init__(
        self,
        stock: StockRepository,
        demand: DemandRepository,
        forecaster: DemandForecaster,
        clock: Callable[[], datetime],
    ) -> None:
        self._stock = stock
        self._demand = demand
        self._forecaster = forecaster
        self._clock = clock

    def reorder_report(
        self, location_id: str, chosen: ReportFilter | None = None
    ) -> list[ReorderLine]:
        """Every stocked product with the old and the new quantity to order side by side."""
        chosen = chosen or ReportFilter()
        now = self._clock()
        rules = [
            rule
            for rule in self._stock.stock_rules(location_id, now.date())
            if chosen.category in ("", rule.category)
            and not (chosen.below_reorder_only and not _below_reorder(rule))
        ]
        estimates = self._forecaster.forecast(location_id, rules, now)
        averages = self._demand.monthly_averages(location_id, now.date())
        lines = []
        for rule in rules:
            estimate = estimates[rule.product_id]
            if chosen.source not in ("", estimate.source):
                continue
            monthly = averages.get(rule.product_id, 0.0)
            by_forecast = None
            if estimate.is_model_based:
                target = target_stock(estimate, rule.lead_time_days, rule.review_period_days)
                by_forecast = quantity_to_order(target, rule.available)
            by_max = quantity_to_order(rule.max_quantity, rule.available)
            lines.append(ReorderLine(rule, monthly, estimate, by_max, by_forecast))
        return lines


def _below_reorder(rule: StockRule) -> bool:
    return rule.reorder_quantity is not None and rule.available <= rule.reorder_quantity
