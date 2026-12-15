"""Human review of forecasts: accept, edit, reject or regenerate (REQ-05)."""

import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime

from replenishment.data.demand_repository import DemandRepository
from replenishment.data.event_log import EventLog
from replenishment.data.forecast_repository import ForecastRepository
from replenishment.domain.models import ForecastStatus, ReviewAction, Role
from replenishment.rules.input_validation import InputError, check_id, parse_review
from replenishment.services.forecast_refresh_job import ForecastRefreshJob, peak_quarter

EDIT_LIMIT_MULTIPLE = 3


class AccessDeniedError(Exception):
    """The user lacks the role this action needs."""


@dataclass(frozen=True)
class CurrentUser:
    user_id: str
    username: str
    roles: frozenset[str]

    def require(self, *allowed: Role) -> None:
        if self.roles.isdisjoint(allowed):
            raise AccessDeniedError(f"this needs one of: {', '.join(allowed)}")


class ReviewService:
    def __init__(
        self,
        demand: DemandRepository,
        forecasts: ForecastRepository,
        job: ForecastRefreshJob,
        log: EventLog,
        clock: Callable[[], datetime],
    ) -> None:
        self._demand = demand
        self._forecasts = forecasts
        self._job = job
        self._log = log
        self._clock = clock

    def history(self, forecast: sqlite3.Row) -> list[float]:
        today = self._clock().date()
        return self._demand.monthly_history(forecast["location_id"], today).get(
            forecast["product_id"], []
        )

    def edit_limit(self, forecast: sqlite3.Row) -> float:
        """A reviewer may enter at most three times the best quarter ever seen."""
        return EDIT_LIMIT_MULTIPLE * peak_quarter(self.history(forecast))

    def find(self, forecast_id: str | None) -> sqlite3.Row:
        forecast = self._forecasts.by_id(check_id(forecast_id, "forecast_id"))
        if forecast is None:
            raise InputError("forecast_id does not exist")
        return forecast

    def decide(self, form: Mapping[str, str], user: CurrentUser) -> ReviewAction:
        """Check the role and the form, then store the decision."""
        user.require(Role.REVIEWER)
        forecast = self.find(form.get("forecast_id"))
        command = parse_review(form, self.edit_limit(forecast))
        blocked = forecast["status"] == ForecastStatus.REJECTED_BY_RULE
        if blocked and command.action is ReviewAction.ACCEPT:
            raise InputError("action ACCEPT is not possible: the forecast broke a business rule")
        self._forecasts.save_review(command, user.user_id, self._clock())
        self._log.write(
            "review",
            forecast_id=command.forecast_id,
            reviewer_id=user.user_id,
            action=command.action,
            quantity_final=command.quantity,
            reason_code=command.reason_code,
        )
        if command.action is ReviewAction.REGENERATE:
            self._job.run(forecast["location_id"], only_product=forecast["product_id"])
        return command.action
