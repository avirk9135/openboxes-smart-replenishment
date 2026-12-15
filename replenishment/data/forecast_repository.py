"""Reads and writes the four AI tables."""

import sqlite3
import uuid
from datetime import datetime

from replenishment.data.database import Database
from replenishment.domain.models import ForecastStatus, ReviewAction, ReviewCommand, RunSummary

_LATEST = """
    SELECT f.*, m.name AS model_version,
           (SELECT r.quantity_final FROM forecast_review r
            WHERE r.demand_forecast_id = f.id AND r.action = 'EDIT'
            ORDER BY r.reviewed_at DESC LIMIT 1) AS quantity_final
    FROM demand_forecast f
    JOIN forecast_model_version m ON m.id = f.model_version_id
"""
_STATUS_AFTER = {
    ReviewAction.ACCEPT: ForecastStatus.ACCEPTED,
    ReviewAction.EDIT: ForecastStatus.EDITED,
    ReviewAction.REJECT: ForecastStatus.REJECTED,
}


def new_id() -> str:
    return str(uuid.uuid4())


class ForecastRepository:
    def __init__(self, database: Database) -> None:
        self._database = database

    # Model versions -------------------------------------------------------
    def register_model(self, name: str) -> None:
        with self._database.connect() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO forecast_model_version (id, name) VALUES (?, ?)",
                (new_id(), name),
            )

    def models(self) -> list[sqlite3.Row]:
        with self._database.connect() as connection:
            return connection.execute(
                "SELECT * FROM forecast_model_version ORDER BY name"
            ).fetchall()

    def active_model(self) -> sqlite3.Row | None:
        return next((m for m in self.models() if m["is_active"]), None)

    def save_backtest(self, name: str, model: float, baseline: float, at: datetime) -> None:
        with self._database.connect() as connection:
            connection.execute(
                """UPDATE forecast_model_version
                   SET backtest_wape = ?, baseline_wape = ?, tested_at = ? WHERE name = ?""",
                (model, baseline, at.isoformat(), name),
            )

    def activate(self, name: str) -> None:
        with self._database.connect() as connection:
            connection.execute("UPDATE forecast_model_version SET is_active = (name = ?)", (name,))

    # Runs -----------------------------------------------------------------
    def start_run(self, model_id: str | None, location_id: str, at: datetime) -> str:
        run_id = new_id()
        with self._database.connect() as connection:
            connection.execute(
                """INSERT INTO forecast_run_log
                       (id, model_version_id, location_id, started_at, status)
                   VALUES (?, ?, ?, ?, 'RUNNING')""",
                (run_id, model_id, location_id, at.isoformat()),
            )
        return run_id

    def finish_run(self, run_id: str, summary: RunSummary, at: datetime) -> None:
        with self._database.connect() as connection:
            connection.execute(
                """UPDATE forecast_run_log SET finished_at = ?, status = ?, items_processed = ?,
                       items_failed = ?, error_message = ? WHERE id = ?""",
                (
                    at.isoformat(),
                    summary.status,
                    summary.processed,
                    summary.failed,
                    summary.error or None,
                    run_id,
                ),
            )

    def runs(self, location_id: str, limit: int = 10) -> list[sqlite3.Row]:
        with self._database.connect() as connection:
            return connection.execute(
                """SELECT r.*, m.name AS model_version FROM forecast_run_log r
                   LEFT JOIN forecast_model_version m ON m.id = r.model_version_id
                   WHERE r.location_id = ? ORDER BY r.started_at DESC LIMIT ?""",
                (location_id, limit),
            ).fetchall()

    # Forecasts ------------------------------------------------------------
    def save_forecasts(self, rows: list[dict]) -> None:
        with self._database.connect() as connection:
            connection.executemany(
                """INSERT INTO demand_forecast VALUES (
                       :id, :product_id, :location_id, :model_version_id, :run_id, :horizon_days,
                       :demand_class, :method, :quantity_forecast, :lower_80, :upper_80,
                       :confidence_score, :validation_flags, :status, :expires_at,
                       :date_created)""",
                rows,
            )

    def renew(self, forecast_id: str, expires_at: str) -> None:
        with self._database.connect() as connection:
            connection.execute(
                "UPDATE demand_forecast SET expires_at = ? WHERE id = ?",
                (expires_at, forecast_id),
            )

    def latest_valid(self, location_id: str, now: datetime) -> dict[str, sqlite3.Row]:
        """Newest unexpired forecast per product, read in one query."""
        with self._database.connect() as connection:
            rows = connection.execute(
                _LATEST + " WHERE f.location_id = ? AND f.expires_at > ? ORDER BY f.date_created",
                (location_id, now.isoformat()),
            ).fetchall()
        return {row["product_id"]: row for row in rows}

    def for_product(self, location_id: str, product_id: str, limit: int = 6) -> list[sqlite3.Row]:
        """Newest forecasts of one product, for the S08 history table."""
        with self._database.connect() as connection:
            return connection.execute(
                _LATEST + " WHERE f.location_id = ? AND f.product_id = ?"
                " ORDER BY f.date_created DESC LIMIT ?",
                (location_id, product_id, limit),
            ).fetchall()

    def by_id(self, forecast_id: str) -> sqlite3.Row | None:
        with self._database.connect() as connection:
            return connection.execute(_LATEST + " WHERE f.id = ?", (forecast_id,)).fetchone()

    def purge_before(self, cutoff: datetime) -> int:
        """Retention rule (REQ-10). Reviews go first because they point at forecasts."""
        limit = (cutoff.isoformat(),)
        with self._database.connect() as connection:
            connection.execute(
                """UPDATE inventory_level SET last_forecast_id = NULL WHERE last_forecast_id IN
                       (SELECT id FROM demand_forecast WHERE date_created < ?)""",
                limit,
            )
            connection.execute(
                """DELETE FROM forecast_review WHERE demand_forecast_id IN
                       (SELECT id FROM demand_forecast WHERE date_created < ?)""",
                limit,
            )
            return connection.execute(
                "DELETE FROM demand_forecast WHERE date_created < ?", limit
            ).rowcount

    # Reviews --------------------------------------------------------------
    def save_review(self, command: ReviewCommand, reviewer_id: str, at: datetime) -> None:
        """Store the decision and the new forecast status in one transaction."""
        with self._database.connect() as connection:
            connection.execute(
                "INSERT INTO forecast_review VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    new_id(),
                    command.forecast_id,
                    reviewer_id,
                    command.action,
                    command.quantity,
                    command.reason_code,
                    command.comment,
                    command.useful,
                    at.isoformat(),
                ),
            )
            if command.action in _STATUS_AFTER:
                connection.execute(
                    "UPDATE demand_forecast SET status = ? WHERE id = ?",
                    (_STATUS_AFTER[command.action], command.forecast_id),
                )

    def reviews(self, limit: int = 20) -> list[sqlite3.Row]:
        with self._database.connect() as connection:
            return connection.execute(
                """SELECT r.*, u.username, p.name AS product_name FROM forecast_review r
                   JOIN user u ON u.id = r.reviewer_id
                   JOIN demand_forecast f ON f.id = r.demand_forecast_id
                   JOIN product p ON p.id = f.product_id
                   ORDER BY r.reviewed_at DESC LIMIT ?""",
                (limit,),
            ).fetchall()
