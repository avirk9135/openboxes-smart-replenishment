"""Group D: integration and data."""

import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from replenishment.services.review_service import CurrentUser
from replenishment.web.app import create_app
from tests.conftest import DEPOT, KEY, NOW, forecasts, read_log

EXISTING_TABLES = (
    "location",
    "product",
    "user",
    "user_role",
    "requisition",
    "requisition_item",
    "product_availability",
    "product_demand_details",
    "inventory_level",
)


def reviewer(depot) -> CurrentUser:
    return CurrentUser("reviewer", *depot.stock.users()["reviewer"])


def rows(depot, table) -> list[tuple]:
    with depot.database.connect() as db:
        return [tuple(r) for r in db.execute(f"SELECT * FROM {table} ORDER BY 1")]  # noqa: S608


def test_tc15_complete_operation(make_depot, real_service, actual):
    depot = make_depot(real_service)
    browser = TestClient(create_app(depot), base_url="http://127.0.0.1")
    browser.post("/login", data={"user_id": "manager"})
    page = browser.post("/forecasts/refresh").text
    assert "Forecast run SUCCESS: 1 items processed" in page
    assert "AI forecast</span>" in page
    line = depot.reorder.reorder_report(DEPOT)[0]
    assert f"{line.suggested_quantity:,}" in page
    assert len(rows(depot, "demand_forecast")) == 1
    actual(
        f"Refresh through the screen: 1 forecast stored; order {line.suggested_quantity} "
        "shown with the label 'AI forecast'"
    )


def test_tc16_result_is_stored_with_metadata(make_depot, stub, actual):
    depot = make_depot(stub.url)
    depot.refresh_job.run(DEPOT)
    row = depot.forecasts.latest_valid(DEPOT, NOW)["amox"]
    assert (row["product_id"], row["location_id"], row["model_version"]) == (
        "amox",
        DEPOT,
        "ets-v1",
    )
    assert (row["quantity_forecast"], row["status"]) == (1500.0, "AUTO_ACCEPTED")
    assert row["confidence_score"] == pytest.approx(0.8)
    assert row["date_created"] == NOW.isoformat()
    assert row["expires_at"] == (NOW + timedelta(hours=36)).isoformat()
    actual("Row holds 1500, 0.80, ets-v1, created and expiry time, product and depot id")


def test_tc17_log_is_complete_and_safe(make_depot, stub, actual):
    depot = make_depot(stub.url)
    depot.refresh_job.run(DEPOT)
    event = next(e for e in read_log(depot) if e["event"] == "ai_forecast")
    assert {"request_id", "input", "output", "confidence", "latency_ms", "model_version"} <= set(
        event
    )
    depot.log.write("test", text=f"key is {KEY}")
    text = json.dumps(read_log(depot))
    assert KEY not in text
    assert "Ward A" not in text
    assert "ward-a" not in text
    actual("All 6 fields logged; API key masked as ***; no ward name in the log")


def test_tc18_review_is_saved_as_feedback(make_depot, stub, actual):
    stub.answer = forecasts(width=0.6)
    depot = make_depot(stub.url, products={"a": [500] * 47 + [510], "b": [300] * 47 + [310]})
    depot.refresh_job.run(DEPOT)
    ids = {p: r["id"] for p, r in depot.forecasts.latest_valid(DEPOT, NOW).items()}
    depot.reviews.decide({"forecast_id": ids["a"], "action": "ACCEPT"}, reviewer(depot))
    depot.reviews.decide(
        {"forecast_id": ids["b"], "action": "EDIT", "quantity": "1000", "reason_code": "OTHER"},
        reviewer(depot),
    )
    saved = {
        (r["action"], r["reviewer_id"], r["quantity_final"]) for r in depot.forecasts.reviews()
    }
    assert saved == {("ACCEPT", "reviewer", None), ("EDIT", "reviewer", 1000.0)}
    lines = {x.rule.product_id: x.estimate for x in depot.reorder.reorder_report(DEPOT)}
    assert (lines["a"].source, lines["b"].source) == ("AI forecast", "Edited by reviewer")
    assert lines["b"].quantity == 1000
    actual("ACCEPT and EDIT stored with reviewer id and time; edited value 1000 is in use")


def test_tc19_existing_records_are_unchanged(make_depot, stub, actual):
    stub.answer = forecasts(width=0.6)
    depot = make_depot(stub.url)
    before = {t: rows(depot, t) for t in EXISTING_TABLES}
    depot.refresh_job.run(DEPOT)
    row = depot.forecasts.latest_valid(DEPOT, NOW)["amox"]
    depot.reviews.decide({"forecast_id": row["id"], "action": "ACCEPT"}, reviewer(depot))
    depot.reorder.reorder_report(DEPOT)
    assert before == {t: rows(depot, t) for t in EXISTING_TABLES}
    actual(f"{len(EXISTING_TABLES)} existing tables identical before and after")


def test_tc43_payload_holds_only_ids_and_numbers(make_depot, stub, actual):
    depot = make_depot(stub.url)
    depot.refresh_job.run(DEPOT)
    payload = stub.received[0]
    assert set(payload) == {"request_id", "model_version", "horizon_months", "series"}
    assert set(payload["series"][0]) == {"product_id", "location_id", "monthly_demand"}
    assert all(isinstance(v, float) for v in payload["series"][0]["monthly_demand"])
    actual("Payload fields: ids, model version, horizon and monthly totals only")


def test_tc44_old_forecasts_are_purged(make_depot, stub, actual):
    moment = {"now": NOW}
    depot = make_depot(stub.url, clock=lambda: moment["now"])
    depot.refresh_job.run(DEPOT)
    old = depot.forecasts.latest_valid(DEPOT, NOW)["amox"]["id"]
    depot.reviews.decide({"forecast_id": old, "action": "ACCEPT"}, reviewer(depot))
    moment["now"] = NOW + timedelta(days=729)
    assert depot.refresh_job.purge() == 0
    moment["now"] = NOW + timedelta(days=731)
    assert depot.refresh_job.purge() == 1
    assert rows(depot, "forecast_review") == []
    actual("Kept after 729 days, deleted with its review after 731 days")


def test_tc47_review_decision_survives_the_next_run(make_depot, stub, actual):
    """Found while designing the job: a nightly run must not undo yesterday's decision."""
    stub.answer = forecasts(width=0.6)
    moment = {"now": NOW}
    depot = make_depot(stub.url, clock=lambda: moment["now"])
    depot.refresh_job.run(DEPOT)
    first = depot.forecasts.latest_valid(DEPOT, NOW)["amox"]["id"]
    depot.reviews.decide({"forecast_id": first, "action": "ACCEPT"}, reviewer(depot))
    moment["now"] = NOW + timedelta(days=1)
    depot.refresh_job.run(DEPOT)
    assert depot.reorder.reorder_report(DEPOT)[0].estimate.source == "AI forecast"
    stub.answer = forecasts(quantity=1900, width=0.6)
    moment["now"] = NOW + timedelta(days=2)
    depot.refresh_job.run(DEPOT)
    after = depot.reorder.reorder_report(DEPOT)[0].estimate.source
    assert after == "Rule-based (waiting for review)"
    actual("Same forecast: decision kept. Changed forecast (1500 to 1900): review asked again")
