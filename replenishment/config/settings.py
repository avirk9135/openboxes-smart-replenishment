"""Configuration. Every secret comes from the environment; nothing secret has a default."""

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    """Values the application needs. Secrets are hidden from repr() so they cannot be logged."""

    forecast_api_key: str = field(repr=False)
    session_secret: str = field(repr=False)
    forecast_service_url: str = "http://127.0.0.1:8001"
    forecast_allowed_hosts: tuple[str, ...] = ("127.0.0.1", "localhost")
    forecast_timeout_seconds: float = 30.0
    forecast_model: str = "ets-v1"
    demand_forecaster: str = "ml"
    flagged_fallback: str = "seasonal_naive"
    database_path: str = "openboxes_demo.db"
    log_path: str = "logs/forecast.log"


def load_env_file(path: Path) -> None:
    """Read KEY=VALUE lines from .env; real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        key, separator, value = line.partition("=")
        if separator and not line.lstrip().startswith("#"):
            os.environ.setdefault(key.strip(), value.strip())


def load_settings(env_file: str = ".env") -> Settings:
    """Build settings and stop early, with a clear message, if a secret is missing."""
    load_env_file(Path(env_file))
    missing = [k for k in ("FORECAST_API_KEY", "SESSION_SECRET") if not os.environ.get(k)]
    if missing:
        raise RuntimeError(f"Missing environment variables: {', '.join(missing)}")
    env = os.environ
    return Settings(
        forecast_api_key=env["FORECAST_API_KEY"],
        session_secret=env["SESSION_SECRET"],
        forecast_service_url=env.get("FORECAST_SERVICE_URL", Settings.forecast_service_url),
        forecast_allowed_hosts=tuple(
            env.get("FORECAST_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",")
        ),
        forecast_timeout_seconds=float(env.get("FORECAST_TIMEOUT_SECONDS", "30")),
        forecast_model=env.get("FORECAST_MODEL", Settings.forecast_model),
        demand_forecaster=env.get("DEMAND_FORECASTER", Settings.demand_forecaster),
        flagged_fallback=env.get("FLAGGED_FALLBACK", Settings.flagged_fallback),
        database_path=env.get("DATABASE_PATH", Settings.database_path),
        log_path=env.get("LOG_PATH", Settings.log_path),
    )
