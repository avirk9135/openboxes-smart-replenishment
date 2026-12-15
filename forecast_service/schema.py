"""JSON contract between OpenBoxes and the Forecast Service.

Only identifiers and numbers are allowed. Unknown fields are refused, so a name, e-mail
address or note cannot be sent by accident (REQ-10).
"""

from pydantic import BaseModel, ConfigDict, Field

ID_PATTERN = r"^[A-Za-z0-9_-]{1,36}$"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", protected_namespaces=())


class SeriesIn(_Strict):
    product_id: str = Field(pattern=ID_PATTERN)
    location_id: str = Field(pattern=ID_PATTERN)
    monthly_demand: list[float] = Field(max_length=600)


class BatchRequest(_Strict):
    request_id: str = Field(pattern=ID_PATTERN)
    model_version: str = Field(max_length=64)
    horizon_months: int = Field(ge=1, le=12)
    series: list[SeriesIn] = Field(min_length=1, max_length=200)


class ForecastOut(_Strict):
    product_id: str
    location_id: str
    demand_class: str
    quantity_forecast: float
    lower_80: float
    upper_80: float
    model_version: str
    model_detail: str
    latency_ms: float


class ItemError(_Strict):
    product_id: str
    location_id: str
    demand_class: str | None
    reason: str


class BatchResponse(_Strict):
    request_id: str
    forecasts: list[ForecastOut]
    errors: list[ItemError]
