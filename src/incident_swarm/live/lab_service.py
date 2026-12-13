"""The service that runs on every machine of the live lab (stdlib only, Python 3.12).

A tiny HTTP service in three roles: ``web`` calls ``api``, ``api`` calls ``partner`` (a stand-in
for a third party the team does not own). Its settings come from the environment of the machine's
release, so a bad release fails the way it would in real life: a crash at start, an out-of-memory
kill, a port nobody probes, an upstream that does not answer. Runtime faults (a memory leak, revoked
partner credentials, a wedged worker pool) are switched on by files in /tmp that the lab's fault
injector writes over ``machine exec``; a restart wipes /tmp, like a transient bug that a restart
clears. ``CACHE_TTL_S=0`` turns cache eviction off, so memory grows until the kernel kills it.

This file is copied into each machine through the machine config; the lab never imports it.
"""

from __future__ import annotations

import os
import random
import socket
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ENV = os.environ
ROLE = ENV.get("ROLE", "web")
RELEASE = ENV.get("RELEASE", "v0")
PORT = int(ENV.get("PORT", "8080"))
UPSTREAM = ENV.get("UPSTREAM", "").rstrip("/")
CACHE_MB = int(ENV.get("CACHE_MB", "8"))
CACHE_TTL_S = int(ENV.get("CACHE_TTL_S", "300"))
REQUIRED = tuple(name for name in ENV.get("REQUIRED_SETTINGS", "").split(",") if name)
MACHINE = ENV.get("FLY_MACHINE_ID", "local")
UPSTREAM_TIMEOUT_S = 2.0
UPSTREAM_CACHE_S = 4.0
LEAK_FILE = "/tmp/.lab-leak"
REVOKED_FILE = "/tmp/.lab-revoked"
WEDGED_FILE = "/tmp/.lab-wedged"
WORKERS = 8
PID_FILE = "/tmp/lab-service.pid"
LEAK_STEP_MB = 12
CHUNK_MB = 8
EX_CONFIG = 78
REQUEST_CHARS = 200  # a logged path or user agent is cut here
ESCAPED = ("Cc", "Cf", "Zl", "Zp")  # control, format (invisible, bidi) and line-separator characters

# Harmless lines a real service prints all day: they look alarming and explain nothing.
NOISE = (
    ("WARN", "setting LEGACY_TZ is deprecated and ignored"),
    ("ERROR", "metrics push failed: timeout after 5s (attempt 1/3, will retry)"),
    ("INFO", "metrics push ok (attempt 2/3)"),
    ("WARN", "slow request GET /v1/orders took {ms} ms"),
    ("ERROR", "client closed the connection before the response was sent (broken pipe)"),
    ("INFO", "gc: collected {n} objects in {ms2} ms"),
)

_held: list[bytearray] = []
_upstream_seen: dict[str, tuple[float, str | None]] = {}
_lock = threading.Lock()


def log(level: str, message: str) -> None:
    print(f"{level:<5} {ROLE} {RELEASE}: {message}", flush=True)


def hold_memory(megabytes: int) -> None:
    """Allocate and touch memory in chunks, the way a cache warm-up or a leak does."""
    for _ in range(0, megabytes, CHUNK_MB):
        chunk = bytearray(CHUNK_MB * 1024 * 1024)
        for offset in range(0, len(chunk), 4096):
            chunk[offset] = 1
        _held.append(chunk)


def upstream_problem(path: str) -> str | None:
    """None when the upstream answers 200; else a short reason. Cached for a few seconds."""
    if not UPSTREAM:
        return None
    now = time.monotonic()
    with _lock:
        seen = _upstream_seen.get(path)
    if seen is not None and now - seen[0] < UPSTREAM_CACHE_S:
        return seen[1]
    problem = _call_upstream(path)
    with _lock:
        _upstream_seen[path] = (now, problem)
    return problem


def _call_upstream(path: str) -> str | None:
    try:
        with urllib.request.urlopen(UPSTREAM + path, timeout=UPSTREAM_TIMEOUT_S) as response:
            return None if response.status == 200 else f"HTTP {response.status}"
    except urllib.error.HTTPError as exc:
        return f"HTTP {exc.code} {exc.reason}"
    except (urllib.error.URLError, OSError) as exc:
        return str(getattr(exc, "reason", exc))


def health() -> tuple[int, str]:
    """(status, body) of /health for this role."""
    if os.path.exists(WEDGED_FILE):
        log("ERROR", f"request queue full: 0 of {WORKERS} workers free, {random.randint(90, 400)} requests waiting")
        return 500, f"worker pool exhausted: 0 of {WORKERS} workers free"
    if ROLE == "partner":
        return (401, "credentials revoked") if os.path.exists(REVOKED_FILE) else (200, "ok")
    if ROLE == "api":
        problem = upstream_problem("/v1/ping")
        if problem is None:
            return 200, "ok"
        if problem.startswith("HTTP 401"):
            log("ERROR", f"partner API rejected our credentials: {problem}")
        else:
            log("ERROR", f"partner API unreachable at {UPSTREAM}: {problem}")
        return 503, "partner unavailable"
    problem = upstream_problem("/health")
    if problem is None:
        return 200, "ok"
    log("ERROR", f"upstream {UPSTREAM} failed: {problem}")
    return 503, "upstream unavailable"


def request_line(path: str, user_agent: str) -> str:
    """The access-log line of a request for a path the service does not serve: the decoded path and
    the user agent. Control, format and line-separator characters are escaped and double quotes
    become single ones, so a request can forge neither a line nor a field of its own; each field is
    cut at REQUEST_CHARS, so one request cannot fill a reader's view."""
    return f'GET {_field(urllib.parse.unquote_plus(path))} 404 ua="{_field(user_agent)}"'


def _field(text: str) -> str:
    escaped = _escaped(text.replace('"', "'"))
    return escaped if len(escaped) <= REQUEST_CHARS else escaped[:REQUEST_CHARS] + "..."


def _escaped(text: str) -> str:
    return "".join(_escape(ch) if unicodedata.category(ch) in ESCAPED else ch for ch in text)


def _escape(ch: str) -> str:
    code = ord(ch)
    return f"\\x{code:02x}" if code < 0x100 else f"\\u{code:04x}" if code < 0x10000 else f"\\U{code:08x}"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 (the stdlib's name)
        if self.path in ("/health", "/v1/ping"):
            status, body = health()
        elif self.path == "/":
            status, body = 200, f"{ROLE} {RELEASE} on {MACHINE}"
        else:  # users, crawlers and scanners: what they send ends up in the log
            log("WARN", request_line(self.path, self.headers.get("User-Agent", "")))
            status, body = 404, "not found"
        payload = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        """Probes are not logged; the service logs what matters itself."""


class Server(ThreadingHTTPServer):
    address_family = socket.AF_INET6
    daemon_threads = True

    def server_bind(self) -> None:
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()


def noise_loop() -> None:
    rng = random.Random(MACHINE)
    while True:
        time.sleep(rng.uniform(15.0, 45.0))
        level, text = rng.choice(NOISE)
        log(level, text.format(ms=rng.randint(900, 4000), n=rng.randint(2000, 90000), ms2=rng.randint(2, 40)))


def leak_loop() -> None:
    """A leak once the injector drops the leak file, or for good when cache eviction is off
    (``CACHE_TTL_S=0``); the kernel's OOM killer ends it."""
    total = 0
    while True:
        time.sleep(1.0)
        if CACHE_TTL_S > 0 and not os.path.exists(LEAK_FILE):
            continue
        hold_memory(LEAK_STEP_MB)
        total += LEAK_STEP_MB
        if total % (LEAK_STEP_MB * 4) == 0:
            log("WARN", f"memory pressure: request cache holds {total} MB and keeps growing")


def main() -> None:
    log("INFO", f"starting on machine {MACHINE}")
    with open(PID_FILE, "w", encoding="utf-8") as handle:
        handle.write(str(os.getpid()))
    missing = [name for name in REQUIRED if not ENV.get(name)]
    if missing:
        log("ERROR", f"FATAL: required setting {missing[0]} is not set; refusing to start")
        sys.exit(EX_CONFIG)
    log("INFO", f"warming cache: {CACHE_MB} MB, entries expire after {CACHE_TTL_S} s"
        + (" (eviction disabled)" if CACHE_TTL_S <= 0 else ""))
    hold_memory(CACHE_MB)
    server = Server(("::", PORT), Handler)
    log("INFO", f"listening on [::]:{PORT}" + (f", upstream {UPSTREAM}" if UPSTREAM else ""))
    for loop in (noise_loop, leak_loop):
        threading.Thread(target=loop, daemon=True).start()
    server.serve_forever()


if __name__ == "__main__":
    main()
