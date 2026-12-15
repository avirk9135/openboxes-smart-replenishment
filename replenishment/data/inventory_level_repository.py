"""Reads and changes the stock levels of one product at one depot (S09)."""

import sqlite3

from replenishment.data.database import Database
from replenishment.domain.models import InventoryLevelCommand


class InventoryLevelRepository:
    def __init__(self, database: Database) -> None:
        self._database = database

    def find(self, location_id: str, product_id: str) -> sqlite3.Row | None:
        with self._database.connect() as connection:
            return connection.execute(
                """SELECT l.*, p.product_code, p.name, p.category
                   FROM inventory_level l JOIN product p ON p.id = l.product_id
                   WHERE l.location_id = ? AND l.product_id = ?""",
                (location_id, product_id),
            ).fetchone()

    def update(self, location_id: str, command: InventoryLevelCommand) -> None:
        with self._database.connect() as connection:
            connection.execute(
                """UPDATE inventory_level
                   SET min_quantity = ?, reorder_quantity = ?, max_quantity = ?,
                       expected_lead_time_days = ?, replenishment_period_days = ?,
                       forecast_mode = ?
                   WHERE location_id = ? AND product_id = ?""",
                (
                    command.min_quantity,
                    command.reorder_quantity,
                    command.max_quantity,
                    command.lead_time_days,
                    command.review_period_days,
                    str(command.forecast_mode),
                    location_id,
                    command.product_id,
                ),
            )
