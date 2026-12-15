"""Group F: AI-specific behaviour, checked against ranges."""

import numpy as np
import pytest

from forecast_service.models import build_registry
from replenishment.domain.models import ForecastResult, Source
from replenishment.rules.guardrail import GuardrailLimits, check
from tests.conftest import DEPOT, IRREGULAR, REGULAR, forecasts


@pytest.fixture(scope="module")
def ets():
    return build_registry()["ets-v1"]


def test_tc26_repeated_runs_agree(ets, actual):
    history = np.array(REGULAR)
    results = {ets.forecast(history, 3) for _ in range(10)}
    assert len(results) == 1
    actual(f"10 runs, {len(results)} distinct output")


def test_tc27_small_input_changes_have_small_effects(ets, actual):
    history = np.array(REGULAR)
    base = ets.forecast(history, 3).total
    shifts = []
    for month in (-1, -6, -20):
        changed = history.copy()
        changed[month] *= 1.02
        shifts.append(abs(ets.forecast(changed, 3).total / base - 1))
    scaled = ets.forecast(history * 10, 3).total / base
    assert max(shifts) <= 0.03
    assert scaled == pytest.approx(10, rel=0.02)
    actual(
        f"2% change in one month moves the forecast by at most {max(shifts):.2%}; "
        f"10x units gives {scaled:.2f}x"
    )


UNUSUAL = {
    "3 months only": [10.0, 12, 11],
    "240 months": [100.0 + i % 12 for i in range(240)],
    "lumpy item": IRREGULAR,
    "constant demand": [250.0] * 36,
    "all zeros": [0.0] * 36,
    "one huge spike": [100.0 + i % 3 for i in range(47)] + [50_000.0],
}


@pytest.mark.parametrize("name", UNUSUAL)
def test_tc28_boundary_and_rare_inputs(make_depot, real_service, name, actual):
    depot = make_depot(real_service, products={"odd": UNUSUAL[name]})
    summary = depot.refresh_job.run(DEPOT)
    line = depot.reorder.reorder_report(DEPOT)[0]
    assert summary.status == "SUCCESS", summary
    if name in ("3 months only", "lumpy item", "all zeros"):
        assert line.estimate.source == Source.RULE
    if name == "one huge spike":
        assert line.estimate.source == Source.AWAITING_REVIEW
    actual(
        f"{name}: {line.estimate.source}, class {line.estimate.demand_class}, "
        f"figure {line.estimate.quantity:.0f}"
    )


def test_tc29_confidence_exactly_at_the_threshold(make_depot, stub, actual):
    stub.answer = forecasts(quantity=0.45, width=0.40)
    depot = make_depot(stub.url)
    depot.refresh_job.run(DEPOT)
    assert depot.reorder.reorder_report(DEPOT)[0].estimate.source == Source.AI

    def status(quantity: float, upper_share: float) -> str:
        result = ForecastResult(
            "p",
            "l",
            "SMOOTH",
            quantity,
            round(quantity * 0.8, 2),
            round(quantity * upper_share, 2),
            "m",
            1.0,
        )
        return check(result, 1e9, "m", GuardrailLimits()).status

    exact = [status(i / 20, 1.20) for i in range(1, 40_001)]
    above = [status(i * 10.0, 1.21) for i in range(1, 1001)]
    assert set(exact) == {"AUTO_ACCEPTED"}
    assert set(above) == {"PENDING_REVIEW"}
    actual("Width exactly 40%: accepted in 40,000 of 40,000 cases; 41%: review in 1,000 of 1,000")


def test_tc30_not_enough_data(make_depot, stub, actual):
    depot = make_depot(stub.url, products={"new": []})
    summary = depot.refresh_job.run(DEPOT)
    line = depot.reorder.reorder_report(DEPOT)[0]
    assert summary.status == "SUCCESS"
    assert stub.received == []
    assert (line.estimate.source, line.estimate.demand_class) == (
        Source.RULE,
        "INSUFFICIENT_HISTORY",
    )
    assert line.estimate.forecast_id is None
    actual("No model call; class INSUFFICIENT_HISTORY; label Rule-based; no prediction shown")
