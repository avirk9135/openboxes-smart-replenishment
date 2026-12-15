"""Group A: input validation (deterministic)."""

import pytest

from replenishment.domain.models import ReviewAction
from replenishment.rules.input_validation import InputError, parse_review

LIMIT = 4500.0
VALID = {
    "forecast_id": "f-1",
    "action": "EDIT",
    "quantity": "1200",
    "reason_code": "OTHER",
    "comment": "Two wards close in May",
    "useful": "no",
}


def refuse(**changes) -> str:
    with pytest.raises(InputError) as error:
        parse_review({**VALID, **changes}, LIMIT)
    return str(error.value)


def test_tc01_valid_input_is_accepted(actual):
    command = parse_review(VALID, LIMIT)
    assert (command.action, command.quantity, command.useful) == (ReviewAction.EDIT, 1200.0, False)
    actual("Command built: EDIT, 1200.0, reason OTHER")


@pytest.mark.parametrize("missing", ["forecast_id", "action", "quantity", "reason_code"])
def test_tc02_missing_required_field_is_rejected(missing, actual):
    message = refuse(**{missing: ""})
    assert missing in message
    actual(message)


@pytest.mark.parametrize("bad", ["many", "12,5", "1e", "nan", "inf"])
def test_tc03_wrong_data_type_is_rejected(bad, actual):
    message = refuse(quantity=bad)
    assert "quantity must be" in message
    actual(f"'{bad}': {message}")


def test_tc04_out_of_range_value_is_rejected(actual):
    assert "between 0 and 4,500" in refuse(quantity="-1")
    assert "between 0 and 4,500" in refuse(quantity="4500.01")
    assert parse_review({**VALID, "quantity": "0"}, LIMIT).quantity == 0
    assert parse_review({**VALID, "quantity": "4500"}, LIMIT).quantity == LIMIT
    actual("-1 and 4500.01 refused; 0 and 4500 accepted")


def test_tc05_unsafe_or_oversized_input_is_refused(actual):
    assert "< or >" in refuse(comment="<script>alert(1)</script>")
    assert "longer than 500" in refuse(comment="x" * 501)
    assert "invalid format" in refuse(forecast_id="1' OR '1'='1")
    assert parse_review({**VALID, "comment": "x" * 500}, LIMIT).comment == "x" * 500
    actual("Script tag, 501 characters and SQL text in an id refused; 500 characters accepted")
