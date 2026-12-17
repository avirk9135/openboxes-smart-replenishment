"""Assignment 4: build the new test set of 32 cases (15 common, 10 rare, 7 difficult).

None of these cases was used in Assignment 3. Sources:
  * aus_retail (tsibbledata): monthly pharmaceutical retail turnover per Australian state,
    a dataset that Assignment 3 did not use. 1 unit = $100,000 of turnover.
  * carparts (expsmooth): only the parts that the Assignment 3 filter left out
    (fewer than 12 months with sales), so none of them was in the A3 test set.

The correct answer of every case is the real demand of the three months after the forecast
origin, read from the data. For the five "misleading" cases the history is changed on purpose
(see `difficult`) and the answer stays the real future, except for the level shift, whose
future is raised by the same factor.

Run:  python -m evaluation.a4_testset   (writes evaluation/a4/testset.csv)
"""

import hashlib
import json
import urllib.request
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import rdata

from evaluation import datasets

FOLDER = Path(__file__).with_name("a4")
RETAIL = (
    "aus_retail.rda",
    "https://raw.githubusercontent.com/tidyverts/tsibbledata/master/data/aus_retail.rda",
    "1826ec66b3d82edbde26c37d710f2fb5cf2c7044540f7f59c4480e1a987314cf",
)
PHARMACY = "Pharmaceutical, cosmetic and toiletry goods retailing"
HISTORY_MONTHS = 60
HORIZON = 3
UNITS_PER_MILLION = 10  # 1 unit = $100,000
MIN_SALES_MONTHS = 4
SPARSE_PARTS = 5


def _retail() -> dict[str, pd.Series]:
    """Pharmacy turnover per state, indexed by 'YYYY-MM', in units of $100,000."""
    name, url, checksum = RETAIL
    path = datasets.FOLDER / name
    datasets.FOLDER.mkdir(exist_ok=True)
    if not path.exists():
        urllib.request.urlretrieve(url, path)  # noqa: S310 - fixed https address above
    if hashlib.sha256(path.read_bytes()).hexdigest() != checksum:
        raise RuntimeError(f"{name} does not match the expected checksum")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        frame = pd.DataFrame(rdata.conversion.convert(rdata.parser.parse_file(path))["aus_retail"])
    frame = frame[frame["Industry"] == PHARMACY].copy()
    frame["label"] = pd.to_datetime(frame["Month"], unit="D").dt.strftime("%Y-%m")
    return {
        str(state): (group.set_index("label")["Turnover"] * UNITS_PER_MILLION).round()
        for state, group in frame.groupby("State")
    }


def _case(case_id, group, source, note, history, actual) -> dict:
    history = [float(v) for v in history]
    return {
        "case_id": case_id,
        "group": group,
        "source": source,
        "note": note,
        "months": len(history),
        "history": json.dumps(history),
        "actual": float(np.sum(actual)),
    }


def _window(series: pd.Series, origin: str, months: int = HISTORY_MONTHS):
    """History of `months` months ending at `origin` and the next three months."""
    end = series.index.get_loc(origin) + 1
    return series.iloc[end - months : end].to_numpy(), series.iloc[end : end + HORIZON].to_numpy()


def common(retail: dict[str, pd.Series]) -> list[dict]:
    """15 cases: every state at origin 2018-06, and seven states again at 2017-09."""
    cases = []
    origins = [("2018-06", sorted(retail)), ("2017-09", sorted(retail)[:-1])]
    for origin, states in origins:
        for state in states:
            history, actual = _window(retail[state], origin)
            note = f"{state}, pharmacy turnover, origin {origin}"
            case_id = f"C{len(cases) + 1:02d}"
            cases.append(_case(case_id, "common", "aus_retail", note, history, actual))
    return cases[:15]


def rare(retail: dict[str, pd.Series]) -> list[dict]:
    """10 cases: 5 sparse car parts, 3 new products, 2 items at the 24-month limit."""
    values = np.asarray(datasets._read("carparts.rda")["carparts"], dtype=float)
    cases = []
    for index, column in enumerate(values.T):
        sold = (column > 0).sum()
        unused_in_a3 = not np.isnan(column).any() and sold < datasets.MIN_NONZERO_MONTHS
        if unused_in_a3 and sold >= MIN_SALES_MONTHS and column[36:48].sum() > 0:
            note = f"carparts part-{index}: {sold} months with sales in 51 (left out in A3)"
            cases.append(
                _case(
                    f"R{len(cases) + 1:02d}", "rare", "carparts", note, column[:48], column[48:51]
                )
            )
        if len(cases) == SPARSE_PARTS:
            break
    for state, months, origin in [
        ("Tasmania", 14, "2016-03"),
        ("Australian Capital Territory", 18, "2016-08"),
        ("Northern Territory", 20, "2015-11"),
    ]:
        history, actual = _window(retail[state], origin, months)
        note = f"{state}, new product: only {months} months recorded, origin {origin}"
        cases.append(_case(f"R{len(cases) + 1:02d}", "rare", "aus_retail", note, history, actual))
    for state, origin in [("Western Australia", "2016-12"), ("South Australia", "2015-05")]:
        history, actual = _window(retail[state], origin, 24)
        note = f"{state}, exactly 24 months recorded (classifier limit), origin {origin}"
        cases.append(_case(f"R{len(cases) + 1:02d}", "rare", "aus_retail", note, history, actual))
    return cases


def difficult(retail: dict[str, pd.Series]) -> list[dict]:
    """7 cases whose history misleads; how each was changed is written in its note."""
    cases = []

    def add(note, history, actual):
        case_id = f"D{len(cases) + 1:02d}"
        cases.append(_case(case_id, "difficult", "aus_retail", note, history, actual))

    history, actual = _window(retail["Queensland"], "2018-03")
    spiked = history.copy()
    spiked[-1] *= 3
    add(
        "Queensland 2018-03: last month tripled (one bulk order recorded as demand)", spiked, actual
    )

    history, actual = _window(retail["Victoria"], "2018-02")
    gap = history.copy()
    gap[-2:] = 0
    add("Victoria 2018-02: last two months not recorded (zeros after a system outage)", gap, actual)

    history, actual = _window(retail["South Australia"], "2017-11")
    shifted = history.copy()
    shifted[-4:] *= 1.5
    add(
        "South Australia 2017-11: level up 50% in the last 4 months (new ward); future also x1.5",
        shifted,
        actual * 1.5,
    )

    history, actual = _window(retail["New South Wales"], "2017-12")
    add(
        "New South Wales 2017-12: origin right after the December peak (real data, unchanged)",
        history,
        actual,
    )

    history, actual = _window(retail["Western Australia"], "2017-08")
    migrated = history.copy()
    migrated[:12] = 0
    add(
        "Western Australia 2017-08: first year lost in a data migration (12 zeros)",
        migrated,
        actual,
    )

    history, actual = _window(retail["Tasmania"], "2018-04")
    halved = history.copy()
    halved[-12:-9] *= 0.5
    add(
        "Tasmania 2018-04: same quarter last year half recorded (misleads a seasonal rule)",
        halved,
        actual,
    )

    history, actual = _window(retail["Northern Territory"], "2016-09")
    add("Northern Territory 2016-09: smallest state, noisy (real data, unchanged)", history, actual)
    return cases


def build() -> pd.DataFrame:
    datasets.download()
    retail = _retail()
    frame = pd.DataFrame(common(retail) + rare(retail) + difficult(retail))
    FOLDER.mkdir(exist_ok=True)
    frame.to_csv(FOLDER / "testset.csv", index=False)
    return frame


if __name__ == "__main__":
    table = build()
    print(table.groupby("group").size().to_string())
    print(table[["case_id", "months", "actual", "note"]].to_string(index=False))
