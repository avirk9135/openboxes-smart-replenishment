"""Replay the whole demo on a fresh database and save screens, console output and log lines.

Needs Microsoft Edge (used by Playwright). Output goes to docs/evidence.
"""

import contextlib
import os
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import psutil
from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "docs" / "evidence"
SERVICE, WEB = "http://127.0.0.1:8001/health", "http://127.0.0.1:8000/login"
START_LIMIT_SECONDS = 60


def wait_for(url: str) -> None:
    deadline = time.monotonic() + START_LIMIT_SECONDS
    while time.monotonic() < deadline:
        with contextlib.suppress(urllib.error.URLError):
            urllib.request.urlopen(url, timeout=2)  # noqa: S310 - fixed local address
            return
        time.sleep(0.5)
    raise RuntimeError(f"{url} did not start")


class Demo:
    def __init__(self, folder: Path) -> None:
        self.database = folder / "demo.db"
        self.log = folder / "forecast.log"
        self.lines: list[str] = []
        self.environment = {
            **os.environ,
            "FORECAST_API_KEY": secrets.token_hex(24),
            "SESSION_SECRET": secrets.token_hex(24),
            "DATABASE_PATH": str(self.database),
            "LOG_PATH": str(self.log),
        }

    def script(self, name: str) -> None:
        done = subprocess.run(  # noqa: S603 - fixed script names
            [sys.executable, f"scripts/{name}"],
            cwd=ROOT,
            env=self.environment,
            capture_output=True,
            text=True,
            check=False,
        )
        self.lines += [f"> python scripts\\{name}", done.stdout.strip() + done.stderr.strip(), ""]

    def server(self, name: str, url: str) -> subprocess.Popen:
        process = subprocess.Popen(  # noqa: S603 - fixed script names
            [sys.executable, f"scripts/{name}"],
            cwd=ROOT,
            env=self.environment,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        wait_for(url)
        return process

    def age_forecasts(self) -> None:
        """Pretend 37 hours have passed since the last good run."""
        with sqlite3.connect(self.database) as db:
            db.execute("UPDATE demand_forecast SET expires_at = '2000-01-01T00:00:00'")


def stop(process: subprocess.Popen) -> None:
    for child in psutil.Process(process.pid).children(recursive=True):
        child.kill()
    process.kill()
    process.wait()


def memory_mb(process: subprocess.Popen) -> float:
    root = psutil.Process(process.pid)
    family = [root, *root.children(recursive=True)]
    return sum(p.memory_info().rss for p in family) / 1024**2


def sign_in(page: Page, user: str) -> None:
    page.goto(WEB)
    page.select_option("#u", user)
    page.click("main button")
    page.wait_for_load_state()


def walk_through(page: Page, demo: Demo, service: subprocess.Popen) -> None:
    def shot(name: str) -> None:
        page.screenshot(path=EVIDENCE / f"{name}.png", full_page=True)

    sign_in(page, "demo-reviewer")
    shot("s01_dashboard")
    page.click("tr.pending a")
    shot("s04_review")
    page.fill("input[name=quantity]", "1500")
    page.select_option("select[name=reason_code]", "ONE_OFF_REQUEST")
    page.fill("textarea", "One large request in spring will not repeat")
    shot("s05_edit")
    page.click("button[value=EDIT]")
    page.wait_for_load_state()
    shot("s07_reorder_report")
    page.goto("http://127.0.0.1:8000/")
    page.click("tr:has-text('Insulin') a")
    shot("s06_empty_state")
    demo.lines += ["Forecast Service stopped", ""]
    stop(service)
    page.goto("http://127.0.0.1:8000/")
    page.click("text=Refresh forecasts")
    page.wait_for_load_state()
    shot("s03_outage_fresh_forecasts")
    demo.age_forecasts()
    page.goto("http://127.0.0.1:8000/")
    shot("s03_outage_fallback")
    sign_in(page, "demo-admin")
    page.goto("http://127.0.0.1:8000/monitor")
    shot("s10_monitor")
    sign_in(page, "demo-clerk")
    shot("access_denied")


def main() -> None:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        demo = Demo(Path(folder))
        demo.script("setup_demo.py")
        service = demo.server("run_service.py", SERVICE)
        idle = memory_mb(service)
        demo.script("nightly.py")
        busy = memory_mb(service)
        demo.lines += [f"Forecast Service memory: {idle:.0f} MB idle, {busy:.0f} MB after the run"]
        web = demo.server("run_web.py", WEB)
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel="msedge")
                walk_through(
                    browser.new_page(viewport={"width": 1400, "height": 900}), demo, service
                )
                browser.close()
        finally:
            stop(web)
        (EVIDENCE / "demo_console.txt").write_text("\n".join(demo.lines), encoding="utf-8")
        (EVIDENCE / "demo_forecast.log").write_bytes(demo.log.read_bytes())
    print(f"Saved evidence in {EVIDENCE}")


if __name__ == "__main__":
    main()
