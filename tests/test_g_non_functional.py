"""Group G: non-functional and security."""

import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from replenishment.config.settings import load_env_file, load_settings
from replenishment.web.app import create_app
from tests.conftest import DEPOT, REGULAR, read_log

ROOT = Path(__file__).resolve().parents[1]
AI_TARGET_SECONDS = 2.0
REPORT_TARGET_SECONDS = 3.0


def test_tc31_ai_response_time(make_depot, real_service, actual):
    depot = make_depot(real_service)
    rng = np.random.default_rng(42)
    times = []
    for i in range(50):
        history = [v * f for v, f in zip(REGULAR, rng.lognormal(0, 0.1, 48), strict=True)]
        started = time.perf_counter()
        depot.client.forecast_batch(f"r{i}", "ets-v1", 3, DEPOT, {"amox": history})
        times.append(time.perf_counter() - started)
    p50, p95 = np.quantile(times, [0.5, 0.95])
    assert p95 <= AI_TARGET_SECONDS
    actual(f"50 requests: median {p50 * 1000:.0f} ms, p95 {p95 * 1000:.0f} ms (target 2000 ms)")


def test_tc48_reorder_report_for_5000_products(make_depot, stub, actual):
    """REQ-07: the report must answer within 3 seconds at the 95th percentile."""
    depot = make_depot(stub.url)
    with depot.database.connect() as db:
        ids = [f"bulk-{i:04d}" for i in range(4999)]
        db.executemany("INSERT INTO product VALUES (?, ?, ?, 'Bulk', 1)", [(i, i, i) for i in ids])
        db.executemany(
            """INSERT INTO inventory_level (id, location_id, product_id, max_quantity,
                   forecast_mode) VALUES (?, ?, ?, 2000, 'AI_ASSISTED')""",
            [(f"level-{i}", DEPOT, i) for i in ids],
        )
        db.executemany(
            "INSERT INTO product_availability VALUES (?, ?, ?, 'L', '2030-01-01', 100)",
            [(f"lot-{i}", i, DEPOT) for i in ids],
        )
        db.executemany(
            "INSERT INTO product_demand_details VALUES (?, ?, ?, 'ward-a', ?, 10, 10, NULL, 10)",
            [
                (f"{i}-{m}", i, DEPOT, f"{2023 + (10 + m) // 12}-{(10 + m) % 12 + 1:02d}-16")
                for i in ids
                for m in range(36)
            ],
        )
    depot.refresh_job.run(DEPOT)
    times = []
    for _ in range(20):
        started = time.perf_counter()
        lines = depot.reorder.reorder_report(DEPOT)
        times.append(time.perf_counter() - started)
    p95 = float(np.quantile(times, 0.95))
    assert len(lines) == 5000
    actual(
        f"5,000 products, 20 runs: median {np.median(times):.2f} s, p95 {p95:.2f} s (target 3 s)"
    )
    assert p95 <= REPORT_TARGET_SECONDS


def test_tc32_simultaneous_requests(make_depot, real_service, actual):
    depot = make_depot(real_service, products={f"p{i}": REGULAR for i in range(5)})
    browser = TestClient(create_app(depot), base_url="http://127.0.0.1")
    browser.post("/login", data={"user_id": "manager"})

    def send(i: int) -> int:
        if i % 4 == 0:
            return browser.post("/forecasts/refresh").status_code
        return browser.get("/reorder-report").status_code

    with ThreadPoolExecutor(20) as pool:
        codes = list(pool.map(send, range(40)))
    runs = depot.forecasts.runs(DEPOT, limit=100)
    assert codes == [200] * 40
    assert [r["status"] for r in runs] == ["SUCCESS"] * 10
    lines = depot.reorder.reorder_report(DEPOT)
    assert len(lines) == 5
    assert all(x.estimate.source == "AI forecast" for x in lines)
    actual("40 requests from 20 threads: 0 errors; 10 of 10 runs SUCCESS; 5 items, no duplicates")


SECRET_PATTERNS = re.compile(
    r"(AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{36}|sk-[A-Za-z0-9-]{20,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY|(?:API_KEY|SECRET|PASSWORD|TOKEN)=[^\s\"'+]{8,})"
)


def test_tc33_no_secrets_in_the_repository(actual, monkeypatch, tmp_path):
    def git(*arguments: str) -> str:
        return subprocess.run(  # noqa: S603 - fixed git commands
            ["git", *arguments],  # noqa: S607
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
            encoding="utf-8",
            errors="replace",
        ).stdout

    history = git("log", "-p", "--all")
    assert SECRET_PATTERNS.findall(history) == []
    assert ".env" not in git("ls-files").splitlines()
    env_file = ROOT / ".env"
    if env_file.exists():
        values = [
            line.split("=", 1)[1]
            for line in env_file.read_text().splitlines()
            if line.startswith(("FORECAST_API_KEY=", "SESSION_SECRET="))
        ]
        assert not any(value and value in history for value in values)
    for name in ("FORECAST_API_KEY", "SESSION_SECRET"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RuntimeError, match="FORECAST_API_KEY, SESSION_SECRET"):
        load_settings(str(tmp_path / "missing.env"))
    commits = git("rev-list", "--all", "--count").strip()
    actual(f"{commits} commits scanned, 0 secrets; .env not tracked; start refused without keys")


def test_settings_come_from_the_environment(monkeypatch, tmp_path):
    for name in ("FORECAST_API_KEY", "SESSION_SECRET", "FORECAST_MODEL"):
        monkeypatch.setenv(name, "from-environment")
    file = tmp_path / ".env"
    file.write_text("# comment\nFORECAST_MODEL=from-file\n")
    load_env_file(file)
    assert load_settings(str(file)).forecast_model == "from-environment"


def test_tc34_access_control(make_depot, stub, actual):
    depot = make_depot(stub.url)
    depot.refresh_job.run(DEPOT)
    browser = TestClient(create_app(depot), base_url="http://127.0.0.1")
    assert "Sign in" in browser.get("/").text
    forecast_id = next(iter(depot.forecasts.latest_valid(DEPOT, depot.clock()).values()))["id"]
    browser.post("/login", data={"user_id": "manager"})
    form = {"forecast_id": forecast_id, "action": "REJECT"}
    assert browser.post("/forecasts/review", data=form).status_code == 403
    assert browser.get("/monitor").status_code == 403
    assert browser.post("/monitor/activate", data={"model": "theta-v1"}).status_code == 403
    browser.post("/login", data={"user_id": "clerk"})
    assert browser.get("/reorder-report").status_code == 403
    denied = [e["path"] for e in read_log(depot) if e["event"] == "access_denied"]
    assert len(denied) == 5  # the clerk is also turned away from the dashboard after login
    assert depot.forecasts.reviews() == []
    actual("5 of 5 forbidden requests got HTTP 403 and were logged; nothing changed")
