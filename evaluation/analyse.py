"""Second look at the saved cases: review limit, error groups, worst cases, and charts.

Run after evaluation.evaluate:  python -m evaluation.analyse
"""

import json

import matplotlib as mpl
import numpy as np
import pandas as pd

from evaluation.evaluate import BOOTSTRAP_SAMPLES, METHODS, OUTPUT, SEED
from replenishment.rules.guardrail import GuardrailLimits

mpl.use("Agg")
import matplotlib.pyplot as plt

BASE, MODEL = "Average (baseline)", "Hybrid, reviewer accepts all"
DEPLOYED = "Hybrid, nobody reviews"
LIMITS = (0.4, 0.5, 0.6, 0.8, 1.0, np.inf)
GROUPS = ("SMOOTH", "ERRATIC", "INTERMITTENT", "LUMPY")
NAMES = {"pbs": "PBS medicines", "depot": "Depot scale", "carparts": "Car parts"}
WORSE_FACTOR = 1.5
COLOURS = {BASE: "#3F4A57", MODEL: "#6B3FC9", DEPLOYED: "#B9A3E8", "Seasonal naive": "#C58B1B"}


def limit_table(frame: pd.DataFrame) -> list[dict]:
    """What happens to error and review work if the 40% limit were different."""
    modelled = frame[frame["status"] != "AVERAGE"]
    rows = []
    for limit in LIMITS:
        use = modelled["width"] <= limit
        value = modelled[MODEL].where(use, modelled[BASE])
        rows.append(
            {
                "limit": "none" if np.isinf(limit) else limit,
                "review_share": float(1 - use.mean()),
                "wape": float((value - modelled["actual"]).abs().sum() / modelled["actual"].sum()),
                "baseline": float(
                    (modelled[BASE] - modelled["actual"]).abs().sum() / modelled["actual"].sum()
                ),
            }
        )
    return rows


def other_designs(frame: pd.DataFrame) -> dict:
    """WAPE of two designs that were not built: an idea for later, not a tested feature."""
    naive, average, total = frame["Seasonal naive"], frame[BASE], frame["actual"].sum()
    pending = frame["status"] == "PENDING_REVIEW"
    values = {
        "as built, nobody reviews": frame[DEPLOYED],
        "pending items use seasonal naive": naive.where(pending, frame[DEPLOYED]),
        "no AI: seasonal naive for regular items": average.where(
            frame["status"] == "AVERAGE", naive
        ),
    }
    return {name: float((v - frame["actual"]).abs().sum() / total) for name, v in values.items()}


def error_groups(frame: pd.DataFrame) -> dict:
    """Cases where the model was clearly worse than the average, sorted into causes."""
    modelled = frame[frame["status"] != "AVERAGE"].copy()
    modelled["model_error"] = (modelled[MODEL] - modelled["actual"]).abs()
    modelled["base_error"] = (modelled[BASE] - modelled["actual"]).abs()
    worse = modelled[
        (modelled["model_error"] > WORSE_FACTOR * modelled["base_error"])
        & (modelled["model_error"] > modelled["scale"])
    ]
    cause = np.select(
        [
            worse["actual"] < worse[[BASE, MODEL]].min(axis=1) * 0.5,
            (worse[MODEL] > worse["actual"]) & (worse[MODEL] > worse[BASE]),
            (worse[MODEL] < worse["actual"]) & (worse[MODEL] < worse[BASE]),
        ],
        ["demand collapsed", "model too high", "model too low"],
        "other",
    )
    columns = [
        "series",
        "origin",
        "demand_class",
        "actual",
        BASE,
        MODEL,
        "lower",
        "upper",
        "width",
        "status",
        "form",
        "model_error",
        "base_error",
    ]
    worst = worse.assign(cause=cause, ratio=worse["model_error"] / worse["scale"])
    return {
        "modelled_cases": len(modelled),
        "model_better_share": float((modelled["model_error"] < modelled["base_error"]).mean()),
        "clearly_worse_cases": len(worse),
        "causes": pd.Series(cause).value_counts().to_dict(),
        "caught_by_review": int((worse["status"] == "PENDING_REVIEW").sum()),
        "worst": worst.nlargest(12, "ratio")[[*columns, "cause", "ratio"]]
        .round(3)
        .to_dict("records"),
    }


def against_seasonal_naive(frame: pd.DataFrame) -> dict:
    """Is the AI better than the best simple method? 95% interval over resampled series."""
    regular = frame[frame["status"] != "AVERAGE"]
    errors = (
        pd.DataFrame(
            {
                "series": regular["series"],
                "simple": (regular["Seasonal naive"] - regular["actual"]).abs(),
                "model": (regular[MODEL] - regular["actual"]).abs(),
                "actual": regular["actual"],
            }
        )
        .groupby("series")
        .sum()
        .to_numpy()
    )
    rng = np.random.default_rng(SEED)
    picks = rng.integers(0, len(errors), (BOOTSTRAP_SAMPLES, len(errors)))
    simple, model, actual = errors[picks].sum(axis=1).T
    simple_wape, model_wape = errors[:, :2].sum(axis=0) / errors[:, 2].sum()
    better = (regular[MODEL] - regular["actual"]).abs() < (
        regular["Seasonal naive"] - regular["actual"]
    ).abs()
    return {
        "series": len(errors),
        "cases": len(regular),
        "seasonal_naive_wape": float(simple_wape),
        "model_wape": float(model_wape),
        "gain_95": np.quantile((simple - model) / actual, [0.025, 0.975]).tolist(),
        "model_better_share": float(better.mean()),
        "median_error_ratio": float(
            ((regular[MODEL] - regular["actual"]).abs() / regular["scale"]).median()
            / ((regular["Seasonal naive"] - regular["actual"]).abs() / regular["scale"]).median()
        ),
    }


def chart_methods(summary: dict) -> None:
    """WAPE of the main methods on the three test sets."""
    figure, axis = plt.subplots(figsize=(7.2, 3.3))
    shown = list(COLOURS)
    for i, method in enumerate(shown):
        values = [summary[d]["test"]["overall"][method]["wape"] * 100 for d in NAMES]
        bars = axis.bar(
            np.arange(3) + (i - 1.5) * 0.2, values, 0.19, label=method, color=COLOURS[method]
        )
        axis.bar_label(bars, fmt="%.1f", fontsize=7, padding=1)
    axis.set_xticks(range(3), NAMES.values())
    _finish(figure, axis, "WAPE, % (lower is better)", "chart_methods.png")


def chart_classes(summary: dict) -> None:
    """Baseline and hybrid per demand class on depot-scale data and car parts."""
    figure, axes = plt.subplots(1, 3, figsize=(7.2, 3.0))
    for axis, (dataset, title) in zip(axes, NAMES.items(), strict=True):
        classes = summary[dataset]["test"]["by_class"]
        present = [g for g in GROUPS if g in classes]
        for i, method in enumerate((BASE, MODEL)):
            values = [classes[g][method]["wape"] * 100 for g in present]
            bars = axis.bar(
                np.arange(len(present)) + (i - 0.5) * 0.4,
                values,
                0.38,
                color=COLOURS[method],
                label=method,
            )
            axis.bar_label(bars, fmt="%.0f", fontsize=7)
        axis.set_xticks(range(len(present)), [g.title()[:8] for g in present], fontsize=7)
        axis.set_title(title, fontsize=9)
        axis.spines[["top", "right"]].set_visible(False)
    axes[0].set_ylabel("WAPE, %", fontsize=8)
    axes[0].legend(fontsize=6.5, frameon=False, loc="upper left", bbox_to_anchor=(0, 1.0))
    axes[0].set_ylim(0, 200)
    figure.tight_layout()
    figure.savefig(OUTPUT / "chart_classes.png", dpi=200)
    plt.close(figure)


def _finish(figure: plt.Figure, axis: plt.Axes, label: str, name: str) -> None:
    axis.set_ylabel(label, fontsize=8)
    axis.spines[["top", "right"]].set_visible(False)
    axis.legend(fontsize=7, frameon=False)
    figure.tight_layout()
    figure.savefig(OUTPUT / name, dpi=200)
    plt.close(figure)


def main() -> None:
    summary = json.loads((OUTPUT / "summary.json").read_text(encoding="utf-8"))
    result = {"current_limit": GuardrailLimits().max_relative_width}
    for dataset in NAMES:
        frame = pd.read_csv(OUTPUT / f"cases_{dataset}.csv")
        assert set(METHODS) <= set(frame)  # noqa: S101 - guards against an old result file
        result[dataset] = {
            "limits_validation": limit_table(frame[frame["split"] == "validation"]),
            "limits_test": limit_table(frame[frame["split"] == "test"]),
            "other_designs": {
                split: other_designs(frame[frame["split"] == split])
                for split in ("validation", "test")
            },
            "vs_seasonal_naive": against_seasonal_naive(frame[frame["split"] == "test"]),
            "errors": error_groups(frame[frame["split"] == "test"]),
        }
    (OUTPUT / "analysis.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    chart_methods(summary)
    chart_classes(summary)
    print(f"Wrote analysis.json and 2 charts to {OUTPUT}")


if __name__ == "__main__":
    main()
