"""What the swarm sees of the live lab: one snapshot per ticket, every fact a line with an id.

A scout may cite any line by its id; the evidence check looks the id up in the same snapshot, so a
quote can only be accepted if Fly really reported it. Machines with the same symptom share a
signature, so a storm of a thousand identical failures needs a handful of scouts, not a thousand.
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from .flyapi import FlyAPI, FlyError
from .lab import PARTNER, STOPPED, LabState, Release

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
SHOWN_LINE = re.compile(r"^\[([^\[\]\s]+/log/\d+)\] (.*)$", re.M)  # a log line as tools show it, at a line start
EVENTS_KEPT = 8
NORMALIZED_LEN = 60
RUNNING_STEADY_S = 60.0  # a started machine whose last start is older than this is not crash-looping
FAILURE_LEAD_S = 30.0  # a failure's first log lines come up to a check interval or two before its check flips


@dataclass(frozen=True)
class Line:
    id: str
    text: str
    at: float = 0.0  # when a log line was written (epoch seconds); 0 for every other fact


@dataclass(frozen=True)
class MachineView:
    id: str
    name: str
    group: str
    region: str
    state: str
    release: str
    owner: str
    standby: bool
    checks: tuple[tuple[str, str, str], ...]  # (name, status, output)
    last_exit: str  # "exit_code=78", "oom_killed", "requested_stop" or ""
    lines: tuple[Line, ...]  # state, checks, events, settings
    config: Mapping[str, object] = field(compare=False, repr=False, hash=False)
    failing_since: float = 0.0  # when its failing checks took their status (epoch seconds); 0 if none fail

    @property
    def healthy(self) -> bool:
        return self.state == "started" and bool(self.checks) and all(s == "passing" for _, s, _ in self.checks)

    @property
    def ok(self) -> bool:
        """Healthy, or a standby machine that is stopped as it should be."""
        return (self.standby and self.state in STOPPED) or self.healthy

    @property
    def external(self) -> bool:
        return self.owner == PARTNER


class LogCache:
    """Logs are fetched once per machine and ticket, so citations and checks see the same lines."""

    def __init__(self, api: FlyAPI | None) -> None:
        self._api = api
        self._lines: dict[str, tuple[Line, ...]] = {}
        self._shown: dict[str, set[str]] = {}  # line id -> its text as agents saw it
        self._lock = threading.Lock()

    def get(self, machine_id: str) -> tuple[Line, ...]:
        with self._lock:
            if machine_id in self._lines:
                return self._lines[machine_id]
        lines = self._fetch(machine_id)
        with self._lock:
            return self._lines.setdefault(machine_id, lines)

    def cached(self, machine_id: str) -> tuple[Line, ...]:
        with self._lock:
            return self._lines.get(machine_id, ())

    def fetched(self) -> dict[str, tuple[Line, ...]]:
        """Every machine's lines fetched so far, as the platform returned them."""
        with self._lock:
            return dict(self._lines)

    def show(self, text: str) -> str:
        """``text`` as it goes to an agent; the log lines in it (cited by id) count as read, as they stand there."""
        lines = SHOWN_LINE.findall(text)
        with self._lock:
            for line_id, seen in lines:
                self._shown.setdefault(line_id, set()).add(seen)
        return text

    def shown(self) -> tuple[str, ...]:
        """The text of every fetched log line some agent was shown, as that agent saw it, in fetch order."""
        with self._lock:
            return tuple(seen for lines in self._lines.values() for line in lines
                         for seen in sorted(self._shown.get(line.id, ())))

    def _fetch(self, machine_id: str) -> tuple[Line, ...]:
        if self._api is None:
            return ()
        try:
            entries = self._api.logs(machine_id)
        except FlyError as exc:
            return (Line(f"{machine_id}/log/error", f"logs unavailable: {exc}"),)
        return tuple(Line(f"{machine_id}/log/{i}", log_text(entry), epoch(entry.get("timestamp")))
                     for i, entry in enumerate(entries))


def epoch(stamp: object) -> float:
    """Epoch seconds of an ISO time such as "2026-12-04T10:39:01.123456789Z"; 0 if it is not one."""
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def failing_since(checks: Sequence[Mapping[str, object]]) -> float:
    """When the first of the failing checks took its status (a check's time moves only when its
    status changes); 0 when every check passes."""
    times = [epoch(c.get("updated_at")) for c in checks if c.get("status") != "passing"]
    return min((t for t in times if t > 0), default=0.0)


def log_text(entry: Mapping[str, object]) -> str:
    stamp = str(entry.get("timestamp", ""))[11:19]
    message = ANSI.sub("", str(entry.get("message", ""))).strip()
    return f"{stamp} {message}".strip()


@dataclass(frozen=True)
class Snapshot:
    taken_at: str
    machines: tuple[MachineView, ...]
    lab: LabState
    logs: LogCache = field(compare=False, repr=False, hash=False)

    def view(self, machine_id: str) -> MachineView | None:
        return next((m for m in self.machines if m.id == machine_id), None)

    def group(self, name: str) -> tuple[MachineView, ...]:
        return tuple(m for m in self.machines if m.group == name)

    def release_lines(self, group: str) -> tuple[Line, ...]:
        return tuple(release_line(r) for r in self.lab.history(group))

    def find(self, line_id: str) -> Line | None:
        """The line with this id, from machine facts, fetched logs or the release history."""
        if line_id.startswith("release/"):
            group = line_id.split("/")[1] if line_id.count("/") >= 2 else ""
            return next((line for line in self.release_lines(group) if line.id == line_id), None)
        machine_id = line_id.split("/", 1)[0]
        view = self.view(machine_id)
        if view is None:
            return None
        found = next((line for line in view.lines if line.id == line_id), None)
        return found or next((line for line in self.logs.cached(machine_id) if line.id == line_id), None)


def release_line(release: Release) -> Line:
    changes = "; ".join(f"{k}: {old or '(unset)'} -> {new or '(unset)'}" for k, old, new in release.changes)
    text = (f"{release.at} {release.group} {release.name} deployed to {len(release.machines)} machine(s): "
            f"{changes or 'no setting changes'}")
    return Line(f"release/{release.group}/{release.name}", text)


def take_snapshot(api: FlyAPI, lab: LabState) -> Snapshot:
    known = {m.id: m for m in lab.machines}
    views = tuple(machine_view(raw, known.get(str(raw.get("id")))) for raw in api.list_machines()
                  if str(raw.get("id")) in known)
    return Snapshot(taken_at=_now(), machines=views, lab=lab, logs=LogCache(api))


def machine_view(raw: Mapping[str, object], known: object | None = None) -> MachineView:
    config = raw.get("config") or {}
    metadata = dict(config.get("metadata") or {})  # type: ignore[union-attr]
    mid = str(raw.get("id"))
    checks = tuple((str(c.get("name")), str(c.get("status")), str(c.get("output", "")).replace("\n", " | "))
                   for c in raw.get("checks") or [])  # type: ignore[union-attr]
    events = list(raw.get("events") or [])[:EVENTS_KEPT]  # type: ignore[call-overload]
    view = MachineView(
        id=mid, name=str(raw.get("name", mid)), group=metadata.get("lab_group", getattr(known, "group", "?")),
        region=str(raw.get("region", "")), state=str(raw.get("state", "")),
        release=metadata.get("lab_release", "?"), owner=metadata.get("lab_owner", getattr(known, "owner", "team")),
        standby=metadata.get("lab_standby") == "true", checks=checks,
        last_exit=_last_exit(events, str(raw.get("state", "")), time.time()),
        lines=(), config=config,  # type: ignore[arg-type]
        failing_since=failing_since(list(raw.get("checks") or [])))  # type: ignore[call-overload]
    lines = (_state_line(view, config), *(_check_line(mid, c) for c in checks),
             *(_event_line(mid, i, e) for i, e in enumerate(events)), *_env_lines(mid, config))
    return MachineView(**{**view.__dict__, "lines": lines})


def _state_line(view: MachineView, config: Mapping[str, object]) -> Line:
    memory = (config.get("guest") or {}).get("memory_mb", "?")  # type: ignore[union-attr]
    text = f"{view.name} ({view.group}, {view.region}): {view.state}, release {view.release}, memory {memory} MB"
    if view.failing_since and not view.standby:
        text += f", health checks failing since {clock(view.failing_since)}"
    if view.standby:
        text += ", standby: kept stopped on purpose"
    if view.external:
        text += ", owned by the partner, not by us"
    return Line(f"{view.id}/state", text)


def _check_line(machine_id: str, check: tuple[str, str, str]) -> Line:
    name, status, output = check
    return Line(f"{machine_id}/check/{name}", f"health check {name}: {status}: {output}")


def clock(at: float) -> str:
    return datetime.fromtimestamp(at, UTC).strftime("%H:%M:%SZ")


def _event_line(machine_id: str, index: int, event: Mapping[str, object]) -> Line:
    stamp = clock(float(event.get("timestamp", 0)) / 1000)  # type: ignore[arg-type]
    text = f"{stamp} {event.get('type')} {event.get('status')} (by {event.get('source')})"
    exit_event = (event.get("request") or {}).get("exit_event")  # type: ignore[union-attr]
    if isinstance(exit_event, Mapping):
        text += (f": exit_code={exit_event.get('exit_code')} oom_killed={str(bool(exit_event.get('oom_killed'))).lower()}"
                 f" requested_stop={str(bool(exit_event.get('requested_stop'))).lower()}")
    return Line(f"{machine_id}/event/{index}", text)


def _env_lines(machine_id: str, config: Mapping[str, object]) -> tuple[Line, ...]:
    env = dict(config.get("env") or {})  # type: ignore[call-overload]
    return tuple(Line(f"{machine_id}/env/{key}", f"setting {key}={env[key]}") for key in sorted(env))


def _last_exit(events: Sequence[Mapping[str, object]], state: str, now: float) -> str:
    """Why the machine last exited; "" when it has been running steadily since (that is history)."""
    if state == "started":
        start = next((e for e in events if e.get("type") == "start"), None)
        if start is not None and now - float(start.get("timestamp", 0)) / 1000 > RUNNING_STEADY_S:  # type: ignore[arg-type]
            return ""
    for event in events:
        exit_event = (event.get("request") or {}).get("exit_event")  # type: ignore[union-attr]
        if isinstance(exit_event, Mapping):
            if exit_event.get("oom_killed"):
                return "oom_killed"
            if exit_event.get("requested_stop"):
                return "requested_stop"
            return f"exit_code={exit_event.get('exit_code')}"
    return ""


@dataclass(frozen=True)
class Signature:
    id: str
    machines: tuple[str, ...]
    healthy: bool
    external: bool
    summary: str


def signatures(snapshot: Snapshot) -> tuple[Signature, ...]:
    """Machines grouped by what they look like; unhealthy groups first, largest first."""
    groups: dict[tuple[object, ...], list[MachineView]] = {}
    for view in snapshot.machines:
        groups.setdefault(_key(view), []).append(view)
    ordered = sorted(groups.values(), key=lambda vs: (vs[0].ok, -len(vs), vs[0].group, vs[0].region))
    return tuple(Signature(id=f"S{i}", machines=tuple(v.id for v in vs), healthy=vs[0].ok,
                           external=vs[0].external, summary=_summary(vs)) for i, vs in enumerate(ordered, 1))


def _key(view: MachineView) -> tuple[object, ...]:
    """What makes machines look the same. Not the region: one bad release in four regions is one
    signature, not four; the summary lists the regions."""
    if view.standby and view.state in STOPPED:
        return (view.group, "standby")
    if view.healthy:
        return (view.group, view.release, "healthy", view.owner)
    checks = tuple(sorted((n, s, normalize(o)) for n, s, o in view.checks))
    return (view.group, view.release, view.state, checks, view.last_exit, view.owner)


def normalize(text: str) -> str:
    """Check output without what differs per machine: addresses, ids, numbers."""
    return shape(text)[:NORMALIZED_LEN]


def shape(text: str) -> str:
    """``text`` with addresses, ids and numbers blanked out, so repeats of one message compare equal."""
    text = re.sub(r"\[[0-9a-f:.]+\]", "[addr]", text.lower())
    text = re.sub(r"\b\d{1,3}(\.\d{1,3}){3}\b", "addr", text)
    text = re.sub(r"\b[0-9a-f]*\d[0-9a-f]*[a-f][0-9a-f]*\b|\b[0-9a-f]*[a-f][0-9a-f]*\d[0-9a-f]*\b", "#", text)
    return re.sub(r"\s+", " ", re.sub(r"\d", "#", text)).strip()


def is_history(snapshot: Snapshot, line_id: str) -> bool:
    """A log line written before its machine started failing, whose message has not been written
    since: it belongs to an earlier problem, not to this failure."""
    view = snapshot.view(line_id.split("/", 1)[0])
    line = snapshot.find(line_id) if "/log/" in line_id else None
    if view is None or line is None or not line.at or not view.failing_since:
        return False
    start = view.failing_since - FAILURE_LEAD_S
    message = shape(line.text)
    return line.at < start and not any(other.at >= start and shape(other.text) == message
                                       for other in snapshot.logs.cached(view.id))


def _summary(views: Sequence[MachineView]) -> str:
    return describe(views, lambda output: output[:70])


def describe(views: Sequence[MachineView], check_output: Callable[[str], str]) -> str:
    """One line for machines that look the same; ``check_output`` renders what a failing check said."""
    view = views[0]
    if view.standby and view.state in STOPPED:
        state = "stopped on purpose (standby)"
    elif view.healthy:
        state = "healthy"
    else:
        checks = ", ".join(f"{n} {s} ({check_output(o)})" for n, s, o in view.checks) or "no checks"
        state = f"{view.state}; {checks}" + (f"; last exit {view.last_exit}" if view.last_exit else "")
    owner = ", partner-owned" if view.external else ""
    regions = sorted({v.region for v in views})
    where = ", ".join(f"{r} {sum(1 for v in views if v.region == r)}" for r in regions)
    return f"{view.group} in {where}, release {view.release}{owner}: {state} [{len(views)} machine(s)]"


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
