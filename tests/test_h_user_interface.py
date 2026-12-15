"""Group H: system tests through the web screens."""

import pytest
from fastapi.testclient import TestClient

from replenishment.web.app import create_app
from tests.conftest import DEPOT, IRREGULAR, REGULAR, forecasts


@pytest.fixture
def open_browser():
    def open_as(depot, user="reviewer") -> TestClient:
        browser = TestClient(create_app(depot), base_url="http://127.0.0.1")
        browser.post("/login", data={"user_id": user})
        return browser

    return open_as


def forecast_id(depot) -> str:
    return depot.reorder.reorder_report(DEPOT)[0].estimate.forecast_id


def test_tc35_results_are_labelled(make_depot, real_service, open_browser, actual):
    depot = make_depot(real_service, products={"amox": REGULAR, "venom": IRREGULAR})
    depot.refresh_job.run(DEPOT)
    page = open_browser(depot).get("/").text
    ai_row = next(r for r in page.split("<tr") if ">amox<" in r)
    rule_row = next(r for r in page.split("<tr") if ">venom<" in r)
    assert "AI forecast" in ai_row
    assert "High confidence" in ai_row
    assert "Rule-based" in rule_row
    assert "AI forecast" not in rule_row
    actual("amox: 'AI forecast', 'High confidence'; venom: 'Rule-based', 'No forecast'")


def test_tc36_fallback_is_shown(make_depot, open_browser, actual):
    browser = open_browser(make_depot())
    page = browser.post("/forecasts/refresh").text
    assert "AI forecasts are unavailable" in page
    assert "standard 12-month average" in page
    assert "Rule-based (AI unavailable)" in page
    assert browser.get("/reorder-report").status_code == 200
    actual("Amber notice and label 'Rule-based (AI unavailable)'; Reorder Report still opens")


def test_tc37_accept_edit_reject_regenerate(make_depot, stub, open_browser, actual):
    stub.answer = forecasts(width=0.6)
    depot = make_depot(stub.url)
    browser = open_browser(depot)
    expected = {
        "ACCEPT": "AI forecast",
        "REJECT": "Rule-based",
        "EDIT": "Edited by reviewer",
        "REGENERATE": "Rule-based (waiting for review)",
    }
    seen = {}
    for action in expected:
        browser.post("/forecasts/refresh")
        form = {
            "forecast_id": forecast_id(depot),
            "action": action,
            "quantity": "1234",
            "reason_code": "OTHER",
            "comment": "checked with ward",
        }
        assert browser.post("/forecasts/review", data=form).status_code == 200
        seen[action] = str(depot.reorder.reorder_report(DEPOT)[0].estimate.source)
    assert seen == expected
    assert sorted(r["action"] for r in depot.forecasts.reviews()) == sorted(expected)
    actual("; ".join(f"{a}: {s}" for a, s in seen.items()))


def test_tc49_pending_range_and_other_screens(make_depot, stub, open_browser, actual):
    stub.answer = forecasts(width=0.6)
    depot = make_depot(stub.url, products={"amox": REGULAR, "new": []})
    depot.refresh_job.run(DEPOT)
    browser = open_browser(depot)
    page = browser.get(f"/forecasts/{forecast_id(depot)}").text
    assert "<svg" in page
    assert "Low confidence" in page
    dashboard = browser.get("/").text
    row = next(r for r in dashboard.split("<tr") if ">amox<" in r)
    assert "1,050" not in row, "the AI range must not stand next to the rule-based figure"
    assert "0 of the 24 months" in browser.get("/products/new").text
    assert browser.get("/products/none").status_code == 400
    assert browser.get("/forecasts/none").status_code == 400
    bad = {"forecast_id": forecast_id(depot), "action": "EDIT", "quantity": "x"}
    assert "must be a number" in browser.post("/forecasts/review", data=bad).text
    assert "No items match" in browser.get("/reorder-report?category=None").text
    actual("Pending row shows the rule-based figure without the AI range; 5 other pages correct")


def test_monitor_and_blocked_forecast(make_depot, stub, open_browser):
    stub.answer = forecasts(quantity=-1.0)
    depot = make_depot(stub.url)
    depot.refresh_job.run(DEPOT)
    blocked = next(iter(depot.forecasts.latest_valid(DEPOT, depot.clock()).values()))["id"]
    browser = open_browser(depot)
    answer = browser.post("/forecasts/review", data={"forecast_id": blocked, "action": "ACCEPT"})
    assert "broke a business rule" in answer.text
    browser = open_browser(depot, "admin")
    assert "SUCCESS" in browser.get("/monitor").text
    assert "Not activated" in browser.post("/monitor/activate", data={"model": "theta-v1"}).text
    assert browser.post("/monitor/activate", data={"model": "nope"}).status_code == 400
    assert "Sign in" in browser.post("/logout").text
