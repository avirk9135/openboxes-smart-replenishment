"""DemandForecaster: the seam between OpenBoxes and any source of demand figures."""

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from replenishment.data.demand_repository import DemandRepository
from replenishment.domain.models import HORIZON_MONTHS, DemandEstimate, Source, StockRule


class DemandForecaster(Protocol):
    """Callers depend on this and never on SQL, HTTP or a model."""

    def forecast(
        self, location_id: str, rules: Sequence[StockRule], now: datetime
    ) -> dict[str, DemandEstimate]: ...


class AverageDemandForecaster:
    """The traditional method: OpenBoxes' 12-month average, moved behind the interface."""

    def __init__(self, demand: DemandRepository) -> None:
        self._demand = demand

    def forecast(
        self, location_id: str, rules: Sequence[StockRule], now: datetime
    ) -> dict[str, DemandEstimate]:
        estimates = {}
        for rule in rules:
            monthly = self._demand.monthly_average(location_id, rule.product_id, now.date())
            estimates[rule.product_id] = DemandEstimate(monthly * HORIZON_MONTHS, Source.RULE)
        return estimates
