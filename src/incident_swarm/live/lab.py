"""The live lab: a test app of web, api and partner machines on Fly, its releases and its resets.

``web`` calls ``api`` and ``api`` calls ``partner`` over the private network. Partner machines are
owned by "someone else": the swarm may look at their health but never touch them. Standby machines
are web machines kept stopped on purpose. Every release of a group is recorded, so the swarm can
read the deploy history and roll a machine back to an earlier release, the way CI history works.
"""

from __future__ import annotations

import base64
import hashlib
import json
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from .flyapi import FlyAPI, FlyError

SERVICE_SOURCE = Path(__file__).with_name("lab_service.py")
SERVICE_PATH = "/app/lab_service.py"
IMAGE = "python:3.12-alpine"
TEAM = "team"
PARTNER = "partner"
DEPENDS_ON = {"web": "api", "api": "partner"}
CHECK = {"type": "http", "port": 8080, "path": "/health", "interval": "10s", "timeout": "3s",
         "grace_period": "5s", "method": "GET", "protocol": "http"}
MEMORY_MB = 256
POOL = 8
SETTLE_S = 45
POLL_S = 3.0
STOPPED = ("stopped", "suspended")  # "created" is a passing state on Fly: right after an update
BUSY_CODES = ("HTTP 409", "HTTP 412")
BUSY_RETRIES = 3


def base_env(group: str, app: str) -> dict[str, str]:
    """The known-good settings of a group (release v1)."""
    if group == "web":
        return {"ROLE": "web", "PORT": "8080", "CACHE_MB": "16", "CACHE_TTL_S": "300",
                "UPSTREAM": f"http://api.process.{app}.internal:8080",
                "REQUIRED_SETTINGS": "SESSION_KEY_REF,UPSTREAM", "SESSION_KEY_REF": "vault://web/session-key"}
    if group == "api":
        return {"ROLE": "api", "PORT": "8080", "CACHE_MB": "24", "CACHE_TTL_S": "300",
                "UPSTREAM": f"http://partner.process.{app}.internal:8080",
                "REQUIRED_SETTINGS": "PAYMENTS_DSN,PARTNER_KEY_REF",
                "PAYMENTS_DSN": "postgres://payments.lab.internal:5432/payments",
                "PARTNER_KEY_REF": "vault://partner/api-key"}
    return {"ROLE": "partner", "PORT": "8080", "CACHE_MB": "8"}


@dataclass(frozen=True)
class LabMachine:
    id: str
    name: str
    group: str
    region: str
    owner: str
    standby: bool


@dataclass(frozen=True)
class Release:
    group: str
    name: str
    env: tuple[tuple[str, str], ...]
    at: str
    machines: tuple[str, ...]
    changes: tuple[tuple[str, str, str], ...]  # (setting, old value, new value); "" = not set


@dataclass(frozen=True)
class LabState:
    app: str
    machines: tuple[LabMachine, ...]
    releases: tuple[Release, ...]

    def machine(self, machine_id: str) -> LabMachine | None:
        return next((m for m in self.machines if m.id == machine_id), None)

    def release(self, group: str, name: str) -> Release | None:
        return next((r for r in self.releases if r.group == group and r.name == name), None)

    def history(self, group: str) -> tuple[Release, ...]:
        return tuple(r for r in self.releases if r.group == group)

    def latest(self, group: str) -> Release:
        return self.history(group)[-1]

    def next_name(self, group: str) -> str:
        return f"v{len(self.history(group)) + 1}"

    def to_json(self) -> str:
        return json.dumps({"app": self.app, "machines": [m.__dict__ for m in self.machines],
                           "releases": [_release_dict(r) for r in self.releases]}, indent=1)

    @staticmethod
    def from_json(text: str) -> LabState:
        data = json.loads(text)
        machines = tuple(LabMachine(**m) for m in data["machines"])
        releases = tuple(_release_from(r) for r in data["releases"])
        return LabState(app=data["app"], machines=machines, releases=releases)


def _release_dict(release: Release) -> dict[str, object]:
    return {**release.__dict__, "env": dict(release.env), "machines": list(release.machines),
            "changes": [list(c) for c in release.changes]}


def _release_from(data: Mapping[str, object]) -> Release:
    return Release(group=str(data["group"]), name=str(data["name"]),
                   env=tuple(sorted(dict(data["env"]).items())), at=str(data["at"]),  # type: ignore[arg-type]
                   machines=tuple(data["machines"]),  # type: ignore[arg-type]
                   changes=tuple(tuple(c) for c in data["changes"]))  # type: ignore[union-attr]


def machine_config(group: str, env: Mapping[str, str], release: str, owner: str, standby: bool) -> dict:
    return {
        "image": IMAGE,
        "guest": {"cpu_kind": "shared", "cpus": 1, "memory_mb": MEMORY_MB},
        "init": {"cmd": ["python3", "-u", SERVICE_PATH]},
        "files": service_files(),
        "env": {**env, "RELEASE": release},
        "checks": {"http": dict(CHECK)},
        "restart": {"policy": "on-failure", "max_retries": 3},
        "metadata": {"fly_process_group": group, "lab_group": group, "lab_release": release,
                     "lab_owner": owner, "lab_standby": "true" if standby else "false",
                     "lab_service": service_version()},
    }


def with_release(config: Mapping[str, object], release: Release) -> dict:
    """``config`` moved to ``release``: its settings and its name, and the lab service as this
    checkout has it (a release changes settings, never the service); everything else unchanged."""
    updated = json.loads(json.dumps(config))
    updated["env"] = {**dict(release.env), "RELEASE": release.name}
    updated["files"] = service_files()
    updated["metadata"] = {**updated.get("metadata", {}), "lab_release": release.name,
                           "lab_service": service_version()}
    return updated


def service_files() -> list[dict[str, str]]:
    """The lab service as a file of the machine."""
    return [{"guest_path": SERVICE_PATH, "raw_value": base64.b64encode(SERVICE_SOURCE.read_bytes()).decode("ascii")}]


def service_version() -> str:
    """A short hash of the lab service, kept in each machine's metadata: a machine created or
    updated before the service changed carries another one, and the next reset updates it."""
    return hashlib.sha256(SERVICE_SOURCE.read_bytes()).hexdigest()[:12]


def now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def diff(old: Mapping[str, str], new: Mapping[str, str]) -> tuple[tuple[str, str, str], ...]:
    keys = sorted(set(old) | set(new))
    return tuple((k, old.get(k, ""), new.get(k, "")) for k in keys if old.get(k) != new.get(k))


# -- lifecycle (these call the real API) ---------------------------------------------------------
def provision(api: FlyAPI, web: int, api_count: int, partner: int, standby: int,
              regions: Sequence[str]) -> tuple[LabState, tuple[str, ...]]:
    """Create the lab's machines in parallel and record release v1 of every group. Returns the
    lab of the machines that were created (save it even on failures: they cost money) and the
    failures."""
    plan = (_plan("partner", partner, regions[:1], PARTNER) + _plan("api", api_count, regions, TEAM)
            + _plan("web", web, regions, TEAM) + _plan("web", standby, regions, TEAM, standby=True))
    outcomes = _parallel(lambda spec: _try_create(api, spec), plan)  # type: ignore[arg-type]
    machines = tuple(o for o in outcomes if isinstance(o, LabMachine))
    releases = tuple(
        Release(group=g, name="v1", env=tuple(sorted(base_env(g, api.app).items())), at=now_iso(),
                machines=tuple(m.id for m in machines if m.group == g), changes=())
        for g in ("partner", "api", "web"))
    return LabState(app=api.app, machines=machines, releases=releases), tuple(str(o) for o in outcomes
                                                                              if isinstance(o, str))


def _try_create(api: FlyAPI, spec: tuple[str, str, str, str, bool]) -> LabMachine | str:
    try:
        return _create(api, *spec)
    except FlyError as exc:
        return f"{spec[2]}: {exc}"


def _plan(group: str, count: int, regions: Sequence[str], owner: str,
          standby: bool = False) -> list[tuple[str, str, str, str, bool]]:
    prefix = "standby" if standby else group
    return [(group, regions[i % len(regions)], f"{prefix}-{regions[i % len(regions)]}-{i + 1:02d}", owner, standby)
            for i in range(count)]


def _create(api: FlyAPI, group: str, region: str, name: str, owner: str, standby: bool) -> LabMachine:
    config = machine_config(group, base_env(group, api.app), "v1", owner, standby)
    created = api.create_machine(config, region, name, skip_launch=standby)
    return LabMachine(id=str(created["id"]), name=name, group=group, region=region, owner=owner,
                      standby=standby)


def deploy(api: FlyAPI, lab: LabState, group: str, changes: Mapping[str, str | None],
           targets: Sequence[str] | None = None) -> LabState:
    """Roll a new release of ``group`` out to ``targets`` (default: every machine of the group)."""
    previous = dict(lab.latest(group).env)
    env = {k: v for k, v in {**previous, **changes}.items() if v is not None}
    name = lab.next_name(group)
    machines = tuple(targets) if targets is not None else tuple(m.id for m in lab.machines if m.group == group)
    release = Release(group=group, name=name, env=tuple(sorted(env.items())), at=now_iso(),
                      machines=machines, changes=diff(previous, env))
    _parallel(lambda mid: update_and_settle(api, mid, with_release(api.get_machine(mid)["config"], release)), machines)
    return replace(lab, releases=lab.releases + (release,))


def update_and_settle(api: FlyAPI, machine_id: str, config: Mapping[str, object], start: bool = False) -> str:
    """Apply ``config``; a machine Fly left stopped is started when ``start`` is set. Final state.
    A machine in the middle of a transition (a crash loop restarting it) is waited out first. Only
    the update itself can fail this call: once it is applied, the caller verifies the machine and
    undoes the change if it is not running as it should."""
    for attempt in range(BUSY_RETRIES + 1):
        settle(api, machine_id)
        try:
            api.update_machine(machine_id, config)
            break
        except FlyError as exc:
            if attempt == BUSY_RETRIES or not any(code in str(exc) for code in BUSY_CODES):
                raise
    state = settle(api, machine_id)
    return start_settled(api, machine_id) if start and state in STOPPED else state


def start_settled(api: FlyAPI, machine_id: str) -> str:
    """Start a machine that reads stopped; final state. Right after an update a running machine
    reads "stopped" for a moment, then "created" while Fly brings the new version up itself, and a
    start in between is refused (409, 412): wait, look again, and start only what stays stopped."""
    state = "stopped"
    for _ in range(BUSY_RETRIES + 1):
        try:
            api.start(machine_id)
            return settle(api, machine_id)
        except FlyError as exc:
            if not any(code in str(exc) for code in BUSY_CODES):
                return settle(api, machine_id)
        state = settle(api, machine_id)
        if state not in STOPPED:
            return state
    return state


def settle(api: FlyAPI, machine_id: str, timeout_s: float = SETTLE_S) -> str:
    """Wait until the machine is out of a transition (replacing, starting, stopping...)."""
    deadline = time.monotonic() + timeout_s
    state = ""
    while time.monotonic() < deadline:
        state = str(api.get_machine(machine_id).get("state", ""))
        if state in ("started", "failed", "destroyed", *STOPPED):
            return state
        time.sleep(1.0)
    return state


def reset(api: FlyAPI, lab: LabState, record: Callable[[LabState], None] = lambda lab: None) -> LabState:
    """Back to a healthy lab: good settings first (see ``reset_settings``), then every machine
    started or stopped as its role wants (see ``restore_roles``)."""
    lab = reset_settings(api, lab, record)
    restore_roles(api, lab)
    return lab


def reset_settings(api: FlyAPI, lab: LabState, record: Callable[[LabState], None] = lambda lab: None) -> LabState:
    """The known-good settings for every web or api machine that is not on them or not healthy: a
    new release of that group, recorded like any deploy and handed to ``record`` at once, so a
    failure later in the reset cannot lose it. Healthy machines on good settings are left alone."""
    raw = {str(m.get("id")): m for m in api.list_machines()}
    for group in ("api", "web"):
        good = base_env(group, lab.app)
        stale = [m.id for m in lab.machines if m.group == group and _needs_reset(raw.get(m.id), good, m.standby)]
        if stale or dict(lab.latest(group).env) != good:  # the next release builds on good settings
            lab = deploy(api, lab, group, {**{k: None for k in dict(lab.latest(group).env)}, **good}, stale)
            record(lab)
    return lab


def restore_roles(api: FlyAPI, lab: LabState) -> None:
    """Stopped team machines started, standby machines stopped, sick partner machines restarted
    (that wipes a runtime fault in /tmp)."""
    _parallel(lambda mid: _restore(api, lab.machine(mid)), [m.id for m in lab.machines])  # type: ignore[arg-type]


def _needs_reset(raw: Mapping[str, object] | None, good: Mapping[str, str], standby: bool) -> bool:
    if raw is None:
        return False
    config = dict(raw.get("config") or {})  # type: ignore[call-overload]
    env = {k: v for k, v in dict(config.get("env") or {}).items() if k != "RELEASE"}
    old_service = dict(config.get("metadata") or {}).get("lab_service") != service_version()
    return env != dict(good) or old_service or (not standby and not is_healthy(raw))


def _restore(api: FlyAPI, machine: LabMachine) -> None:
    """Start or stop it as its role wants; a machine still in a transition is waited out."""
    for attempt in range(BUSY_RETRIES + 1):
        try:
            _restore_once(api, machine)
            return
        except FlyError as exc:
            if attempt == BUSY_RETRIES or not any(code in str(exc) for code in BUSY_CODES):
                raise


def _restore_once(api: FlyAPI, machine: LabMachine) -> None:
    state = settle(api, machine.id)
    if machine.standby:
        if state == "started":
            api.stop(machine.id)
        return
    if state in STOPPED:
        api.start(machine.id)
    elif machine.owner == PARTNER and not is_healthy(api.get_machine(machine.id)):
        api.restart(machine.id)


def wait_healthy(api: FlyAPI, lab: LabState, timeout_s: float = 180.0) -> tuple[str, ...]:
    """Poll until every non-standby machine passes its checks; returns the ones that never did."""
    deadline = time.monotonic() + timeout_s
    sick: tuple[str, ...] = ()
    while time.monotonic() < deadline:
        sick = unhealthy(api.list_machines(), lab)
        if not sick:
            return ()
        time.sleep(POLL_S)
    return sick


def unhealthy(machines: Sequence[Mapping[str, object]], lab: LabState) -> tuple[str, ...]:
    standby = {m.id for m in lab.machines if m.standby}
    known = {m.id for m in lab.machines}
    return tuple(str(m["id"]) for m in machines
                 if m["id"] in known and m["id"] not in standby and not is_healthy(m))


def is_healthy(machine: Mapping[str, object]) -> bool:
    checks = machine.get("checks") or []
    return machine.get("state") == "started" and bool(checks) and all(
        c.get("status") == "passing" for c in checks)  # type: ignore[union-attr]


def passing_now(api: FlyAPI, machines: Iterable[str]) -> frozenset[str]:
    """Which of ``machines`` pass every check by now: a failing check can outlive its cause. None of
    them when the app cannot be read, so that what was seen last stands."""
    wanted = frozenset(machines)
    if not wanted:
        return wanted
    try:
        return wanted & {str(m.get("id")) for m in api.list_machines() if is_healthy(m)}
    except FlyError:
        return frozenset()


def teardown(api: FlyAPI, lab: LabState, destroy: bool = False) -> tuple[str, ...]:
    """Stop (or destroy) every lab machine; returns the failures. The app is left to its owner."""
    action: Callable[[str], None] = api.destroy if destroy else api.stop
    outcomes = _parallel(lambda mid: _attempt(api, action, mid), [m.id for m in lab.machines])
    return tuple(str(outcome) for outcome in outcomes if outcome)


def _attempt(api: FlyAPI, action: Callable[[str], None], machine_id: str) -> str:
    """'' on success; a stop of an already stopped machine is a success too."""
    try:
        action(machine_id)
    except FlyError as exc:
        done = ("not in started state", "already", "HTTP 412")  # stopping a machine that is not running
        return "" if action == api.stop and any(text in str(exc) for text in done) else f"{machine_id}: {exc}"
    return ""


def _parallel(work: Callable[[str], object], items: Sequence[str]) -> list[object]:
    with ThreadPoolExecutor(max_workers=POOL) as pool:
        return list(pool.map(work, items))


def save(lab: LabState, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(lab.to_json(), encoding="utf-8")


def load(path: Path) -> LabState:
    return LabState.from_json(path.read_text(encoding="utf-8"))
