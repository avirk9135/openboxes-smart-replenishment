"""Assignment 4: run ONE version of the forecast module on the test set, end to end.

Started by evaluation/a4_compare.py as a separate process, so each version imports its own
code: `--code` is the folder of that version (the a3-final worktree for V1, this one for V2).
Every case gets a fresh depot database with one product and its monthly history; the real
Forecast Service of that version runs on a free local port.

    python evaluation/a4_runner.py --code DIR --version V2 --run 1 --out rows.csv
"""

import argparse
import csv
import json
import secrets
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

DEPOT = "depot-a4"
NOW = datetime(2026, 11, 15, 10, 0)
ITEM = "item"
SMALL = 12  # below this actual demand the absolute limit applies
RELATIVE_LIMIT = 0.25
ABSOLUTE_LIMIT = 3
FIELDS = [
    "case_id",
    "group",
    "version",
    "run",
    "output",
    "actual",
    "abs_error",
    "passed",
    "source",
    "demand_class",
    "fallback",
    "seconds",
]


def passes(forecast: float, actual: float) -> bool:
    """The pass rule of evaluation/a4/PASS_RULE.md."""
    if actual >= SMALL:
        return abs(forecast - actual) <= RELATIVE_LIMIT * actual
    return abs(forecast - actual) <= ABSOLUTE_LIMIT


def start_service(key: str) -> str:
    import uvicorn

    from forecast_service.app import create_app

    config = uvicorn.Config(create_app(key), host="127.0.0.1", port=0, log_level="error")
    server = uvicorn.Server(config)
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    return f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"


def build_depot(folder: Path, url: str, key: str, version: str, history: list[float]):
    from replenishment.config.settings import Settings
    from replenishment.container import Container

    container = Container(
        Settings(
            forecast_api_key=key,
            session_secret=secrets.token_hex(8),
            forecast_service_url=url,
            demand_forecaster="average" if version == "V0" else "ml",
            database_path=str(folder / "depot.db"),
            log_path=str(folder / "forecast.log"),
        ),
        lambda: NOW,
    )
    container.database.create_schema()
    first = NOW.year * 12 + NOW.month - 1 - len(history)
    with container.database.connect() as db:
        db.execute("INSERT INTO location VALUES (?, 'A4 depot')", (DEPOT,))
        db.execute("INSERT INTO location VALUES ('ward', 'Ward')")
        db.execute("INSERT INTO product VALUES (?, ?, ?, 'Test', 1)", (ITEM,) * 3)
        db.execute(
            """INSERT INTO inventory_level (id, location_id, product_id, min_quantity,
                   reorder_quantity, max_quantity, forecast_mode)
               VALUES ('level', ?, ?, 0, 0, 1000000, 'AI_ASSISTED')""",
            (DEPOT, ITEM),
        )
        for offset, quantity in enumerate(history):
            year, month = divmod(first + offset, 12)
            request = f"r{offset}"
            db.execute(
                "INSERT INTO requisition VALUES (?, ?, 'ISSUED', ?, 'ward', ?)",
                (request, request, DEPOT, f"{year}-{month + 1:02d}-16"),
            )
            db.execute(
                "INSERT INTO requisition_item VALUES (?, ?, ?, ?, ?, 'ORIGINAL', NULL)",
                (request, request, ITEM, round(quantity), round(quantity)),
            )
    container.demand.rebuild_details()
    for model in ("ets-v1", "theta-v1"):
        container.forecasts.register_model(model)
    container.forecasts.activate("ets-v1")
    return container


def run_case(case: dict, version: str, url: str, key: str) -> dict:
    history = json.loads(case["history"])
    with tempfile.TemporaryDirectory() as folder:
        depot = build_depot(Path(folder), url, key, version, history)
        started = time.perf_counter()
        if version != "V0":
            depot.refresh_job.run(DEPOT)
        estimate = depot.reorder.reorder_report(DEPOT)[0].estimate
        seconds = time.perf_counter() - started
    actual = float(case["actual"])
    source = str(estimate.source)
    return {
        "case_id": case["case_id"],
        "group": case["group"],
        "version": version,
        "output": round(estimate.quantity, 2),
        "actual": actual,
        "abs_error": round(abs(estimate.quantity - actual), 2),
        "passed": passes(estimate.quantity, actual),
        "source": source,
        "demand_class": estimate.demand_class or "",
        "fallback": version != "V0" and estimate.source.name not in ("AI", "EDITED"),
        "seconds": round(seconds, 4),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--code", required=True)
    parser.add_argument("--version", required=True, choices=["V0", "V1", "V2"])
    parser.add_argument("--run", type=int, default=1)
    parser.add_argument("--testset", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(Path(args.code).resolve()))
    key = secrets.token_hex(16)  # made up for this run only; never stored
    url = start_service(key)
    with open(args.testset, newline="", encoding="utf-8") as stream:
        cases = list(csv.DictReader(stream))
    with open(args.out, "w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        for case in cases:
            writer.writerow({**run_case(case, args.version, url, key), "run": args.run})


if __name__ == "__main__":
    main()
