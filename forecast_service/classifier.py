"""Demand classifier: deterministic ADI / CV2 rules (Syntetos, Boylan and Croston, 2005)."""

import numpy as np

ADI_CUTOFF = 1.32
CV2_CUTOFF = 0.49
MIN_HISTORY_MONTHS = 24

SMOOTH = "SMOOTH"
ERRATIC = "ERRATIC"
INTERMITTENT = "INTERMITTENT"
LUMPY = "LUMPY"
INSUFFICIENT_HISTORY = "INSUFFICIENT_HISTORY"

FORECASTABLE = frozenset({SMOOTH, ERRATIC})


def demand_statistics(history: np.ndarray) -> tuple[float, float]:
    """Return (ADI, CV2): mean gap between demands and squared variation of demand sizes."""
    sizes = history[history > 0]
    if sizes.size == 0:
        return float("inf"), 0.0
    adi = history.size / sizes.size
    cv2 = float((sizes.std() / sizes.mean()) ** 2)
    return adi, cv2


def classify(history: np.ndarray) -> str:
    """Sort one monthly series into a demand class; months with no demand must be zeros."""
    if history.size < MIN_HISTORY_MONTHS:
        return INSUFFICIENT_HISTORY
    adi, cv2 = demand_statistics(history)
    if adi < ADI_CUTOFF:
        return SMOOTH if cv2 < CV2_CUTOFF else ERRATIC
    return INTERMITTENT if cv2 < CV2_CUTOFF else LUMPY
