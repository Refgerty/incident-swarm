"""What the live swarm may change on Fly, and how every change is checked and undone.

Each action has a precheck (may it run on this machine at all?), an execution through the Machines
API, a verification that waits for fresh, stable passing health checks, and an undo that puts the
machine back the way it was. Partner-owned machines are never touched; standby machines are only
moved to the rolled-back release, and stay stopped.
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from ..policy import APPROVAL, AUTO
from .flyapi import FlyAPI, FlyError
from .lab import STOPPED, update_and_settle, with_release
from .observe import Snapshot, epoch

RESTART = "restart_machine"
START = "start_machine"
ROLLBACK = "rollback_release"
MEMORY = "raise_memory"
ACTIONS = (ROLLBACK, RESTART, START, MEMORY)
COSTS_MONEY = frozenset({MEMORY})
MEMORY_STEPS = (512, 1024)
VERIFY_TIMEOUT_S = 120.0
STABLE_POLLS = 4  # with POLL_S: passing for 15-20 s in a row, longer than a health-check interval
POLL_S = 5.0
CLOCK_SLACK_S = 2.0


@dataclass(frozen=True)
class LiveAction:
    action: str
    machine: str
    signature: str
    to_release: str = ""
    memory_mb: int = 0

    def describe(self) -> str:
        extra = f" to {self.to_release}" if self.to_release else (f" to {self.memory_mb} MB" if self.memory_mb else "")
        return f"{self.action}{extra} on {self.machine}"


@dataclass(frozen=True)
class LiveResult:
    action: LiveAction
    level: str
    executed: bool
    verified: bool
    undone: bool
    reason: str
    seconds: float


def level_for(action: str, autonomy: str) -> str:
    """Reversible actions run at once under ``first``; anything that costs money asks a person."""
    if action in COSTS_MONEY:
        return APPROVAL
    return AUTO if autonomy == "first" else APPROVAL


def precheck(action: LiveAction, snapshot: Snapshot) -> str | None:
    """None when the action may run on its machine; else why not."""
    view = snapshot.view(action.machine)
    if view is None:
        return "no such machine in this app"
    if view.external:
        return "owned by the partner, not by us"
    if view.standby and action.action != ROLLBACK:
        return "standby machine, kept stopped on purpose"
    if action.action == RESTART:
        return None if view.state == "started" else f"cannot restart a {view.state} machine"
    if action.action == START:
        return None if view.state in STOPPED else f"machine is {view.state}, not stopped"
    if action.action == ROLLBACK:
        return _rollback_problem(action, snapshot, view.group, view.release)
    if action.action == MEMORY:
        current = int((view.config.get("guest") or {}).get("memory_mb", 0))  # type: ignore[union-attr]
        ok = action.memory_mb in MEMORY_STEPS and action.memory_mb > current
        return None if ok else f"memory_mb must be one of {MEMORY_STEPS} and above {current}"
    return f"unknown action {action.action!r}"


def _rollback_problem(action: LiveAction, snapshot: Snapshot, group: str, current: str) -> str | None:
    history = [r.name for r in snapshot.lab.history(group)]
    if action.to_release not in history:
        return f"no release {action.to_release!r} of {group}"
    if action.to_release == current:
        return f"already on {current}"
    if current in history and history.index(action.to_release) > history.index(current):
        return f"{action.to_release} is newer than {current}; only roll back to an earlier release"
    return None


def execute(api: FlyAPI, action: LiveAction, snapshot: Snapshot) -> Mapping[str, object]:
    """Run the action; returns what undo needs (the config and state before)."""
    view = snapshot.view(action.machine)
    assert view is not None  # precheck ran first
    before = {"config": view.config, "state": view.state}
    if action.action == RESTART:
        api.restart(view.id)
    elif action.action == START:
        api.start(view.id)
    elif action.action == ROLLBACK:
        release = snapshot.lab.release(view.group, action.to_release)
        assert release is not None
        update_and_settle(api, view.id, with_release(view.config, release), start=not view.standby)
    elif action.action == MEMORY:
        config = {**view.config, "guest": {**dict(view.config.get("guest") or {}), "memory_mb": action.memory_mb}}  # type: ignore[arg-type]
        update_and_settle(api, view.id, config, start=True)
    return before


@dataclass(frozen=True)
class Expectation:
    """What a machine must look like once its action worked."""

    machine: str
    started: bool = True  # False: a standby machine that must stay stopped on its new release
    release: str = ""  # the release its config must carry ("" = any)
    memory_mb: int = 0  # the memory its config must carry (0 = any)
    restarted: bool = False  # a start event at or after the action is required


def expectation(action: LiveAction, standby: bool = False) -> Expectation:
    if action.action == ROLLBACK:
        return Expectation(action.machine, started=not standby, release=action.to_release)
    if action.action == MEMORY:
        return Expectation(action.machine, memory_mb=action.memory_mb)
    return Expectation(action.machine, restarted=True)


def verify_many(api: FlyAPI, expected: Sequence[Expectation], since: float, timeout_s: float = VERIFY_TIMEOUT_S,
                poll_s: float = POLL_S, stable_polls: int = STABLE_POLLS) -> dict[str, tuple[bool, str]]:
    """Poll the app until every machine meets its expectation on STABLE_POLLS polls in a row.

    Passing checks must be fresh (updated after the action) and stay passing for the whole run of
    polls, so a fix that only holds for a few seconds (a leak that comes back) is not verified.
    """
    deadline = time.monotonic() + timeout_s
    stable = {e.machine: 0 for e in expected}
    last = {e.machine: "no answer" for e in expected}
    while time.monotonic() < deadline and any(count < stable_polls for count in stable.values()):
        time.sleep(poll_s)
        try:
            machines = {str(m.get("id")): m for m in api.list_machines()}
        except FlyError as exc:
            last = {m: f"could not list machines: {exc}" for m in last}
            continue
        for e in expected:
            if stable[e.machine] < stable_polls:
                ok, last[e.machine] = meets(machines.get(e.machine), e, since)
                stable[e.machine] = stable[e.machine] + 1 if ok else 0
    return {m: (True, f"verified: {last[m]}") if count >= stable_polls
            else (False, f"not verified after {timeout_s:.0f} s: {last[m]}") for m, count in stable.items()}


def meets(raw: Mapping[str, object] | None, e: Expectation, since: float) -> tuple[bool, str]:
    if raw is None:
        return False, "machine not found"
    config = raw.get("config") or {}
    state = str(raw.get("state"))
    release = (config.get("metadata") or {}).get("lab_release", "?")  # type: ignore[union-attr]
    memory = int((config.get("guest") or {}).get("memory_mb", 0))  # type: ignore[union-attr]
    if e.release and release != e.release:
        return False, f"{state}, still on release {release}"
    if e.memory_mb and memory != e.memory_mb:
        return False, f"{state}, memory {memory} MB"
    if not e.started:
        return state in STOPPED, f"{state} on release {release} (standby)"
    if e.restarted and not started_since(raw, since):
        return False, f"{state}, not started since the action"
    return _fresh_health(raw, since)


def started_since(raw: Mapping[str, object], since: float) -> bool:
    return any(ev.get("type") == "start" and ev.get("status") == "started"
               and float(ev.get("timestamp", 0)) / 1000 >= since - CLOCK_SLACK_S
               for ev in raw.get("events") or [])  # type: ignore[union-attr]


def _fresh_health(machine: Mapping[str, object], since: float) -> tuple[bool, str]:
    state = machine.get("state")
    checks = list(machine.get("checks") or [])  # type: ignore[call-overload]
    described = ", ".join(f"{c.get('name')} {c.get('status')} ({str(c.get('output', ''))[:60]})" for c in checks)
    fresh = all(epoch(c.get("updated_at")) >= since - CLOCK_SLACK_S for c in checks)
    passing = bool(checks) and all(c.get("status") == "passing" for c in checks)
    return state == "started" and passing and fresh, f"{state}; {described or 'no checks'}"


def undo(api: FlyAPI, action: LiveAction, before: Mapping[str, object]) -> bool:
    """Put the machine back as it was; False when there is nothing to undo (a restart)."""
    if action.action == RESTART:
        return False
    if action.action == START:
        api.stop(action.machine)
        return True
    update_and_settle(api, action.machine, before["config"], start=before["state"] == "started")  # type: ignore[arg-type]
    return True
