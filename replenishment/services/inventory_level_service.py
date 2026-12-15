"""Changing min, reorder and max levels, lead time and forecast mode (S09)."""

import sqlite3
from collections.abc import Mapping

from replenishment.data.event_log import EventLog
from replenishment.data.inventory_level_repository import InventoryLevelRepository
from replenishment.domain.models import InventoryLevelCommand, Role
from replenishment.rules.input_validation import InputError, check_id, parse_inventory_level
from replenishment.services.review_service import CurrentUser

# database column -> field of InventoryLevelCommand
_FIELDS = {
    "min_quantity": "min_quantity",
    "reorder_quantity": "reorder_quantity",
    "max_quantity": "max_quantity",
    "expected_lead_time_days": "lead_time_days",
    "replenishment_period_days": "review_period_days",
    "forecast_mode": "forecast_mode",
}


class InventoryLevelService:
    def __init__(self, levels: InventoryLevelRepository, log: EventLog) -> None:
        self._levels = levels
        self._log = log

    def find(self, location_id: str, product_id: str | None) -> sqlite3.Row:
        level = self._levels.find(location_id, check_id(product_id, "product_id"))
        if level is None:
            raise InputError("product_id has no inventory level at this depot")
        return level

    def save(
        self, location_id: str, form: Mapping[str, str], user: CurrentUser
    ) -> InventoryLevelCommand:
        """Check the role and the form, store the new levels and log what changed."""
        user.require(Role.MANAGER)
        command = parse_inventory_level(form)
        old = self.find(location_id, command.product_id)
        self._levels.update(location_id, command)
        changed = {
            column: [old[column], getattr(command, name)]
            for column, name in _FIELDS.items()
            if old[column] != getattr(command, name)
        }
        self._log.write(
            "inventory_level_changed",
            user_id=user.user_id,
            location_id=location_id,
            product_id=command.product_id,
            changed=changed,
        )
        return command
