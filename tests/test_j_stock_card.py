"""Group J: S08 Stock Card forecast tab and S09 Inventory Level form."""

import pytest
from fastapi.testclient import TestClient

from replenishment.domain.models import ForecastMode, Source
from replenishment.rules.input_validation import InputError, parse_inventory_level
from replenishment.web.app import create_app
from tests.conftest import DEPOT, read_log

VALID = {
    "product_id": "amox",
    "min_quantity": "400",
    "reorder_quantity": "900",
    "max_quantity": "3000",
    "lead_time_days": "30",
    "replenishment_period_days": "60",
    "forecast_mode": "AI_ASSISTED",
}


def open_as(depot, user="manager") -> TestClient:
    browser = TestClient(create_app(depot), base_url="http://127.0.0.1")
    browser.post("/login", data={"user_id": user})
    return browser


def test_tc50_valid_inventory_level_is_parsed(actual):
    command = parse_inventory_level(VALID)
    assert (command.min_quantity, command.reorder_quantity, command.max_quantity) == (
        400,
        900,
        3000,
    )
    assert command.forecast_mode is ForecastMode.AI_ASSISTED
    blank = parse_inventory_level({**VALID, "min_quantity": "", "max_quantity": " "})
    assert blank.min_quantity is None and blank.max_quantity is None
    edge = parse_inventory_level({**VALID, "lead_time_days": "365", "max_quantity": "1000000"})
    assert edge.lead_time_days == 365
    actual("Valid form, blank levels and boundary values (365 days, 1,000,000) accepted")


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("reorder_quantity", "5000", "min <= reorder <= max"),
        ("min_quantity", "-1", "between 0 and"),
        ("max_quantity", "lots", "whole number"),
        ("max_quantity", "12.5", "whole number"),
        ("lead_time_days", "0", "between 1 and 365"),
        ("replenishment_period_days", "", "is required"),
        ("forecast_mode", "MAGIC", "forecast_mode"),
        ("product_id", "<script>", "invalid format"),
    ],
)
def test_tc51_bad_inventory_level_is_rejected(field, value, message):
    with pytest.raises(InputError, match=message):
        parse_inventory_level({**VALID, field: value})


def test_tc52_stock_card_shows_stock_levels_and_source(make_depot, actual):
    depot = make_depot()
    with depot.database.connect() as db:
        db.execute(
            "INSERT INTO product_availability VALUES ('old', 'amox', ?, 'L0', '2020-01-01', 70)",
            (DEPOT,),
        )
    page = open_as(depot).get("/products/amox/stock-card")
    assert page.status_code == 200
    assert "Expired, not counted" in page.text
    assert "Usable stock: <b>500</b>" in page.text
    assert "Rule-based (AI unavailable)" in page.text
    assert "/products/amox/inventory-level" in page.text
    assert "<svg" in page.text
    assert open_as(depot).get("/products/nope/stock-card").status_code == 400
    assert open_as(depot, "clerk").get("/products/amox/stock-card").status_code == 403
    actual("Expired lot shown but not counted; source label shown; unknown 400; clerk 403")


def test_tc53_saved_level_changes_the_report_and_is_logged(make_depot, stub, actual):
    depot = make_depot(stub.url)
    depot.refresh_job.run(DEPOT)
    assert depot.reorder.reorder_report(DEPOT)[0].estimate.source is Source.AI
    browser = open_as(depot)
    form = {k: v for k, v in VALID.items() if k != "product_id"}
    saved = browser.post(
        "/products/amox/inventory-level", data={**form, "forecast_mode": "AVERAGE"}
    )
    assert "Inventory level saved" in saved.text
    line = depot.reorder.reorder_report(DEPOT)[0]
    assert line.quantity_by_max == 2500  # new max 3000 - 500 available
    assert line.estimate.source is Source.RULE
    event = next(e for e in read_log(depot) if e["event"] == "inventory_level_changed")
    assert event["user_id"] == "manager"
    assert event["changed"] == {
        "max_quantity": [2000, 3000],
        "forecast_mode": ["AI_ASSISTED", "AVERAGE"],
    }
    bad = browser.post("/products/amox/inventory-level", data={**form, "min_quantity": "5000"})
    assert bad.status_code == 400
    assert depot.levels.find(DEPOT, "amox")["min_quantity"] == 400
    actual("Max 2000 -> 3000 gives order 2500; mode AVERAGE gives Rule-based; change logged")
