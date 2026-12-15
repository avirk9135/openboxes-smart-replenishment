"""Checks on everything a user or the database hands to the AI workflow."""

import math
import re
from collections.abc import Mapping, Sequence

from replenishment.domain.models import (
    ForecastMode,
    InventoryLevelCommand,
    ReviewAction,
    ReviewCommand,
)

MAX_COMMENT_LENGTH = 500
MAX_STOCK_LEVEL = 1_000_000
MAX_DAYS = 365
STOCK_LEVELS = ("min_quantity", "reorder_quantity", "max_quantity")
REASON_CODES = {
    "KNOWN_PROGRAMME_CHANGE": "Known programme change",
    "ONE_OFF_REQUEST": "One-off request in history",
    "SEASONAL_EVENT": "Seasonal event expected",
    "SUPPLY_CONSTRAINT": "Supply constraint",
    "OTHER": "Other (explain in comment)",
}
_ID = re.compile(r"[A-Za-z0-9_-]{1,36}")


class InputError(ValueError):
    """A request was refused. The message is safe to show to the user."""


def parse_review(form: Mapping[str, str], upper_limit: float) -> ReviewCommand:
    """Turn raw form text into a ReviewCommand, or raise InputError naming the bad field."""
    forecast_id = check_id(form.get("forecast_id"), "forecast_id")
    try:
        action = ReviewAction(form.get("action", ""))
    except ValueError as error:
        raise InputError("action is missing or unknown") from error
    quantity = reason = None
    if action is ReviewAction.EDIT:
        quantity = _parse_quantity(form.get("quantity"), upper_limit)
        reason = form.get("reason_code")
        if reason not in REASON_CODES:
            raise InputError("reason_code is required when a forecast is edited")
    return ReviewCommand(
        forecast_id,
        action,
        quantity,
        reason,
        _parse_comment(form.get("comment")),
        {"yes": True, "no": False}.get(form.get("useful", "")),
    )


def parse_inventory_level(form: Mapping[str, str]) -> InventoryLevelCommand:
    """Turn the S09 form into a command. Levels may be blank but must keep min <= reorder <= max."""
    product_id = check_id(form.get("product_id"), "product_id")
    levels = [_optional_whole(form.get(name), name, MAX_STOCK_LEVEL) for name in STOCK_LEVELS]
    given = [value for value in levels if value is not None]
    if given != sorted(given):
        raise InputError("levels must keep the order min <= reorder <= max")
    try:
        mode = ForecastMode(form.get("forecast_mode", ""))
    except ValueError as error:
        raise InputError("forecast_mode is missing or unknown") from error
    return InventoryLevelCommand(
        product_id,
        *levels,
        lead_time_days=_whole(form.get("lead_time_days"), "lead_time_days", MAX_DAYS, 1),
        review_period_days=_whole(
            form.get("replenishment_period_days"), "replenishment_period_days", MAX_DAYS, 1
        ),
        forecast_mode=mode,
    )


def check_id(value: str | None, name: str) -> str:
    if not value:
        raise InputError(f"{name} is required")
    if not _ID.fullmatch(value):
        raise InputError(f"{name} has an invalid format")
    return value


def check_history(history: Sequence[float]) -> None:
    """Second validation layer, run right before the model call (failure F3)."""
    if not history:
        raise InputError("monthly_demand is empty")
    if any(not isinstance(v, int | float) or not math.isfinite(v) or v < 0 for v in history):
        raise InputError("monthly_demand contains a negative or non-numeric value")


def _parse_quantity(raw: str | None, upper_limit: float) -> float:
    if raw is None or not raw.strip():
        raise InputError("quantity is required when a forecast is edited")
    try:
        quantity = float(raw)
    except ValueError as error:
        raise InputError("quantity must be a number") from error
    if not 0 <= quantity <= upper_limit:
        raise InputError(f"quantity must be between 0 and {upper_limit:,.0f}")
    return quantity


def _parse_comment(raw: str | None) -> str | None:
    text = (raw or "").strip()
    if len(text) > MAX_COMMENT_LENGTH:
        raise InputError(f"comment is longer than {MAX_COMMENT_LENGTH} characters")
    if "<" in text or ">" in text:
        raise InputError("comment must not contain < or >")
    return text or None


def _whole(raw: str | None, name: str, maximum: int, minimum: int = 0) -> int:
    text = (raw or "").strip()
    if not text:
        raise InputError(f"{name} is required")
    try:
        value = int(text)
    except ValueError as error:
        raise InputError(f"{name} must be a whole number") from error
    if not minimum <= value <= maximum:
        raise InputError(f"{name} must be between {minimum} and {maximum:,}")
    return value


def _optional_whole(raw: str | None, name: str, maximum: int) -> int | None:
    """A blank stock level means 'not set', as in OpenBoxes."""
    return _whole(raw, name, maximum) if (raw or "").strip() else None
