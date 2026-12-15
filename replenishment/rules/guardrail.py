"""Forecast Guardrail Validator: decides whether a model answer may be used (REQ-04)."""

import math
from dataclasses import dataclass

from replenishment.domain.models import ForecastResult, ForecastStatus

KNOWN_CLASSES = frozenset({"SMOOTH", "ERRATIC"})
WIDTH_DECIMALS = 6  # without rounding, 0.36 to 0.54 around 0.45 is "wider" than 40%


@dataclass(frozen=True)
class GuardrailLimits:
    max_relative_width: float = 0.40
    max_peak_multiple: float = 3.0


@dataclass(frozen=True)
class Verdict:
    status: ForecastStatus
    confidence: float
    flags: tuple[str, ...]


def relative_width(result: ForecastResult) -> float:
    """Width of the 80% interval as a share of the forecast."""
    if result.quantity <= 0:
        return math.inf
    return round((result.upper - result.lower) / result.quantity, WIDTH_DECIMALS)


def check(
    result: ForecastResult, peak_quarter: float, expected_model: str, limits: GuardrailLimits
) -> Verdict:
    """Broken outputs are blocked; plausible but doubtful ones wait for a person."""
    broken = _broken_rules(result, expected_model)
    if broken:
        return Verdict(ForecastStatus.REJECTED_BY_RULE, 0.0, broken)

    width = relative_width(result)
    doubts = []
    if width > limits.max_relative_width:
        doubts.append("WIDE_INTERVAL")
    if result.quantity > limits.max_peak_multiple * peak_quarter:
        doubts.append("ABOVE_3X_PEAK")
    status = ForecastStatus.PENDING_REVIEW if doubts else ForecastStatus.AUTO_ACCEPTED
    return Verdict(status, max(0.0, 1.0 - width), tuple(doubts))


def _broken_rules(result: ForecastResult, expected_model: str) -> tuple[str, ...]:
    if not all(map(math.isfinite, (result.quantity, result.lower, result.upper))):
        return ("NOT_A_NUMBER",)
    flags = []
    if result.quantity < 0 or result.lower < 0:
        flags.append("NEGATIVE_FORECAST")
    if not result.lower <= result.quantity <= result.upper:
        flags.append("INTERVAL_OUT_OF_ORDER")
    if result.model_version != expected_model:
        flags.append("WRONG_MODEL_VERSION")
    if result.demand_class not in KNOWN_CLASSES:
        flags.append("UNKNOWN_CLASS")
    return tuple(flags)
