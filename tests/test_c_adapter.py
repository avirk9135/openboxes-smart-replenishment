"""Group C: AI component and adapter."""

import time

import numpy as np
import pytest

from forecast_service.classifier import classify
from replenishment.ai.service_client import ForecastServiceError
from replenishment.domain.models import Source
from replenishment.services.model_gate import GateNotPassedError
from tests.conftest import DEPOT, IRREGULAR, REGULAR, forecasts, read_log

THRESHOLD = 0.60


def only_line(depot):
    return depot.reorder.reorder_report(DEPOT)[0]


def test_tc09_adapter_returns_the_standard_result(make_depot, stub, actual):
    stub.answer = forecasts(quantity=1500, width=0.2)
    depot = make_depot(stub.url)
    result = depot.client.forecast_batch("r1", "ets-v1", 3, DEPOT, {"amox": REGULAR}).forecasts[0]
    assert (result.quantity, result.lower, result.upper) == pytest.approx((1500, 1350, 1650))
    assert (result.model_version, result.latency_ms) == ("ets-v1", 1.0)
    depot.refresh_job.run(DEPOT)
    estimate = only_line(depot).estimate
    assert estimate.confidence == pytest.approx(0.8)
    actual("quantity 1500, range 1350-1650, confidence 0.80, model ets-v1, latency 1.0 ms")


def test_tc10_provider_is_swapped_by_configuration(make_depot, real_service, actual):
    depot = make_depot(real_service)
    depot.refresh_job.run(DEPOT)
    first = only_line(depot).estimate
    depot.forecasts.activate("theta-v1")
    depot.refresh_job.run(DEPOT)
    second = only_line(depot).estimate
    logged = [e["model_version"] for e in read_log(depot) if e["event"] == "ai_forecast"]
    assert logged == ["ets-v1", "theta-v1"]
    assert (first.model_version, second.model_version) == ("ets-v1", "theta-v1")
    actual(
        f"ets-v1 gave {first.quantity:.0f}, theta-v1 gave {second.quantity:.0f}; "
        "log shows both versions"
    )


@pytest.mark.parametrize(
    ("name", "body"),
    [
        ("empty body", b""),
        ("invalid JSON", b"{oops"),
        ("missing fields", {"forecasts": [{}]}),
        ("list instead of object", []),
        ("text as number", None),
    ],
)
def test_tc11_malformed_response_is_handled(make_depot, stub, name, body, actual):
    stub.answer = (lambda _: body) if body is not None else forecasts(quantity_forecast="lots")
    depot = make_depot(stub.url)
    with pytest.raises(ForecastServiceError) as error:
        depot.client.forecast_batch("r1", "ets-v1", 3, DEPOT, {"amox": REGULAR})
    assert error.value.kind == "MALFORMED"
    assert depot.refresh_job.run(DEPOT).status == "FAILED"
    assert only_line(depot).estimate.source == Source.AI_UNAVAILABLE
    actual(f"{name}: MALFORMED error handled, fallback used")


def test_tc12_high_confidence_is_accepted(make_depot, stub, actual):
    stub.answer = forecasts(width=1 - (THRESHOLD + 0.05))
    depot = make_depot(stub.url)
    depot.refresh_job.run(DEPOT)
    assert only_line(depot).estimate.source == Source.AI
    actual("Confidence 0.65: AUTO_ACCEPTED and used")


def test_tc13_low_confidence_waits_for_review(make_depot, stub, actual):
    stub.answer = forecasts(width=1 - (THRESHOLD - 0.05))
    depot = make_depot(stub.url)
    depot.refresh_job.run(DEPOT)
    line = only_line(depot)
    assert line.estimate.source == Source.AWAITING_REVIEW
    assert line.suggested_quantity == line.quantity_by_max
    actual("Confidence 0.55: PENDING_REVIEW, rule-based figure used")


def test_tc14_timeout_triggers_the_fallback(make_depot, stub, actual):
    stub.delay = 3
    depot = make_depot(stub.url, timeout=0.5)
    started = time.perf_counter()
    summary = depot.refresh_job.run(DEPOT)
    seconds = time.perf_counter() - started
    assert seconds < 1.5
    assert summary.status == "FAILED"
    assert only_line(depot).estimate.source == Source.AI_UNAVAILABLE
    assert any(e.get("kind") == "TIMEOUT" for e in read_log(depot))
    actual(f"Call cancelled after {seconds:.2f} s (limit 0.5 s); TIMEOUT logged; average used")


CLASS_FIXTURE = (
    [("SMOOTH", [100 + i % 5 for i in range(24 + n)]) for n in range(5)]
    + [("ERRATIC", [10, 10, 10, 10 * k] * 8) for k in (9, 12, 15, 20, 30)]
    + [("INTERMITTENT", ([0] * gap + [10]) * 12) for gap in (2, 3, 4, 5, 6)]
    + [("LUMPY", ([0] * gap + [10] + [0] * gap + [90]) * 6) for gap in (2, 3, 4, 5, 6)]
)


def test_tc40_classifier_on_twenty_known_series(actual):
    results = [(classify(np.array(series, dtype=float)), name) for name, series in CLASS_FIXTURE]
    correct = sum(found == name for found, name in results)
    assert correct == len(results) == 20
    assert classify(np.ones(23)) == "INSUFFICIENT_HISTORY"
    actual(f"{correct} of 20 classified correctly; 23 months gives INSUFFICIENT_HISTORY")


def test_tc41_every_regular_item_gets_a_forecast(make_depot, real_service, actual):
    products = {f"reg{i}": [v * (i + 1) for v in REGULAR] for i in range(6)}
    depot = make_depot(real_service, products={**products, "rare": IRREGULAR})
    depot.refresh_job.run(DEPOT)
    estimates = {x.rule.product_id: x.estimate for x in depot.reorder.reorder_report(DEPOT)}
    for product_id in products:
        estimate = estimates[product_id]
        assert estimate.model_version == "ets-v1"
        assert estimate.lower <= estimate.upper
    assert estimates["rare"].source == Source.RULE
    actual("6 of 6 regular items have a forecast with an 80% range; lumpy item is Rule-based")


def test_tc42_gate_blocks_a_weak_model(make_depot, stub, real_service, actual):
    stub.answer = forecasts(quantity=10.0)
    weak = make_depot(stub.url, active=None)
    with pytest.raises(GateNotPassedError):
        weak.gate.activate("ets-v1", DEPOT)
    assert weak.forecasts.active_model() is None
    assert weak.forecasts.models()[0]["backtest_wape"] > 0.9
    good = make_depot(real_service, active=None)
    score = good.gate.activate("ets-v1", DEPOT)
    assert good.forecasts.active_model()["name"] == "ets-v1"
    actual(
        f"Weak model refused; ets-v1 active with WAPE {score.model_wape:.1%} "
        f"against {score.baseline_wape:.1%}"
    )
