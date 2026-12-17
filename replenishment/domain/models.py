"""Plain data types shared by the layers. No SQL, no HTTP, no model code."""

from dataclasses import dataclass, field
from enum import StrEnum

HORIZON_MONTHS = 3
DAYS_PER_MONTH = 30


class Source(StrEnum):
    """Label shown next to every demand figure (SourceBadge in Assignment 2)."""

    AI = "AI forecast"
    RULE = "Rule-based"
    EDITED = "Edited by reviewer"
    AI_UNAVAILABLE = "Rule-based (AI unavailable)"
    AWAITING_REVIEW = "Rule-based (waiting for review)"


class ForecastStatus(StrEnum):
    AUTO_ACCEPTED = "AUTO_ACCEPTED"
    PENDING_REVIEW = "PENDING_REVIEW"
    REJECTED_BY_RULE = "REJECTED_BY_RULE"
    ACCEPTED = "ACCEPTED"
    EDITED = "EDITED"
    REJECTED = "REJECTED"


class ReviewAction(StrEnum):
    ACCEPT = "ACCEPT"
    EDIT = "EDIT"
    REJECT = "REJECT"
    REGENERATE = "REGENERATE"


class ForecastMode(StrEnum):
    """inventory_level.forecast_mode: which figure the report may use for this item."""

    AVERAGE = "AVERAGE"
    AI_ASSISTED = "AI_ASSISTED"


class Role(StrEnum):
    ASSISTANT = "ROLE_ASSISTANT"
    MANAGER = "ROLE_MANAGER"
    REVIEWER = "ROLE_REPLENISHMENT_REVIEWER"
    ADMIN = "ROLE_ADMIN"


@dataclass(frozen=True)
class DemandEstimate:
    """What every DemandForecaster returns: demand over the horizon and where it came from."""

    quantity: float
    source: Source
    lower: float | None = None
    upper: float | None = None
    confidence: float | None = None
    demand_class: str | None = None
    model_version: str | None = None
    forecast_id: str | None = None
    basis: str = "12-month average"

    @property
    def is_model_based(self) -> bool:
        return self.source in (Source.AI, Source.EDITED)


@dataclass(frozen=True)
class ForecastResult:
    """One model answer after it crossed the HTTP boundary; not yet trusted."""

    product_id: str
    location_id: str
    demand_class: str
    quantity: float
    lower: float
    upper: float
    model_version: str
    latency_ms: float


@dataclass(frozen=True)
class ItemFailure:
    product_id: str
    demand_class: str | None
    reason: str


@dataclass(frozen=True)
class BatchResult:
    forecasts: list[ForecastResult] = field(default_factory=list)
    failures: list[ItemFailure] = field(default_factory=list)


@dataclass(frozen=True)
class RunSummary:
    """Outcome of one forecast run."""

    status: str
    processed: int
    failed: int
    error: str


@dataclass(frozen=True)
class StockRule:
    """One inventory_level row joined to its product and current usable stock."""

    product_id: str
    product_code: str
    product_name: str
    category: str
    min_quantity: int | None
    reorder_quantity: int | None
    max_quantity: int | None
    lead_time_days: int
    review_period_days: int
    forecast_mode: str
    available: int


@dataclass(frozen=True)
class ReorderLine:
    """One row of the Reorder Report."""

    rule: StockRule
    monthly_average: float
    estimate: DemandEstimate
    quantity_by_max: int | None
    quantity_by_forecast: int | None

    @property
    def suggested_quantity(self) -> int | None:
        if self.estimate.is_model_based:
            return self.quantity_by_forecast
        return self.quantity_by_max


@dataclass(frozen=True)
class ReviewCommand:
    forecast_id: str
    action: ReviewAction
    quantity: float | None = None
    reason_code: str | None = None
    comment: str | None = None
    useful: bool | None = None


@dataclass(frozen=True)
class InventoryLevelCommand:
    """New values for one inventory_level row, entered on S09."""

    product_id: str
    min_quantity: int | None
    reorder_quantity: int | None
    max_quantity: int | None
    lead_time_days: int
    review_period_days: int
    forecast_mode: ForecastMode
