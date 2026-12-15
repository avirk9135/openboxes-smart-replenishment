"""HTTP client for the Forecast Service: the only code that talks to the AI over the network."""

import json
import time
from collections.abc import Iterator, Mapping, Sequence
from urllib.parse import urlsplit

import requests

from replenishment.domain.models import BatchResult, ForecastResult, ItemFailure


CHUNK_SIZE = 50
READ_SIZE = 65_536


class ForecastServiceError(Exception):
    """The service could not be used. `kind` goes to the log; the text is safe to show."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


def in_chunks(histories: Mapping[str, Sequence[float]]) -> Iterator[dict[str, Sequence[float]]]:
    """Split a depot into requests small enough for one timeout each."""
    items = list(histories.items())
    for start in range(0, len(items), CHUNK_SIZE):
        yield dict(items[start : start + CHUNK_SIZE])


class ForecastServiceClient:
    def __init__(
        self, base_url: str, api_key: str, timeout_seconds: float, allowed_hosts: Sequence[str]
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._timeout = timeout_seconds
        self._allowed_hosts = frozenset(allowed_hosts)

    def forecast_batch(
        self,
        request_id: str,
        model_version: str,
        horizon_months: int,
        location_id: str,
        histories: Mapping[str, Sequence[float]],
    ) -> BatchResult:
        """Send IDs and monthly totals only, and return parsed but unchecked forecasts."""
        self._check_host()
        payload = {
            "request_id": request_id,
            "model_version": model_version,
            "horizon_months": horizon_months,
            "series": [
                {"product_id": p, "location_id": location_id, "monthly_demand": list(h)}
                for p, h in histories.items()
            ],
        }
        return _parse(self._post(payload))

    def _check_host(self) -> None:
        host = urlsplit(self._base_url).hostname
        if host not in self._allowed_hosts:
            raise ForecastServiceError("HOST_NOT_ALLOWED", "forecast host is not on the allow list")

    def _post(self, payload: dict) -> object:
        deadline = time.monotonic() + self._timeout
        try:
            with requests.Session() as session:
                session.trust_env = False  # no system proxy may see the data
                response = session.post(
                    f"{self._base_url}/forecast/batch",
                    json=payload,
                    headers={"X-Forecast-Key": self._api_key},
                    timeout=self._timeout,
                    allow_redirects=False,
                    stream=True,
                )
                body = self._read_before(deadline, response)
        except requests.Timeout as error:
            raise ForecastServiceError("TIMEOUT", "forecast service took too long") from error
        except requests.RequestException as error:
            raise ForecastServiceError("UNAVAILABLE", "forecast service not reachable") from error
        if response.status_code == requests.codes.unauthorized:
            raise ForecastServiceError("AUTH", "forecast service refused the credentials")
        if response.status_code != requests.codes.ok:
            raise ForecastServiceError("HTTP", f"forecast service answered {response.status_code}")
        try:
            return json.loads(body)
        except ValueError as error:
            raise ForecastServiceError("MALFORMED", "forecast service sent invalid JSON") from error

    @staticmethod
    def _read_before(deadline: float, response: requests.Response) -> bytes:
        """Read the answer piece by piece: `timeout` alone only limits the gap between bytes."""
        body = bytearray()
        while piece := response.raw.read1(READ_SIZE, decode_content=True):
            body += piece
            if time.monotonic() > deadline:
                raise requests.Timeout("total time limit reached")
        return bytes(body)


def _parse(body: object) -> BatchResult:
    try:
        forecasts = [
            ForecastResult(
                product_id=str(f["product_id"]),
                location_id=str(f["location_id"]),
                demand_class=str(f["demand_class"]),
                quantity=float(f["quantity_forecast"]),
                lower=float(f["lower_80"]),
                upper=float(f["upper_80"]),
                model_version=str(f["model_version"]),
                latency_ms=float(f["latency_ms"]),
            )
            for f in body["forecasts"]
        ]
        failures = [
            ItemFailure(str(e["product_id"]), e["demand_class"], str(e["reason"]))
            for e in body["errors"]
        ]
    except (KeyError, TypeError, ValueError) as error:
        raise ForecastServiceError("MALFORMED", "forecast service sent missing fields") from error
    return BatchResult(forecasts, failures)
