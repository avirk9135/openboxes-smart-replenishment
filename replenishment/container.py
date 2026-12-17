"""Composition root: the only place that decides which implementation is used."""

from collections.abc import Callable
from datetime import datetime

from replenishment.ai.forecaster import (
    AverageDemandForecaster,
    DemandForecaster,
    SeasonalNaiveForecaster,
)
from replenishment.ai.ml_forecaster import MlDemandForecaster
from replenishment.ai.service_client import ForecastServiceClient
from replenishment.config.settings import Settings
from replenishment.data.database import Database
from replenishment.data.demand_repository import DemandRepository
from replenishment.data.event_log import EventLog
from replenishment.data.forecast_repository import ForecastRepository
from replenishment.data.inventory_level_repository import InventoryLevelRepository
from replenishment.data.stock_repository import StockRepository
from replenishment.services.forecast_refresh_job import ForecastRefreshJob
from replenishment.services.inventory_level_service import InventoryLevelService
from replenishment.services.model_gate import ModelGate
from replenishment.services.reorder_service import ReorderService
from replenishment.services.review_service import ReviewService


class Container:
    """Builds the object graph from settings (the role resources.groovy plays in OpenBoxes)."""

    def __init__(self, settings: Settings, clock: Callable[[], datetime] = datetime.now) -> None:
        self.settings = settings
        self.clock = clock
        self.database = Database(settings.database_path)
        self.log = EventLog(
            settings.log_path, secrets=(settings.forecast_api_key, settings.session_secret)
        )
        self.stock = StockRepository(self.database)
        self.demand = DemandRepository(self.database)
        self.forecasts = ForecastRepository(self.database)
        self.client = ForecastServiceClient(
            settings.forecast_service_url,
            settings.forecast_api_key,
            settings.forecast_timeout_seconds,
            settings.forecast_allowed_hosts,
        )
        self.refresh_job = ForecastRefreshJob(
            self.stock, self.demand, self.forecasts, self.client, self.log, clock
        )
        self.reorder = ReorderService(self.stock, self.demand, self._forecaster(), clock)
        self.reviews = ReviewService(self.demand, self.forecasts, self.refresh_job, self.log, clock)
        self.levels = InventoryLevelService(InventoryLevelRepository(self.database), self.log)
        self.gate = ModelGate(self.demand, self.forecasts, self.client, self.log, clock)

    def _forecaster(self) -> DemandForecaster:
        average = AverageDemandForecaster(self.demand)
        if self.settings.demand_forecaster == "average":
            return average
        flagged: DemandForecaster = average
        if self.settings.flagged_fallback == "seasonal_naive":
            flagged = SeasonalNaiveForecaster(self.demand, fallback=average)
        return MlDemandForecaster(self.forecasts, fallback=average, flagged=flagged)
