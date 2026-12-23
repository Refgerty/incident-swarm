"""A machine's logs from Grafana Loki instead of the platform's own log command.

A platform forgets: on Kubernetes the logs of a stopped machine go with its pod. A log store keeps them.
``WithLoki`` wraps any backend and answers only ``logs`` itself, with entries that look like the
platform's, so the citations, the evidence check and the injection filter run unchanged.

LOKI_TOKEN (with LOKI_USER for basic auth, as on Grafana Cloud) and LOKI_TENANT come from the environment.
"""

from __future__ import annotations

import base64
import os
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from datetime import UTC, datetime

from .flyapi import FlyAPI, FlyError
from .httpjson import base_url, call

MACHINE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
LABEL = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
WINDOW_S = 3600
LINES = 100  # as many as the platforms' own log commands give the swarm
SECOND = 10**9


@dataclass(frozen=True)
class LokiLogs:
    url: str
    label: str = "machine"  # the label that holds the machine's id
    auth: str = field(default="", repr=False)  # the Authorization header; "" sends none
    tenant: str = ""
    window_s: int = WINDOW_S
    limit: int = LINES

    def __post_init__(self) -> None:
        if not LABEL.fullmatch(self.label):
            raise ValueError(f"not a Loki label name: {self.label!r}")
        object.__setattr__(self, "url", base_url(self.url))

    def read(self, machine_id: str) -> list[dict]:
        """The machine's newest lines of the last ``window_s`` seconds, oldest first."""
        if not MACHINE_ID.fullmatch(machine_id):  # it goes into the query between quotes
            raise FlyError(f"not a machine id Loki can be asked for: {machine_id!r}")
        now = time.time_ns()
        query = urllib.parse.urlencode({
            "query": f'{{{self.label}="{machine_id}"}}', "start": now - self.window_s * SECOND, "end": now,
            "limit": self.limit, "direction": "backward"})
        headers = {"X-Scope-OrgID": self.tenant} if self.tenant else {}
        return entries(call("GET", f"{self.url}/loki/api/v1/query_range?{query}", headers, self.auth), machine_id)


class WithLoki:
    """A backend whose logs come from Loki; everything else is the backend's own."""

    def __init__(self, api: FlyAPI, loki: LokiLogs) -> None:
        self._api = api
        self._loki = loki

    def logs(self, machine_id: str | None = None) -> list[dict]:
        if machine_id is None:
            raise FlyError("Loki is asked for the logs of one machine at a time")
        return self._loki.read(machine_id)

    def __getattr__(self, name: str) -> object:
        return getattr(self._api, name)


def entries(answer: object, machine_id: str) -> list[dict]:
    """Loki's streams as one list of log entries, oldest first. Anything else is an error: an answer
    the swarm cannot read must not look like a machine that logged nothing."""
    try:
        data = answer["data"]  # type: ignore[index]
        if data["resultType"] != "streams":
            raise FlyError(f"Loki answered with {str(data['resultType'])[:40]!r} instead of log lines")
        rows = [(int(value[0]), str(value[1]), stream["stream"])  # each stream comes newest first
                for stream in data["result"] for value in reversed(stream["values"])]
        return [{"timestamp": _iso(at), "message": line, "level": str(labels.get("detected_level", "info")),
                 "instance": machine_id, "region": str(labels.get("region", ""))}
                for at, line, labels in sorted(rows, key=lambda row: row[0])]
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, OverflowError) as exc:
        raise FlyError(f"Loki's answer is not a list of log lines ({type(exc).__name__})") from None


def authorization(user: str, token: str) -> str:
    if not token:
        return ""
    return "Basic " + base64.b64encode(f"{user}:{token}".encode()).decode() if user else f"Bearer {token}"


def from_environment(url: str, label: str) -> LokiLogs:
    auth = authorization(os.environ.get("LOKI_USER", ""), os.environ.get("LOKI_TOKEN", ""))
    return LokiLogs(url, label, auth, os.environ.get("LOKI_TENANT", ""))


def _iso(at: int) -> str:
    stamp = datetime.fromtimestamp(at // SECOND, UTC).strftime("%Y-%m-%dT%H:%M:%S")
    return f"{stamp}.{at % SECOND // 1_000_000:03d}Z"
