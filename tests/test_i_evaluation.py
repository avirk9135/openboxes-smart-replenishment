"""Group I: evaluation harness. Uses generated series, so no download is needed."""

import json

import numpy as np
import pytest

from evaluation.evaluate import METHODS, average, evaluate, sba, seasonal_naive, summarise


@pytest.fixture(scope="module")
def series():
    rng = np.random.default_rng(42)
    months = np.arange(60)
    regular = {f"r{i}": 200 + 3 * months + rng.normal(0, 15, 60) for i in range(4)}
    rare = {f"i{i}": np.where(rng.random(60) < 0.3, 9.0, 0.0) for i in range(2)}
    return {**regular, **rare}


def test_tc38_both_methods_run_on_the_same_cases(series, tmp_path, actual):
    frame = evaluate("depot", series, workers=1)
    assert len(frame) == 6 * 6
    assert not frame[METHODS].isna().any().any()
    target = tmp_path / "metrics.json"
    target.write_text(json.dumps(summarise(frame)))
    overall = json.loads(target.read_text())["test"]["overall"]
    assert all({"wape", "median_scaled_error"} <= set(v) for v in overall.values())
    actual(f"{len(frame)} cases, {len(METHODS)} methods, 0 missing outputs; metrics saved to file")


def test_tc39_evaluation_is_reproducible(series, actual):
    first, second = (summarise(evaluate("depot", series, workers=1)) for _ in range(2))
    for result in (first, second):
        for part in result.values():
            part.pop("latency_ms")
    assert first == second
    actual("Two runs with seed 42: every metric identical")


def test_simple_methods_match_hand_calculation():
    history = np.arange(1.0, 25.0)
    assert average(history) == np.mean(np.arange(13, 25)) * 3
    assert seasonal_naive(history) == 13 + 14 + 15
    assert sba(np.array([0.0, 4, 0, 4, 0, 4])) == pytest.approx(0.95 * 4 / 2 * 3)
    assert sba(np.zeros(5)) == 0


def test_future_months_never_reach_the_model(series):
    """Changing the held-out months must not change any forecast."""
    normal = evaluate("depot", {"r0": series["r0"]}, workers=1)
    changed = series["r0"].copy()
    changed[-3:] = 99_999
    tampered = evaluate("depot", {"r0": changed}, workers=1)
    last = normal["origin"].max()
    columns = ["Hybrid, reviewer accepts all", "Average (baseline)"]
    assert (
        normal.loc[normal.origin == last, columns].to_numpy()
        == tampered.loc[tampered.origin == last, columns].to_numpy()
    ).all()
