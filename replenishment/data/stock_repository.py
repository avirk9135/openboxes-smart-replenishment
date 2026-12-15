"""Reads stock rules, usable stock and users. These existing tables are never written here."""

import sqlite3
from datetime import date

from replenishment.data.database import Database
from replenishment.domain.models import StockRule


class StockRepository:
    def __init__(self, database: Database) -> None:
        self._database = database

    def locations(self) -> dict[str, str]:
        with self._database.connect() as connection:
            rows = connection.execute("SELECT id, name FROM location ORDER BY name").fetchall()
        return {row["id"]: row["name"] for row in rows}

    def stock_rules(self, location_id: str, today: date) -> list[StockRule]:
        """Rules with available-to-promise stock; expired lots do not count."""
        with self._database.connect() as connection:
            rows = connection.execute(
                """SELECT l.*, p.product_code, p.name, p.category,
                          IFNULL(a.available, 0) AS available
                   FROM inventory_level l
                   JOIN product p ON p.id = l.product_id AND p.active = 1
                   LEFT JOIN (SELECT product_id, SUM(quantity_available_to_promise) AS available
                              FROM product_availability
                              WHERE location_id = :location
                                    AND (expiration_date IS NULL OR expiration_date > :today)
                              GROUP BY product_id) a ON a.product_id = l.product_id
                   WHERE l.location_id = :location ORDER BY p.name""",
                {"location": location_id, "today": today.isoformat()},
            ).fetchall()
        return [
            StockRule(
                product_id=row["product_id"],
                product_code=row["product_code"],
                product_name=row["name"],
                category=row["category"],
                min_quantity=row["min_quantity"],
                reorder_quantity=row["reorder_quantity"],
                max_quantity=row["max_quantity"],
                lead_time_days=row["expected_lead_time_days"],
                review_period_days=row["replenishment_period_days"],
                forecast_mode=row["forecast_mode"],
                available=row["available"],
            )
            for row in rows
        ]

    def lots(self, location_id: str, product_id: str) -> list[sqlite3.Row]:
        """Stock of one product by lot, soonest expiry first (S08)."""
        with self._database.connect() as connection:
            return connection.execute(
                """SELECT lot_number, expiration_date,
                          quantity_available_to_promise AS quantity
                   FROM product_availability WHERE location_id = ? AND product_id = ?
                   ORDER BY expiration_date IS NULL, expiration_date, lot_number""",
                (location_id, product_id),
            ).fetchall()

    def users(self) -> dict[str, tuple[str, frozenset[str]]]:
        """user id -> (username, roles)."""
        with self._database.connect() as connection:
            rows = connection.execute(
                """SELECT u.id, u.username, r.role FROM user u
                   JOIN user_role r ON r.user_id = u.id ORDER BY u.username"""
            ).fetchall()
        roles: dict[str, tuple[str, set[str]]] = {}
        for row in rows:
            roles.setdefault(row["id"], (row["username"], set()))[1].add(row["role"])
        return {user_id: (name, frozenset(r)) for user_id, (name, r) in roles.items()}
