"""Group B: deterministic business rules."""

import pytest

from replenishment.domain.models import DemandEstimate, Source
from replenishment.rules.reorder import quantity_to_order, target_stock
from tests.conftest import DEPOT, REGULAR, forecasts, read_log


def test_tc06_rules_give_the_same_output(make_depot, stub, actual):
    depot = make_depot(stub.url)
    depot.refresh_job.run(DEPOT)
    results = {str(depot.reorder.reorder_report(DEPOT)) for _ in range(10)}
    assert len(results) == 1
    actual("10 runs, 1 distinct result")


def test_tc07_output_that_breaks_a_rule_is_blocked(make_depot, stub, actual):
    stub.answer = forecasts(quantity=-50.0)
    depot = make_depot(stub.url)
    depot.refresh_job.run(DEPOT)
    line = depot.reorder.reorder_report(DEPOT)[0]
    assert not line.estimate.is_model_based
    assert line.suggested_quantity == 1500  # max 2000 - available 500
    event = next(e for e in read_log(depot) if e["event"] == "ai_forecast")
    assert event["status"] == "REJECTED_BY_RULE"
    assert "NEGATIVE_FORECAST" in event["flags"]
    actual(f"Forecast -50 blocked ({', '.join(event['flags'])}); rule-based order 1500 used")


def test_tc08_workflow_runs_without_the_ai(make_depot, actual):
    depot = make_depot(demand_forecaster="average")
    line = depot.reorder.reorder_report(DEPOT)[0]
    assert line.estimate.source == Source.RULE
    expected = sum(round(v) for v in REGULAR[-12:]) / 12
    assert line.monthly_average == pytest.approx(expected)
    assert line.suggested_quantity == 1500
    actual(f"DEMAND_FORECASTER=average: monthly demand {line.monthly_average:.1f}, order 1500")


ORDER_CASES = [  # target, available, expected
    (100, 40, 60),
    (100, 100, 0),
    (100, 140, 0),
    (0, 0, 0),
    (0, 5, 0),
    (99.2, 40, 60),
    (2000, 0, 2000),
    (1, 0, 1),
    (0.01, 0, 1),
    (None, 10, None),
]


def test_tc45_order_quantity_formula(actual):
    results = [quantity_to_order(target, available) for target, available, _ in ORDER_CASES]
    assert results == [expected for *_, expected in ORDER_CASES]
    estimate = DemandEstimate(900, Source.AI, lower=800, upper=1000)
    assert target_stock(estimate, 30, 60) == pytest.approx(1000)
    assert target_stock(estimate, 10, 35) == pytest.approx(450 + 100 * 0.5**0.5)
    actual(
        f"{len(ORDER_CASES)} of {len(ORDER_CASES)} fixtures exact; target stock exact in 2 cases"
    )
