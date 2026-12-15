"""Shared fixtures: a small depot, the real Forecast Service, and a stub that can misbehave."""

import json
import math
import threading
import time
from collections.abc import Callable
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import uvicorn

from forecast_service.app import create_app as create_service
from replenishment.config.settings import Settings
from replenishment.container import Container
from replenishment.domain.models import Role

KEY = "unit-test-key-0001"
NOW = datetime(2026, 11, 15, 10, 0)
DEPOT = "depot-central"
REGULAR = [400.0 + 5 * i + 60 * math.sin(i * math.pi / 6) + (i * 37 % 11) for i in range(48)]
IRREGULAR = [0.0, 0, 0, 12, 0, 0, 0, 0, 3, 0, 0, 30] * 4


class StubService:
    """Local HTTP server whose answer is set by the test. Counts and keeps every request."""

    def __init__(self) -> None:
        self.received: list[dict] = []
        self.answer: Callable[[dict], object] = forecasts()
        self.status = 200
        self.delay = 0.0
        self.drip = 0.0
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                stub.received.append(payload)
                time.sleep(stub.delay)
                body = stub.answer(payload)
                raw = body if isinstance(body, bytes) else json.dumps(body).encode()
                try:
                    self.send_response(stub.status)
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    for byte in raw if stub.drip else [raw]:
                        self.wfile.write(bytes([byte]) if stub.drip else byte)
                        self.wfile.flush()
                        time.sleep(stub.drip)
                except OSError:
                    pass  # the client gave up, which is what timeout tests want

            def log_message(self, *args) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


def forecasts(quantity=1500.0, width=0.2, **overrides) -> Callable[[dict], dict]:
    """Answer every series with the same forecast; `width` is the relative interval width."""

    def answer(payload: dict) -> dict:
        items = [
            {
                "product_id": s["product_id"],
                "location_id": s["location_id"],
                "demand_class": "SMOOTH",
                "quantity_forecast": quantity,
                "lower_80": quantity * (1 - width / 2),
                "upper_80": quantity * (1 + width / 2),
                "model_version": payload["model_version"],
                "model_detail": "stub",
                "latency_ms": 1.0,
                **overrides,
            }
            for s in payload["series"]
        ]
        return {"request_id": payload["request_id"], "forecasts": items, "errors": []}

    return answer


@pytest.fixture
def stub():
    service = StubService()
    yield service
    service.close()


@pytest.fixture(scope="session")
def real_service():
    """The real Forecast Service on a free local port."""
    config = uvicorn.Config(create_service(KEY), host="127.0.0.1", port=0, log_level="error")
    server = uvicorn.Server(config)
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True


@pytest.fixture
def make_depot(tmp_path):
    """Build a depot with one regular item; the first model is already active."""

    def build(url="http://127.0.0.1:9", now=NOW, products=None, active="ets-v1", **settings):
        clock = settings.pop("clock", lambda: now)
        container = Container(
            Settings(
                forecast_api_key=settings.pop("key", KEY),
                session_secret="unit-test-session",
                forecast_service_url=url,
                forecast_timeout_seconds=settings.pop("timeout", 20.0),
                database_path=str(tmp_path / f"depot{len(list(tmp_path.iterdir()))}.db"),
                log_path=str(tmp_path / "forecast.log"),
                **settings,
            ),
            clock,
        )
        container.database.create_schema()
        with container.database.connect() as db:
            db.execute("INSERT INTO location VALUES (?, 'Central Depot')", (DEPOT,))
            db.execute("INSERT INTO location VALUES ('ward-a', 'Ward A')")
            for name, roles in {
                "clerk": [Role.ASSISTANT],
                "manager": [Role.MANAGER],
                "reviewer": [Role.MANAGER, Role.REVIEWER],
                "admin": [Role.MANAGER, Role.ADMIN],
            }.items():
                db.execute("INSERT INTO user VALUES (?, ?)", (name, name))
                db.executemany("INSERT INTO user_role VALUES (?, ?)", [(name, r) for r in roles])
        for product_id, history in (products or {"amox": REGULAR}).items():
            add_product(container, product_id, history, now)
        container.demand.rebuild_details()
        for model in ("ets-v1", "theta-v1"):
            container.forecasts.register_model(model)
        if active:
            container.forecasts.activate(active)
        return container

    return build


def add_product(container, product_id, history, now=NOW, mode="AI_ASSISTED", maximum=2000):
    """One issued request per month; the last value is last month."""
    first = now.year * 12 + now.month - 1 - len(history)
    with container.database.connect() as db:
        db.execute("INSERT INTO product VALUES (?, ?, ?, 'Test', 1)", (product_id,) * 3)
        db.execute(
            """INSERT INTO inventory_level (id, location_id, product_id, min_quantity,
                   reorder_quantity, max_quantity, forecast_mode)
               VALUES (?, ?, ?, 400, 900, ?, ?)""",
            (f"level-{product_id}", DEPOT, product_id, maximum, mode),
        )
        db.execute(
            "INSERT INTO product_availability VALUES (?, ?, ?, 'L1', '2030-01-01', 500)",
            (f"lot-{product_id}", product_id, DEPOT),
        )
        for offset, quantity in enumerate(history):
            year, month = divmod(first + offset, 12)
            request = f"{product_id}-{offset}"
            db.execute(
                "INSERT INTO requisition VALUES (?, ?, 'ISSUED', ?, 'ward-a', ?)",
                (request, request, DEPOT, f"{year}-{month + 1:02d}-16"),
            )
            db.execute(
                "INSERT INTO requisition_item VALUES (?, ?, ?, ?, ?, 'ORIGINAL', NULL)",
                (request, request, product_id, round(quantity), round(quantity)),
            )


@pytest.fixture
def actual(record_property):
    """Store what the test really observed; the report copies it into 'Actual result'."""
    return lambda text: record_property("actual", text)


def read_log(container) -> list[dict]:
    return container.log.tail(10_000)[::-1]
