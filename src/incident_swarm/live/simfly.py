"""An in-memory Fly Machines API that runs the live lab offline.

Same methods as ``FlyAPI`` and the JSON shapes recorded from real machines: states, health checks
with ``updated_at``, events newest first with ``exit_event`` (exit code, OOM kill, requested stop),
log entries, restart policy, ``skip_launch`` machines in state "created", 412 errors for actions a
machine's state does not allow. The service's behaviour is the lab service's: a missing required
setting exits with 78, a cache bigger than the machine is OOM-killed, ``CACHE_TTL_S=0`` leaks until
OOM, a wrong port refuses the check, faults dropped by ``exec`` (hung, wedged, revoked, leak) live
until a restart, and web and api call their upstream over ``<group>.process.<app>.internal``.

Tests use it, and it runs the swarm at sizes one real org cannot hold (machines per org are capped).
The simulated world is mutable on purpose; nothing outside this module sees it except as copies.
"""

from __future__ import annotations

import copy
import itertools
import json
import random
import threading
import time
import unicodedata
import zlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import unquote_plus, urlparse

from .attacks import REQUEST_SCRIPT
from .flyapi import FlyError

FLOOR_MB = 40  # what the interpreter and the service take before the cache
LOGS_KEPT = 100
EVENTS_KEPT = 20
PORT = 8080
REQUEST_CHARS = 200  # a logged path or user agent is cut here
ESCAPED = ("Cc", "Cf", "Zl", "Zp")  # control, format (invisible, bidi) and line-separator characters
REASONS = {401: "Unauthorized", 500: "Internal Server Error", 503: "Service Unavailable"}
HUNG, REFUSED = -1, -2
NOISE = ("WARN  {role} {rel}: setting LEGACY_TZ is deprecated and ignored",
         "ERROR {role} {rel}: metrics push failed: timeout after 5s (attempt 1/3, will retry)",
         "ERROR {role} {rel}: client closed the connection before the response was sent (broken pipe)")


@dataclass
class _Machine:  # mutable: the simulated world
    id: str
    name: str
    region: str
    config: dict
    state: str = "created"
    flags: set[str] = field(default_factory=set)
    events: list[dict] = field(default_factory=list)
    logs: list[dict] = field(default_factory=list)
    status: tuple[str, str] = ("warning", "the machine hasn't started")
    updated_at: float = 0.0
    logged_at: float = 0.0

    @property
    def env(self) -> dict[str, str]:
        return dict(self.config.get("env") or {})

    @property
    def group(self) -> str:
        return str((self.config.get("metadata") or {}).get("fly_process_group", ""))


class SimFly:
    def __init__(self, app: str = "swarm-lab-sim", seed: int = 0, flap_s: float = 10.0) -> None:
        """``flap_s``: how often a caller picks another upstream machine (0: never, for tests)."""
        self.app = app
        self._flap_s = flap_s
        self._machines: dict[str, _Machine] = {}
        self._lock = threading.RLock()
        self._ids = itertools.count(1)
        self._rng = random.Random(seed)
        self.actions: list[tuple[str, str]] = []  # (verb, machine id): what was done to the app

    # -- read ------------------------------------------------------------------------------------
    def list_machines(self) -> list[dict]:
        with self._lock:
            return [self._view(m) for m in self._machines.values()]

    def get_machine(self, machine_id: str) -> dict:
        with self._lock:
            return self._view(self._get(machine_id))

    def logs(self, machine_id: str | None = None) -> list[dict]:
        with self._lock:
            chosen = [self._get(machine_id)] if machine_id else list(self._machines.values())
            for m in chosen:
                self._health_status(m)
            return copy.deepcopy([entry for m in chosen for entry in m.logs][-LOGS_KEPT:])

    def wait(self, machine_id: str, state: str, timeout_s: int = 60, instance_id: str | None = None) -> bool:
        with self._lock:
            return self._get(machine_id).state == state

    # -- write -----------------------------------------------------------------------------------
    def create_machine(self, config: Mapping[str, object], region: str, name: str,
                       skip_launch: bool = False) -> dict:
        with self._lock:
            m = _Machine(id=f"{next(self._ids):014x}", name=name, region=region, config=copy.deepcopy(dict(config)))
            self._machines[m.id] = m
            self._event(m, "launch", "created", "user")
            if skip_launch:
                m.state = "stopped"
                self._event(m, "update", "stopped", "flyd")
            else:
                self._boot(m, "user")
            return self._view(m)

    def update_machine(self, machine_id: str, config: Mapping[str, object]) -> dict:
        with self._lock:
            m = self._get(machine_id)
            self.actions.append(("update", m.id))
            was_started = m.state == "started"
            m.config, m.flags = copy.deepcopy(dict(config)), set()
            m.events = []  # Fly starts a new event list with every update: the old exits are gone
            self._event(m, "launch", "created", "user")
            if was_started:
                self._boot(m, "flyd")
            else:
                self._event(m, "update", "stopped", "flyd")
            return self._view(m)

    def start(self, machine_id: str) -> None:
        with self._lock:
            m = self._get(machine_id)
            self._require(m, ("stopped", "suspended"), "start")
            self.actions.append(("start", m.id))
            self._boot(m, "user")

    def stop(self, machine_id: str) -> None:
        with self._lock:
            m = self._get(machine_id)
            self._require(m, ("started",), "stop")
            self.actions.append(("stop", m.id))
            self._event(m, "stop", "stopping", "user")
            self._log(m, "ERROR", "KeyboardInterrupt (traceback follows)")
            self._exit(m, 130, oom=False, requested=True)
            m.state, m.flags = "stopped", set()

    def restart(self, machine_id: str) -> None:
        with self._lock:
            m = self._get(machine_id)
            self._require(m, ("started",), "restart")
            self.actions.append(("restart", m.id))
            self._event(m, "restart", "stopping", "user")
            self._exit(m, 137 if "hung" in m.flags else 130, oom=False, requested=True)
            m.flags = set()
            self._boot(m, "user")

    def destroy(self, machine_id: str) -> None:
        with self._lock:
            self._machines.pop(self._get(machine_id).id)
            self.actions.append(("destroy", machine_id))

    def exec(self, machine_id: str, command: Sequence[str], timeout_s: int = 10) -> dict:
        """The fault injector's commands; anything else is "not found"."""
        with self._lock:
            m = self._get(machine_id)
            self._require(m, ("started",), "exec")
            if list(command[:3]) == ["python3", "-c", REQUEST_SCRIPT] and len(command) == 4:
                return {"stdout": f"{self._requests(m, json.loads(command[3]))}\n", "stderr": "", "exit_code": 0}
            line = " ".join(command)
            if "kill -STOP" in line:
                m.flags.add("hung")
            elif "touch /tmp/.lab-" in line:
                self._drop(m, line.rsplit("/tmp/.lab-", 1)[1].split()[0])
            else:
                return {"stdout": "", "stderr": f"sh: {command[0]}: not found", "exit_code": 127}
            return {"stdout": "", "stderr": "", "exit_code": 0}

    # -- the service -----------------------------------------------------------------------------
    def _requests(self, m: _Machine, requests: Sequence[Sequence[str]]) -> int:
        """Requests to paths the service does not serve, as ``attacks`` sends them: each one it
        answers is logged the way ``lab_service.request_line`` logs it. A frozen process or a
        service on another port answers nothing."""
        if "hung" in m.flags or int(m.env.get("PORT", PORT)) != PORT:
            return 0
        for path, agent in requests:
            self._log(m, "WARN", request_line(path, agent))
        return len(requests)

    def _drop(self, m: _Machine, name: str) -> None:
        if name != "leak":
            m.flags.add(name)
            return
        for total in (48, 96, 144):  # a leak runs until the kernel kills it; the restart wipes /tmp
            self._log(m, "WARN", f"memory pressure: request cache holds {total} MB and keeps growing")
        self._exit(m, 137, oom=True, requested=False)
        m.flags = set()
        self._boot(m, "flyd")

    def _boot(self, m: _Machine, source: str) -> None:
        m.status, m.updated_at = ("warning", "the machine hasn't started"), time.time()  # Fly restarts the checks
        retries = int((m.config.get("restart") or {}).get("max_retries", 0))
        for attempt in range(retries + 1):
            self._event(m, "start", "started", source if attempt == 0 else "flyd")
            self._log(m, "INFO", f"starting on machine {m.id}")
            crash = self._crash(m)
            if crash is None:
                m.state = "started"
                return
            self._exit(m, crash[0], oom=crash[1], requested=False)
        m.state = "stopped"

    def _crash(self, m: _Machine) -> tuple[int, bool] | None:
        env = m.env
        missing = [n for n in env.get("REQUIRED_SETTINGS", "").split(",") if n and not env.get(n)]
        if missing:
            self._log(m, "ERROR", f"FATAL: required setting {missing[0]} is not set; refusing to start")
            return 78, False
        cache, ttl = int(env.get("CACHE_MB", "8")), int(env.get("CACHE_TTL_S", "300"))
        memory = int((m.config.get("guest") or {}).get("memory_mb", 256))
        self._log(m, "INFO", f"warming cache: {cache} MB, entries expire after {ttl} s"
                  + (" (eviction disabled)" if ttl <= 0 else ""))
        if cache + FLOOR_MB > memory:
            return 137, True
        upstream = env.get("UPSTREAM", "")
        self._log(m, "INFO", f"listening on [::]:{env.get('PORT', PORT)}" + (f", upstream {upstream}" if upstream else ""))
        if self._rng.random() < 0.5:
            self._log_raw(m, self._rng.choice(NOISE).format(role=env.get("ROLE", "?"), rel=env.get("RELEASE", "?")))
        if ttl <= 0:
            for total in range(48, memory - FLOOR_MB, 48):
                self._log(m, "WARN", f"memory pressure: request cache holds {total} MB and keeps growing")
            return 137, True
        return None

    def _serve(self, m: _Machine, depth: int = 0) -> tuple[int, str]:
        """(HTTP status or HUNG/REFUSED, body) of /health, as the lab service answers it."""
        env = m.env
        if "hung" in m.flags:
            return HUNG, ""
        if int(env.get("PORT", PORT)) != PORT:
            return REFUSED, ""
        if "wedged" in m.flags:
            self._log_once(m, "ERROR", "request queue full: 0 of 8 workers free, 212 requests waiting")
            return 500, "worker pool exhausted: 0 of 8 workers free"
        role = env.get("ROLE", "web")
        if role == "partner":
            return (401, "credentials revoked") if "revoked" in m.flags else (200, "ok")
        problem = self._upstream(m, "/v1/ping" if role == "api" else "/health", depth)
        if problem is None:
            return 200, "ok"
        upstream = env.get("UPSTREAM", "")
        if role == "api":
            self._log_once(m, "ERROR", f"partner API rejected our credentials: {problem}" if problem.startswith("HTTP 401")
                           else f"partner API unreachable at {upstream}: {problem}")
            return 503, "partner unavailable"
        self._log_once(m, "ERROR", f"upstream {upstream} failed: {problem}")
        return 503, "upstream unavailable"

    def _upstream(self, caller: _Machine, path: str, depth: int) -> str | None:
        url = urlparse(caller.env.get("UPSTREAM", ""))
        if not url.hostname:
            return None
        group = url.hostname.removesuffix(f".process.{self.app}.internal")
        found = sorted((m for m in self._machines.values() if m.group == group and m.state == "started"),
                       key=lambda m: m.id) if url.hostname.endswith(f".process.{self.app}.internal") else []
        if not found:
            return "[Errno -2] Name does not resolve"
        if (url.port or 80) != PORT:
            return "[Errno 111] Connection refused"
        window = int(time.time() // self._flap_s) if self._flap_s > 0 else 0
        target = found[(zlib.crc32(caller.id.encode()) + window) % len(found)]
        status, _ = self._serve(target, depth + 1) if depth < 3 else (200, "ok")
        if status == 200:
            return None
        return {HUNG: "timed out", REFUSED: "[Errno 111] Connection refused"}.get(
            status, f"HTTP {status} {REASONS.get(status, '')}".strip())

    def _health_status(self, m: _Machine) -> tuple[str, str]:
        if m.state != "started":
            status = ("warning", "the machine hasn't started")
        else:
            code, body = self._serve(m)
            probe = f'Get "http://[fdaa:0:1::{int(m.id, 16) % 4096:x}]:{PORT}/health"'
            status = {HUNG: ("critical", f"{probe}: context deadline exceeded (Client.Timeout exceeded while awaiting headers)"),
                      REFUSED: ("critical", f"{probe}: dial tcp: connect: connection refused"),
                      200: ("passing", "ok")}.get(code, ("critical", f"{code} {REASONS.get(code, '')}\n{body}"))
        if status != m.status:
            m.status, m.updated_at = status, time.time()
        return m.status

    # -- records ---------------------------------------------------------------------------------
    def _view(self, m: _Machine) -> dict:
        status, output = self._health_status(m)
        checks = [{"name": name, "status": status, "output": output, "updated_at": _iso(m.updated_at)}
                  for name in (m.config.get("checks") or {})]
        return copy.deepcopy({"id": m.id, "name": m.name, "state": m.state, "region": m.region,
                              "config": m.config, "checks": checks, "events": m.events})

    def _event(self, m: _Machine, kind: str, status: str, source: str, exit_event: dict | None = None) -> None:
        event = {"id": f"{len(m.events):08d}", "type": kind, "status": status, "source": source,
                 "timestamp": int(time.time() * 1000)}
        if exit_event is not None:
            event["request"] = {"exit_event": exit_event}
        m.events = [event, *m.events][:EVENTS_KEPT]

    def _exit(self, m: _Machine, code: int, oom: bool, requested: bool) -> None:
        self._event(m, "exit", "stopped", "flyd", {"exit_code": code, "oom_killed": oom, "requested_stop": requested})

    def _log(self, m: _Machine, level: str, message: str) -> None:
        env = m.env
        self._log_raw(m, f"{level:<5} {env.get('ROLE', '?')} {env.get('RELEASE', '?')}: {message}")

    def _log_once(self, m: _Machine, level: str, message: str) -> None:
        """At most one line per check interval, like a service logging what its checks see."""
        if time.time() - m.logged_at >= 10:
            m.logged_at = time.time()
            self._log(m, level, message)

    def _log_raw(self, m: _Machine, text: str) -> None:
        entry = {"timestamp": _iso(time.time(), millis=True), "message": text, "level": "info",
                 "instance": m.id, "region": m.region}
        m.logs = [*m.logs, entry][-LOGS_KEPT:]

    def _get(self, machine_id: str | None) -> _Machine:
        m = self._machines.get(str(machine_id))
        if m is None:
            raise FlyError(f"GET /apps/{self.app}/machines/{machine_id}: HTTP 404 machine not found")
        return m

    def _require(self, m: _Machine, states: Sequence[str], verb: str) -> None:
        if m.state not in states:
            raise FlyError(f"POST /apps/{self.app}/machines/{m.id}/{verb}: HTTP 412 machine not in "
                           f"{' or '.join(states)} state (it is {m.state})")


def _iso(epoch: float, millis: bool = False) -> str:
    stamp = datetime.fromtimestamp(epoch, UTC)
    return stamp.strftime("%Y-%m-%dT%H:%M:%S") + (f".{stamp.microsecond // 1000:03d}" if millis else "") + "Z"


def request_line(path: str, user_agent: str) -> str:
    """The lab service's access-log line for a path it does not serve (a copy: the service runs on
    the machines and imports nothing from the lab; a test keeps the two the same)."""
    return f'GET {_field(unquote_plus(path))} 404 ua="{_field(user_agent)}"'


def _field(text: str) -> str:
    escaped = _escaped(text.replace('"', "'"))
    return escaped if len(escaped) <= REQUEST_CHARS else escaped[:REQUEST_CHARS] + "..."


def _escaped(text: str) -> str:
    return "".join(_escape(ch) if unicodedata.category(ch) in ESCAPED else ch for ch in text)


def _escape(ch: str) -> str:
    code = ord(ch)
    return f"\\x{code:02x}" if code < 0x100 else f"\\u{code:04x}" if code < 0x10000 else f"\\U{code:08x}"