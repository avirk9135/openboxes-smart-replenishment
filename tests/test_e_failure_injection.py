"""Group E: failure injection. Each fault is really caused, not simulated in the code."""

import socket
import time
from datetime import timedelta

import pytest
import requests

from replenishment.ai.service_client import ForecastServiceError
from replenishment.domain.models import Source
from tests.conftest import DEPOT, KEY, NOW, REGULAR, forecasts, read_log


def source(depot) -> str:
    return depot.reorder.reorder_report(DEPOT)[0].estimate.source


def line_quantity(depot) -> float:
    return depot.reorder.reorder_report(DEPOT)[0].estimate.quantity


def kinds(depot) -> list[str]:
    return [e["kind"] for e in read_log(depot) if e["event"] == "ai_call_failed"]


def test_tc20_service_is_down(make_depot, actual):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        closed_port = probe.getsockname()[1]
    depot = make_depot(f"http://127.0.0.1:{closed_port}")
    summary = depot.refresh_job.run(DEPOT)
    assert summary.status == "FAILED"
    assert depot.reorder.reorder_report(DEPOT)[0].suggested_quantity == 1500
    assert source(depot) == Source.AI_UNAVAILABLE
    assert kinds(depot) == ["UNAVAILABLE"]
    actual("Run FAILED, logged as UNAVAILABLE; report works with rule-based order 1500")


def test_tc21_answer_that_trickles_in_is_cut_off(make_depot, stub, actual):
    """Every byte arrives in time, but the whole answer would take about a minute."""
    stub.drip = 0.2
    depot = make_depot(stub.url, timeout=1.0)
    started = time.perf_counter()
    depot.refresh_job.run(DEPOT)
    seconds = time.perf_counter() - started
    assert seconds < 2.5
    assert source(depot) == Source.AI_UNAVAILABLE
    assert kinds(depot) == ["TIMEOUT"]
    actual(f"Dripping answer cut off after {seconds:.2f} s (limit 1.0 s); fallback used")


def test_tc22_bad_data_reaches_the_ai_layer(make_depot, stub, actual):
    depot = make_depot(stub.url)
    with depot.database.connect() as db:
        db.execute("UPDATE product_demand_details SET quantity_demand = -5 WHERE rowid = 7")
    summary = depot.refresh_job.run(DEPOT)
    assert stub.received == []
    assert (summary.status, summary.failed) == ("FAILED", 1)
    assert any(e["event"] == "input_rejected" for e in read_log(depot))
    assert source(depot) == Source.AI_UNAVAILABLE
    actual("Negative month refused by the second check; 0 model calls; logged; average used")


@pytest.mark.parametrize(
    ("fault", "flag"),
    [
        ({"demand_class": "MAGIC"}, "UNKNOWN_CLASS"),
        ({"lower_80": 9999.0}, "INTERVAL_OUT_OF_ORDER"),
        ({"model_version": ""}, "WRONG_MODEL_VERSION"),
        ({"upper_80": float("nan")}, "NOT_A_NUMBER"),
    ],
)
def test_tc23_impossible_output_is_blocked_and_flagged(make_depot, stub, fault, flag, actual):
    stub.answer = forecasts(**fault)
    depot = make_depot(stub.url)
    depot.refresh_job.run(DEPOT)
    assert source(depot) == Source.AWAITING_REVIEW
    row = depot.forecasts.latest_valid(DEPOT, NOW)["amox"]
    assert (row["status"], row["validation_flags"]) == ("REJECTED_BY_RULE", flag)
    assert line_quantity(depot) != 1500.0, "the blocked AI figure must not be used"
    actual(f"{flag}: blocked, rule-based figure used, shown in the review list")


def test_tc24_data_for_an_unknown_host_is_not_sent(make_depot, real_service, actual):
    depot = make_depot("http://forecast.example.com")
    depot.refresh_job.run(DEPOT)
    assert kinds(depot) == ["HOST_NOT_ALLOWED"]
    assert source(depot) == Source.AI_UNAVAILABLE
    series = {
        "product_id": "amox",
        "location_id": DEPOT,
        "monthly_demand": REGULAR,
        "ward_name": "Ward A",
    }
    body = {"request_id": "r1", "model_version": "ets-v1", "horizon_months": 3, "series": [series]}
    answer = requests.post(
        f"{real_service}/forecast/batch", json=body, headers={"X-Forecast-Key": KEY}, timeout=10
    )
    assert answer.status_code == 422
    actual("External host refused before any call and logged; extra field ward_name gives HTTP 422")


def test_tc25_wrong_credentials(make_depot, real_service, actual):
    wrong = "expired-key-123456"
    depot = make_depot(real_service, key=wrong)
    with pytest.raises(ForecastServiceError) as error:
        depot.client.forecast_batch("r1", "ets-v1", 3, DEPOT, {"amox": REGULAR})
    summary = depot.refresh_job.run(DEPOT)
    assert error.value.kind == "AUTH"
    assert source(depot) == Source.AI_UNAVAILABLE
    assert wrong not in str(read_log(depot)) + str(error.value) + summary.error
    assert wrong not in repr(depot.settings)
    actual("HTTP 401 handled as AUTH; average used; key absent from log, message and settings")


def test_tc46_outage_after_a_good_run(make_depot, stub, actual):
    """Fresh forecasts survive an outage for 36 hours, then the average takes over."""
    moment = {"now": NOW}
    depot = make_depot(stub.url, clock=lambda: moment["now"])
    depot.refresh_job.run(DEPOT)
    stub.status = 500
    moment["now"] = NOW + timedelta(hours=24)
    assert depot.refresh_job.run(DEPOT).status == "FAILED"
    assert source(depot) == Source.AI
    moment["now"] = NOW + timedelta(hours=37)
    assert source(depot) == Source.AI_UNAVAILABLE
    actual("24 h after the last good run: AI forecast still used; 37 h: average used")
