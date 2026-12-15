"""Deterministic ordering rules. The model never computes an order quantity (REQ-06)."""

import math

from replenishment.domain.models import DAYS_PER_MONTH, HORIZON_MONTHS, DemandEstimate

HORIZON_DAYS = HORIZON_MONTHS * DAYS_PER_MONTH


def quantity_to_order(target: float | None, available: int) -> int | None:
    """OpenBoxes rule: max(0, target - available); None when no target is set."""
    if target is None:
        return None
    return max(math.ceil(target - available), 0)


def target_stock(estimate: DemandEstimate, lead_time_days: int, review_period_days: int) -> float:
    """Expected demand until the next delivery can arrive, plus safety stock.

    Safety stock is the upper half of the 80% interval. Forecast error grows with the square
    root of time, so the half width is scaled that way.
    """
    share = (lead_time_days + review_period_days) / HORIZON_DAYS
    upper = estimate.upper if estimate.upper is not None else estimate.quantity
    safety = max(upper - estimate.quantity, 0.0) * math.sqrt(share)
    return estimate.quantity * share + safety
