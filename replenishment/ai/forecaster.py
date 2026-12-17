"""DemandForecaster: the seam between OpenBoxes and any source of demand figures."""

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from replenishment.data.demand_repository import DemandRepository
from replenishment.domain.models import HORIZON_MONTHS, DemandEstimate, Source, StockRule

SEASONAL_BASIS = "same 3 months last year"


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
        monthly = self._demand.monthly_averages(location_id, now.date())
        return {
            rule.product_id: DemandEstimate(
                monthly.get(rule.product_id, 0.0) * HORIZON_MONTHS, Source.RULE
            )
            for rule in rules
        }


class SeasonalNaiveForecaster:
    """Second traditional method: the same three months of last year (A3 Table 28, milestone 1).

    Items with less than a year of history, or with a negative quantity in their history,
    get the figure of `fallback` instead.
    """

    def __init__(self, demand: DemandRepository, fallback: DemandForecaster) -> None:
        self._demand = demand
        self._fallback = fallback

    def forecast(
        self, location_id: str, rules: Sequence[StockRule], now: datetime
    ) -> dict[str, DemandEstimate]:
        estimates = self._fallback.forecast(location_id, rules, now)
        last_year = self._demand.same_months_last_year(location_id, now.date(), HORIZON_MONTHS)
        year_ago = f"{now.year - 1:04d}-{now.month:02d}"
        for rule in rules:
            found = last_year.get(rule.product_id)
            if found is None:
                continue
            total, first_month, lowest = found
            if first_month <= year_ago and lowest >= 0:
                estimates[rule.product_id] = DemandEstimate(
                    total, Source.RULE, basis=SEASONAL_BASIS
                )
        return estimates
