"""Append-only JSON log of AI calls and security events, with secrets masked."""

import json
import threading
from datetime import UTC, datetime
from pathlib import Path


class EventLog:
    def __init__(self, path: str, secrets: tuple[str, ...] = ()) -> None:
        self._path = Path(path)
        self._secrets = tuple(s for s in secrets if s)
        self._lock = threading.Lock()
        self._path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, event: str, **fields: object) -> None:
        record = {"time": datetime.now(UTC).isoformat(timespec="milliseconds"), "event": event}
        line = json.dumps({**record, **fields}, default=str)
        for secret in self._secrets:
            line = line.replace(secret, "***")
        with self._lock, self._path.open("a", encoding="utf-8") as stream:
            stream.write(line + "\n")

    def tail(self, limit: int = 20) -> list[dict]:
        if not self._path.exists():
            return []
        lines = self._path.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines[-limit:]][::-1]
