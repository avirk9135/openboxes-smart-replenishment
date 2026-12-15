"""HTTP entry point of the Forecast Service."""

import hmac
import os
import time

import numpy as np
from fastapi import Depends, FastAPI, Header, HTTPException

from forecast_service.classifier import FORECASTABLE, classify
from forecast_service.models import ForecastError, ForecastModel, build_registry
from forecast_service.schema import (
    BatchRequest,
    BatchResponse,
    ForecastOut,
    ItemError,
    SeriesIn,
)


def forecast_one(series: SeriesIn, model: ForecastModel, horizon: int) -> ForecastOut | ItemError:
    """Classify one item and, if its demand is regular enough, forecast it."""
    started = time.perf_counter()
    history = np.asarray(series.monthly_demand, dtype=float)
    ids = {"product_id": series.product_id, "location_id": series.location_id}
    if not np.isfinite(history).all() or (history < 0).any():
        return ItemError(**ids, demand_class=None, reason="negative or non-finite demand")
    demand_class = classify(history)
    if demand_class not in FORECASTABLE:
        return ItemError(**ids, demand_class=demand_class, reason="not modelled by design")
    try:
        result = model.forecast(history, horizon)
    except ForecastError as error:
        return ItemError(**ids, demand_class=demand_class, reason=str(error))
    return ForecastOut(
        **ids,
        demand_class=demand_class,
        quantity_forecast=round(result.total, 2),
        lower_80=round(result.lower, 2),
        upper_80=round(result.upper, 2),
        model_version=model.name,
        model_detail=result.detail,
        latency_ms=round((time.perf_counter() - started) * 1000, 2),
    )


def create_app(api_key: str, seed: int = 42) -> FastAPI:
    """Build the service. The key is passed in, so tests never need the real one."""
    if not api_key:
        raise RuntimeError("FORECAST_API_KEY is not set")
    app = FastAPI(title="OpenBoxes Forecast Service", version="1.0.0")
    registry = build_registry(seed)

    def require_key(x_forecast_key: str = Header(default="")) -> None:
        if not hmac.compare_digest(x_forecast_key.encode(), api_key.encode()):
            raise HTTPException(status_code=401, detail="invalid credentials")

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "models": sorted(registry)}

    @app.post("/forecast/batch", dependencies=[Depends(require_key)])
    def forecast_batch(batch: BatchRequest) -> BatchResponse:
        model = registry.get(batch.model_version)
        if model is None:
            raise HTTPException(status_code=404, detail="unknown model version")
        results = [forecast_one(item, model, batch.horizon_months) for item in batch.series]
        return BatchResponse(
            request_id=batch.request_id,
            forecasts=[r for r in results if isinstance(r, ForecastOut)],
            errors=[r for r in results if isinstance(r, ItemError)],
        )

    return app


def app_from_environment() -> FastAPI:
    """Factory used by uvicorn (see README)."""
    return create_app(
        os.environ.get("FORECAST_API_KEY", ""), int(os.environ.get("FORECAST_SEED", "42"))
    )
