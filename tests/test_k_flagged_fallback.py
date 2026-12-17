"""Group K (Assignment 4): flagged items use seasonal naive instead of the 12-month average.

A3 already used TC-40 to TC-53, so the new tests start at TC-54.
"""

from fastapi.testclient import TestClient

from replenishment.ai.forecaster import AverageDemandForecaster, SeasonalNaiveForecaster
from replenishment.domain.models import Source
from replenishment.web.app import create_app
from tests.conftest import DEPOT, IRREGULAR, NOW, REGULAR, forecasts

LAST_YEAR = sum(round(v) for v in REGULAR[-12:-9])  # same 3 months a year before the horizon


def line(depot):
    return depot.reorder.reorder_report(DEPOT)[0]


def seasonal(depot):
    rules = depot.stock.stock_rules(DEPOT, NOW.date())
    forecaster = SeasonalNaiveForecaster(depot.demand, AverageDemandForecaster(depot.demand))
    return forecaster.forecast(DEPOT, rules, NOW)


def test_tc54_one_year_of_history_is_the_boundary(make_depot, actual):
    year = [float(m) for m in range(10, 130, 10)]  # 12 months: 10, 20, ..., 120
    depot = make_depot(products={"twelve": year, "eleven": year[1:]})
    result = seasonal(depot)
    assert result["twelve"].quantity == 10 + 20 + 30
    assert result["twelve"].basis == "same 3 months last year"
    eleven = result["eleven"]
    assert eleven.basis == "12-month average"
    assert eleven.quantity == sum(year[1:]) / 12 * 3
    actual("12 months: seasonal naive 60; 11 months: 12-month average 412.5")


def test_tc55_negative_month_falls_back_to_the_average(make_depot, actual):
    depot = make_depot()
    with depot.database.connect() as db:
        db.execute(
            "INSERT INTO product_demand_details VALUES "
            "('neg', 'amox', ?, 'ward-a', '2026-01-20', -40, 0, NULL, -40)",
            (DEPOT,),
        )
    estimate = seasonal(depot)["amox"]
    assert estimate.basis == "12-month average"
    actual(f"Negative month in history: seasonal naive refused, average {estimate.quantity:.0f}")


def test_tc56_broken_ai_output_uses_seasonal_naive(make_depot, stub, actual):
    stub.answer = forecasts(upper_80=float("nan"))
    depot = make_depot(stub.url)
    depot.refresh_job.run(DEPOT)
    estimate = line(depot).estimate
    assert estimate.source is Source.AWAITING_REVIEW
    assert estimate.quantity == LAST_YEAR
    assert estimate.quantity != 1500.0
    row = depot.forecasts.latest_valid(DEPOT, NOW)["amox"]
    assert row["status"] == "REJECTED_BY_RULE"
    actual(f"NaN range: REJECTED_BY_RULE; figure {estimate.quantity:.0f} = same months last year")


def test_tc57_timeout_still_uses_the_average(make_depot, stub, actual):
    stub.delay = 3
    depot = make_depot(stub.url, timeout=0.5)
    summary = depot.refresh_job.run(DEPOT)
    result = line(depot)
    assert summary.status == "FAILED"
    assert result.estimate.source is Source.AI_UNAVAILABLE
    assert result.estimate.quantity == result.monthly_average * 3
    actual("Timeout after 0.5 s: run FAILED; 'Rule-based (AI unavailable)', 12-month average")


def test_tc58_low_confidence_and_the_switch_back(make_depot, stub, actual):
    stub.answer = forecasts(width=0.6)
    seasonal_depot = make_depot(stub.url)
    seasonal_depot.refresh_job.run(DEPOT)
    average_depot = make_depot(stub.url, flagged_fallback="average")
    average_depot.refresh_job.run(DEPOT)
    new, old = line(seasonal_depot), line(average_depot)
    assert new.estimate.source is old.estimate.source is Source.AWAITING_REVIEW
    assert new.estimate.quantity == LAST_YEAR
    assert old.estimate.quantity == old.monthly_average * 3
    actual(
        f"PENDING_REVIEW: seasonal naive {new.estimate.quantity:.0f}; "
        f"FLAGGED_FALLBACK=average gives {old.estimate.quantity:.0f}"
    )


def test_tc59_irregular_items_keep_the_average(make_depot, real_service, actual):
    depot = make_depot(real_service, products={"venom": IRREGULAR})
    depot.refresh_job.run(DEPOT)
    estimate = line(depot).estimate
    assert estimate.source is Source.RULE
    assert estimate.basis == "12-month average"
    actual(f"Lumpy item: class {estimate.demand_class}, 12-month average {estimate.quantity:.0f}")


def test_tc60_screens_name_the_rule_in_use(make_depot, stub, actual):
    stub.answer = forecasts(width=0.6)
    depot = make_depot(stub.url)
    depot.refresh_job.run(DEPOT)
    browser = TestClient(create_app(depot), base_url="http://127.0.0.1")
    browser.post("/login", data={"user_id": "reviewer"})
    forecast_id = line(depot).estimate.forecast_id
    review = browser.get(f"/forecasts/{forecast_id}").text
    card = browser.get("/products/amox/stock-card").text
    assert "Figure in use now" in review
    assert "same 3 months last year" in review
    assert "same 3 months last year" in card
    actual("S04 and S08 show the figure in use and 'same 3 months last year'")
