"""A small HTTP server that answers like Grafana and Loki, for the tests of ``live/loki.py`` and ``live/grafana.py``.

The answers copy the shape the public Grafana at play.grafana.org gave on 2026-12-23: Loki's streams of
``[nanoseconds, line]`` pairs, newest first and split by labels, and Grafana's list of active alerts.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

SELECTOR = re.compile(r'^\{([a-z_]+)="([^"\\]*)"\}$')
LogsOf = Callable[[str], Sequence[Mapping[str, object]]]


def nanoseconds(stamp: object) -> str:
    whole = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    return str(int(whole.timestamp() * 1000) * 1_000_000)


def loki_answer(entries: Sequence[Mapping[str, object]], limit: int = 1000) -> dict:
    """Platform log entries as Loki returns them: one stream per level, each newest first."""
    streams: dict[str, list[list[str]]] = {}
    for entry in reversed(list(entries)[-limit:]):
        level = "error" if "ERROR" in str(entry["message"]) else "info"
        streams.setdefault(level, []).append([nanoseconds(entry["timestamp"]), str(entry["message"])])
    return {"status": "success", "data": {"resultType": "streams", "stats": {}, "result": [
        {"stream": {"detected_level": level, "region": "iad"}, "values": values}
        for level, values in streams.items()]}}


def alert(machine: str = "", state: str = "active", starts: str = "2026-12-23T20:00:00.000Z", fingerprint: str = "f1",
          labels: Mapping[str, str] | None = None, **fields: object) -> dict:
    """One alert as ``GET /api/alertmanager/grafana/api/v2/alerts`` lists it."""
    return {"annotations": {"summary": "a machine fails its health check"}, "endsAt": "0001-01-01T00:00:00.000Z",
            "fingerprint": fingerprint, "receivers": [{"name": "team"}], "startsAt": starts, "updatedAt": starts,
            "generatorURL": "https://grafana.example/alerting", "labels": {
                "alertname": "health check failing", **({"machine": machine} if machine else {}), **(labels or {})},
            "status": {"inhibitedBy": [], "silencedBy": [], "state": state}, **fields}


class FakeGrafana:
    """Loki and Grafana on one local port; every request is kept in ``requests``."""

    def __init__(self, logs_of: LogsOf = lambda machine: ()) -> None:
        self.logs_of = logs_of
        self.alerts: object = []
        self.annotations: list[dict] = []
        self.requests: list[tuple[str, str, dict[str, str]]] = []  # (method, path with query, headers)
        self.failures: list[int] = []  # statuses for the next requests, first one first
        self.raw: bytes | None = None  # when set, the body of every answer
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                fake._answer(self, "GET")

            def do_POST(self) -> None:  # noqa: N802
                fake._answer(self, "POST")

            def log_message(self, *args: object) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)

    def __enter__(self) -> FakeGrafana:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()

    def headers(self, position: int = -1) -> dict[str, str]:
        return self.requests[position][2]

    def query(self, position: int = -1) -> dict[str, str]:
        return {key: values[0] for key, values in parse_qs(urlsplit(self.requests[position][1]).query).items()}

    # -- one request -----------------------------------------------------------------------------
    def _answer(self, handler: BaseHTTPRequestHandler, method: str) -> None:
        body = handler.rfile.read(int(handler.headers.get("Content-Length") or 0))
        self.requests.append((method, handler.path, {k.lower(): v for k, v in handler.headers.items()}))
        if self.failures:
            return self._send(handler, self.failures.pop(0), {"message": "not now"})
        parts = urlsplit(handler.path)
        if parts.path.startswith("/moved/"):
            handler.send_response(302)
            handler.send_header("Location", handler.path.removeprefix("/moved"))
            handler.send_header("Content-Length", "0")
            handler.end_headers()
            return None
        if parts.path == "/loki/api/v1/query_range":
            query = {key: values[0] for key, values in parse_qs(parts.query).items()}
            match = SELECTOR.match(query["query"])
            entries = self.logs_of(match.group(2)) if match else ()
            return self._send(handler, 200, loki_answer(entries, int(query["limit"])))
        if parts.path == "/api/alertmanager/grafana/api/v2/alerts":
            return self._send(handler, 200, self.alerts)
        if parts.path == "/api/annotations" and method == "POST":
            self.annotations.append(json.loads(body))
            return self._send(handler, 200, {"message": "Annotation added", "id": len(self.annotations)})
        return self._send(handler, 404, {"message": "Not found"})

    def _send(self, handler: BaseHTTPRequestHandler, status: int, payload: object) -> None:
        data = json.dumps(payload).encode() if self.raw is None else self.raw
        handler.send_response(status)
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Content-Length", str(len(data)))
        handler.end_headers()
        handler.wfile.write(data)
