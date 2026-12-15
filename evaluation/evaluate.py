"""Compare the 12-month average with the AI on the same held-out quarters.

Run:  python -m evaluation.evaluate            (everything, a few minutes)
      python -m evaluation.evaluate --limit 20 (quick check)
"""

import argparse
import json
import platform
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from evaluation import datasets
from forecast_service.classifier import FORECASTABLE, classify
from forecast_service.models import ForecastError, build_registry
from replenishment.domain.models import HORIZON_MONTHS, ForecastResult, ForecastStatus
from replenishment.rules import guardrail
from replenishment.services.forecast_refresh_job import peak_quarter

SEED = 42
OUTPUT = Path(__file__).with_name("results")
BOOTSTRAP_SAMPLES = 2000
SBA_ALPHA = 0.1


@dataclass(frozen=True)
class Plan:
    """How many held-out quarters are used for choosing and for the final test."""

    validation: int
    test: int


PLANS = {"pbs": Plan(4, 8), "carparts": Plan(2, 4), "depot": Plan(2, 4)}


def average(history: np.ndarray) -> float:
    """Baseline: OpenBoxes' 12-month average times the horizon."""
    return float(history[-12:].mean() * HORIZON_MONTHS)


def seasonal_naive(history: np.ndarray) -> float:
    """Second non-AI method: the same quarter of last year."""
    return float(history[-12 : -12 + HORIZON_MONTHS].sum())


def sba(history: np.ndarray) -> float:
    """Croston's method with the Syntetos-Boylan correction."""
    positions = np.flatnonzero(history)
    if positions.size == 0:
        return 0.0
    size, gap, last = history[positions[0]], float(positions[0] + 1), positions[0]
    for position in positions[1:]:
        size += SBA_ALPHA * (history[position] - size)
        gap += SBA_ALPHA * (position - last - gap)
        last = position
    return float((1 - SBA_ALPHA / 2) * size / gap * HORIZON_MONTHS)


def run_case(case: tuple[str, str, np.ndarray, int, str]) -> dict:
    """All methods on one series at one origin; only months before the origin are visible."""
    dataset, name, series, origin, split = case
    history = series[:origin]
    baseline = average(history)
    demand_class = classify(history)
    row = {
        "dataset": dataset,
        "series": name,
        "origin": origin,
        "split": split,
        "demand_class": demand_class,
        "actual": float(series[origin : origin + HORIZON_MONTHS].sum()),
        "scale": float(np.abs(np.diff(_quarter_totals(history))).mean()),
        "Average (baseline)": baseline,
        "Seasonal naive": seasonal_naive(history),
        "SBA": sba(history),
    }
    for model_name, model in build_registry(SEED).items():
        started = time.perf_counter()
        try:
            result = model.forecast(history, HORIZON_MONTHS)
        except ForecastError:
            result = None
        row[f"ms {model_name}"] = (time.perf_counter() - started) * 1000
        row[f"{model_name} everywhere"] = result.total if result else baseline
        if model_name == "ets-v1":
            row["failed"] = result is None
            row.update(_hybrid(result, history, demand_class, baseline))
    return row


def _hybrid(result, history, demand_class, baseline) -> dict:
    """The deployed design: classifier, model, guardrail, and the average as fallback."""
    if demand_class not in FORECASTABLE or result is None:
        return {
            "Hybrid, reviewer accepts all": baseline,
            "Hybrid, nobody reviews": baseline,
            "status": "AVERAGE",
            "lower": None,
            "upper": None,
            "width": None,
            "form": "",
        }
    crossing = ForecastResult(
        "p", "l", demand_class, result.total, result.lower, result.upper, "ets-v1", 0.0
    )
    verdict = guardrail.check(
        crossing, peak_quarter(list(history)), "ets-v1", guardrail.GuardrailLimits()
    )
    used = verdict.status == ForecastStatus.AUTO_ACCEPTED
    return {
        "Hybrid, reviewer accepts all": result.total,
        "Hybrid, nobody reviews": result.total if used else baseline,
        "status": str(verdict.status),
        "lower": result.lower,
        "upper": result.upper,
        "width": guardrail.relative_width(crossing),
        "form": result.detail,
    }


def _quarter_totals(history: np.ndarray) -> np.ndarray:
    return np.convolve(history, np.ones(HORIZON_MONTHS), "valid")


METHODS = [
    "Average (baseline)",
    "Seasonal naive",
    "SBA",
    "ets-v1 everywhere",
    "theta-v1 everywhere",
    "Hybrid, reviewer accepts all",
    "Hybrid, nobody reviews",
]


def score(frame: pd.DataFrame, method: str) -> dict:
    """WAPE, median scaled error, bias, and the stock-out and overstock sides of the error."""
    total = frame["actual"].sum()
    error = frame[method] - frame["actual"]
    scaled = (error.abs() / frame["scale"].where(frame["scale"] > 0)).dropna()
    return {
        "wape": error.abs().sum() / total,
        "median_scaled_error": scaled.median(),
        "bias": error.sum() / total,
        "under": -error.clip(upper=0).sum() / total,
        "over": error.clip(lower=0).sum() / total,
        "cases": len(frame),
    }


def bootstrap_gain(frame: pd.DataFrame, method: str) -> list[float]:
    """95% interval of (baseline WAPE - method WAPE), resampling whole series."""
    errors = (
        pd.DataFrame(
            {
                "series": frame["series"],
                "base": (frame["Average (baseline)"] - frame["actual"]).abs(),
                "new": (frame[method] - frame["actual"]).abs(),
                "actual": frame["actual"],
            }
        )
        .groupby("series")
        .sum()
        .to_numpy()
    )
    rng = np.random.default_rng(SEED)
    picks = rng.integers(0, len(errors), (BOOTSTRAP_SAMPLES, len(errors)))
    base, new, actual = errors[picks].sum(axis=1).T
    return np.quantile((base - new) / actual, [0.025, 0.975]).tolist()


def summarise(frame: pd.DataFrame) -> dict:
    """Every number the report uses, for one dataset."""
    result = {}
    for split, part in frame.groupby("split"):
        modelled = part[part["status"] != "AVERAGE"]
        inside = modelled["actual"].between(modelled["lower"], modelled["upper"])
        result[split] = {
            "overall": {m: score(part, m) for m in METHODS},
            "by_class": {
                c: {m: score(g, m) for m in METHODS} for c, g in part.groupby("demand_class")
            },
            "gain_95": {m: bootstrap_gain(part, m) for m in METHODS[1:]},
            "by_origin": {
                int(o): {m: score(g, m)["wape"] for m in METHODS} for o, g in part.groupby("origin")
            },
            "status": part["status"].value_counts().to_dict(),
            "interval_coverage": float(inside.mean()) if len(modelled) else None,
            "median_width": float(modelled["width"].median()) if len(modelled) else None,
            "failed_fits": int(part["failed"].sum()),
            "latency_ms": {
                m: part[f"ms {m}"].quantile([0.5, 0.95]).tolist() for m in ("ets-v1", "theta-v1")
            },
        }
    return result


def cases_for(dataset: str, series: dict[str, np.ndarray], limit: int | None) -> list[tuple]:
    plan = PLANS[dataset]
    cases = []
    for name, values in list(series.items())[:limit]:
        for back in range(1, plan.test + plan.validation + 1):
            origin = len(values) - back * HORIZON_MONTHS
            split = "test" if back <= plan.test else "validation"
            cases.append((dataset, name, values, origin, split))
    return cases


def evaluate(
    dataset: str,
    series: dict[str, np.ndarray],
    limit: int | None = None,
    workers: int | None = None,
) -> pd.DataFrame:
    cases = cases_for(dataset, series, limit)
    if workers == 1:
        return pd.DataFrame(map(run_case, cases))
    with ProcessPoolExecutor(workers) as pool:
        return pd.DataFrame(pool.map(run_case, cases, chunksize=20))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, help="series per dataset, for a quick check")
    parser.add_argument("--depot-seeds", type=int, default=5)
    arguments = parser.parse_args()
    datasets.download()
    OUTPUT.mkdir(exist_ok=True)
    summary: dict = {"python": platform.python_version(), "seed": SEED, "limit": arguments.limit}
    jobs = [(d, d, datasets.LOADERS[d]()) for d in ("pbs", "carparts", "depot")]
    jobs += [
        (f"depot-seed-{s}", "depot", datasets.depot_scale(s))
        for s in range(SEED + 1, SEED + arguments.depot_seeds)
    ]
    for label, dataset, series in jobs:
        started = time.perf_counter()
        frame = evaluate(dataset, series, arguments.limit)
        summary[label] = {
            **summarise(frame),
            "series": frame["series"].nunique(),
            "seconds": round(time.perf_counter() - started, 1),
        }
        if label == dataset:
            timings = [c for c in frame if c.startswith("ms ")]
            frame.drop(columns=timings).round(4).to_csv(OUTPUT / f"cases_{label}.csv", index=False)
        test = summary[label]["test"]["overall"]
        print(
            label,
            frame["series"].nunique(),
            "series,",
            ", ".join(f"{m}: {v['wape']:.1%}" for m, v in test.items()),
            flush=True,
        )
    (OUTPUT / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
