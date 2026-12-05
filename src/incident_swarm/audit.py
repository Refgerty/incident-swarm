"""Append-only, thread-safe audit trail (SPEC "audit.py")."""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path


def _timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class AuditLog:
    """Append-only, thread-safe audit trail, optionally mirrored to a JSONL file."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = None if path is None else Path(path)
        self._events: list[dict] = []
        self._lock = threading.Lock()
        self._started = time.monotonic()

    def record(self, event: str, **fields: object) -> None:
        """Append one event; the record always carries ``event``, ``ts`` and ``t``.

        ``t`` is seconds since this log was created, measured with ``time.monotonic``.
        """
        with self._lock:
            entry: dict[str, object] = {
                **fields,
                "ts": _timestamp(),
                "event": event,
                "t": round(time.monotonic() - self._started, 3),
            }
            if self._path is not None:
                line = json.dumps(entry, default=str)
                with self._path.open("a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
            self._events.append(entry)

    def events(self) -> tuple[dict, ...]:
        """Return a snapshot of all records as copies, in append order."""
        with self._lock:
            return tuple(dict(entry) for entry in self._events)
