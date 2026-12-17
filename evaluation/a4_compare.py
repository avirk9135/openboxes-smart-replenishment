"""Assignment 4: run V0, V1 and V2 on the same 32 new cases and summarise.

V0 = 12-month average (traditional), V1 = the forecast module at tag a3-final,
V2 = the forecast module in this folder (tag a4-final). V1 and V2 run three times each.

Run:  python -m evaluation.a4_compare
Writes evaluation/a4/results.csv (one row per case, version and run) and summary.json.
"""

import json
import platform
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "evaluation" / "a4"
RUNS = 3


def _worktree(tag: str, target: Path) -> Path:
    subprocess.run(
        ["git", "-C", str(ROOT), "worktree", "add", "--detach", str(target), tag],
        check=True,
        capture_output=True,
    )
    return target


def _run(code: Path, version: str, run: int, out: Path) -> pd.DataFrame:
    subprocess.run(
        [
            sys.executable,
            str(ROOT / "evaluation" / "a4_runner.py"),
            "--code",
            str(code),
            "--version",
            version,
            "--run",
            str(run),
            "--testset",
            str(FOLDER / "testset.csv"),
            "--out",
            str(out),
        ],
        check=True,
    )
    return pd.read_csv(out)


def collect() -> pd.DataFrame:
    with tempfile.TemporaryDirectory() as temp:
        v1_code = _worktree("a3-final", Path(temp) / "a3-final")
        try:
            frames = [_run(v1_code, "V0", 1, Path(temp) / "v0.csv")]
            for run in range(1, RUNS + 1):
                frames.append(_run(v1_code, "V1", run, Path(temp) / f"v1_{run}.csv"))
                frames.append(_run(ROOT, "V2", run, Path(temp) / f"v2_{run}.csv"))
        finally:
            subprocess.run(
                ["git", "-C", str(ROOT), "worktree", "remove", "--force", str(v1_code)],
                check=False,
                capture_output=True,
            )
    return pd.concat(frames, ignore_index=True)


def _box(table: pd.DataFrame, a: str, b: str) -> dict:
    """2x2 counts of version a against version b on run 1."""
    first = table[table["run"] == 1].pivot(index="case_id", columns="version", values="passed")
    return {
        f"{a} passed, {b} passed": int((first[a] & first[b]).sum()),
        f"{a} passed, {b} failed": int((first[a] & ~first[b]).sum()),
        f"{a} failed, {b} passed": int((~first[a] & first[b]).sum()),
        f"{a} failed, {b} failed": int((~first[a] & ~first[b]).sum()),
    }


def summarise(table: pd.DataFrame) -> dict:
    summary = {"python": platform.python_version(), "cases": int(table["case_id"].nunique())}
    for version, rows in table.groupby("version"):
        first = rows[rows["run"] == 1]
        by_run = rows.groupby("run")["passed"].sum().astype(int).to_dict()
        same = rows.groupby("case_id")["passed"].nunique().eq(1).sum()
        summary[version] = {
            "passed_by_run": {str(k): v for k, v in by_run.items()},
            "pass_rate_run1": round(first["passed"].mean(), 4),
            "passed_by_group": first.groupby("group")["passed"].sum().astype(int).to_dict(),
            "mae_run1": round(first["abs_error"].mean(), 2),
            "mae_by_group": first.groupby("group")["abs_error"].mean().round(2).to_dict(),
            "same_result_all_runs": int(same),
            "same_output_all_runs": int(rows.groupby("case_id")["output"].nunique().eq(1).sum()),
            "fallbacks_run1": int(first["fallback"].sum()),
            "median_seconds_run1": round(statistics.median(first["seconds"]), 3),
            "max_seconds_run1": round(first["seconds"].max(), 3),
            "max_seconds_all_runs": round(rows["seconds"].max(), 3),
        }
    summary["V2_vs_V0"] = _box(table, "V2", "V0")
    summary["V2_vs_V1"] = _box(table, "V2", "V1")
    return summary


if __name__ == "__main__":
    results = collect()
    results = results.sort_values(["version", "run", "case_id"])
    results.to_csv(FOLDER / "results.csv", index=False)
    report = summarise(results)
    (FOLDER / "summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
