"""Checks on everything a user or the database hands to the AI workflow."""

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from replenishment.domain.models import ReviewAction

MAX_COMMENT_LENGTH = 500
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


@dataclass(frozen=True)
class ReviewCommand:
    forecast_id: str
    action: ReviewAction
    quantity: float | None = None
    reason_code: str | None = None
    comment: str | None = None
    useful: bool | None = None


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
