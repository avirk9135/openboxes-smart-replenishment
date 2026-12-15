"""Reads and rebuilds demand history (product_demand_details)."""

from datetime import date, timedelta

from replenishment.data.database import Database

DEMAND_PERIOD_DAYS = 365
DECEMBER = 12


class DemandRepository:
    def __init__(self, database: Database) -> None:
        self._database = database

    def rebuild_details(self) -> None:
        """RefreshDemandDataJob: copy the product_demand view into its fact table."""
        with self._database.connect() as connection:
            connection.execute("DELETE FROM product_demand_details")
            connection.execute(
                """INSERT INTO product_demand_details
                   SELECT request_item_id, product_id, origin_id, destination_id, date_issued,
                          quantity_requested, quantity_picked, reason_code_classification,
                          quantity_demand
                   FROM product_demand"""
            )

    def monthly_averages(self, location_id: str, today: date) -> dict[str, float]:
        """ForecastingService.getDemand() for a whole depot: 365-day total / floor(365 / 30).

        Products without any demand in the period are left out.
        """
        since = today - timedelta(days=DEMAND_PERIOD_DAYS)
        with self._database.connect() as connection:
            rows = connection.execute(
                """SELECT product_id, SUM(quantity_demand) AS total
                   FROM product_demand_details
                   WHERE origin_id = ? AND date_issued > ? AND date_issued <= ?
                   GROUP BY product_id""",
                (location_id, since.isoformat(), today.isoformat()),
            ).fetchall()
        return {row["product_id"]: row["total"] / (DEMAND_PERIOD_DAYS // 30) for row in rows}

    def monthly_history(self, location_id: str, today: date) -> dict[str, list[float]]:
        """Complete months per product, oldest first, with zeros where nothing was requested."""
        this_month = today.strftime("%Y-%m")
        with self._database.connect() as connection:
            rows = connection.execute(
                """SELECT product_id, substr(date_issued, 1, 7) AS month,
                          SUM(quantity_demand) AS total
                   FROM product_demand_details
                   WHERE origin_id = ? AND substr(date_issued, 1, 7) < ?
                   GROUP BY product_id, month ORDER BY product_id, month""",
                (location_id, this_month),
            ).fetchall()
        by_product: dict[str, dict[str, float]] = {}
        for row in rows:
            by_product.setdefault(row["product_id"], {})[row["month"]] = float(row["total"])
        return {
            product_id: [months.get(m, 0.0) for m in _months_between(min(months), this_month)]
            for product_id, months in by_product.items()
        }


def _months_between(first: str, end_exclusive: str) -> list[str]:
    year, month = map(int, first.split("-"))
    months = []
    while (label := f"{year:04d}-{month:02d}") < end_exclusive:
        months.append(label)
        year, month = (year + 1, 1) if month == DECEMBER else (year, month + 1)
    return months
