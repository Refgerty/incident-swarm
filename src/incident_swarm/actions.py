"""Write actions with prechecks, verification and automatic rollback (SPEC "actions.py").

An action is a pure ``Fleet -> Fleet`` transform. ``execute`` refuses unknown or
unsafe moves, applies the transform, then verifies that the targeted problem
existed before, disappeared afterwards, and nothing new broke. Any verification
failure returns the original fleet unchanged (rollback).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from types import MappingProxyType

from .action_spec import (
    RISK_CUSTOMER_DATA,
    RISK_IRREVERSIBLE,
    RISK_REVERSIBLE,
    ActionSpec,
    Verdict,
    latest_ts,
    lookup_host,
)
from .fleet import append_logs, host_health, replace_disk, replace_process, set_service
from .model import ActionResult, ActionProposal, Disk, Fleet, Host, Process
from .platform_actions import FRESH_HANDSHAKE_S, FRESH_HEARTBEAT_S, PLATFORM_SPECS

MIN_MTU = 1280
MAX_MTU = 9000
DEFAULT_MTU = 1500
RENEWED_CERT_DAYS = 90
REIMAGE_USED_RATIO = 0.35
REIMAGE_INODE_RATIO = 0.10
HEALTHY_CONFIG_VERSION = "v41"
ANY_PROBLEM = "*"


def _find_disk(host: Host, mount: str) -> Disk | None:
    return next((disk for disk in host.disks if disk.mount == mount), None)


def _find_process(host: Host, pid: int) -> Process | None:
    return next((process for process in host.processes if process.pid == pid), None)


def _parse_pid(params: Mapping[str, str]) -> int | None:
    try:
        return int(params.get("pid", ""))
    except (TypeError, ValueError):
        return None


def _check_grow_volume(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Verdict:
    host = lookup_host(fleet, host_name)
    if host is None:
        return False, f"unknown host: {host_name}"
    mount = params.get("mount")
    if not mount:
        return False, "mount is required"
    if mount == "/":
        return False, "the root filesystem cannot be grown online"
    if _find_disk(host, mount) is None:
        return False, f"host {host_name} has no mount {mount!r}"
    return True, "ok"


def _do_grow_volume(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Fleet:
    host = fleet.host(host_name)
    mount = params["mount"]
    disk = _find_disk(host, mount)
    if disk is None:
        raise KeyError(f"host {host_name} has no mount {mount!r}")
    grown = replace_disk(
        host, mount, size_bytes=disk.size_bytes * 2, inodes_total=disk.inodes_total * 2
    )
    return fleet.with_host(grown)


def _check_truncate_deleted(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Verdict:
    host = lookup_host(fleet, host_name)
    if host is None:
        return False, f"unknown host: {host_name}"
    pid = _parse_pid(params)
    if pid is None:
        return False, "pid must be an integer"
    process = _find_process(host, pid)
    if process is None:
        return False, f"host {host_name} has no process with pid {pid}"
    if process.deleted_open_bytes <= 0:
        return False, f"process {pid} holds no deleted file open"
    if _find_disk(host, "/") is None:
        return False, f"host {host_name} has no / filesystem"
    return True, "ok"


def _do_truncate_deleted(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Fleet:
    host = fleet.host(host_name)
    pid = _parse_pid(params)
    process = _find_process(host, pid) if pid is not None else None
    root = _find_disk(host, "/")
    if pid is None or process is None:
        raise KeyError(f"host {host_name} has no process with pid {params.get('pid')!r}")
    if root is None:
        raise KeyError(f"host {host_name} has no / filesystem")
    released = max(0, root.used_bytes - process.deleted_open_bytes)
    cleared = replace_disk(host, "/", used_bytes=released)
    cleared = replace_process(cleared, pid, deleted_open_bytes=0, deleted_path=None)
    return fleet.with_host(cleared)


def _check_set_mtu(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Verdict:
    if lookup_host(fleet, host_name) is None:
        return False, f"unknown host: {host_name}"
    try:
        value = int(params.get("value", ""))
    except (TypeError, ValueError):
        return False, "value must be an integer"
    if not MIN_MTU <= value <= MAX_MTU:
        return False, f"value must be between {MIN_MTU} and {MAX_MTU}"
    return True, "ok"


def _do_set_mtu(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Fleet:
    return fleet.with_host(replace(fleet.host(host_name), mtu=int(params["value"])))


def _check_restart_service(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Verdict:
    host = lookup_host(fleet, host_name)
    if host is None:
        return False, f"unknown host: {host_name}"
    service = params.get("service")
    if not service:
        return False, "service is required"
    if not any(name == service for name, _status in host.services):
        return False, f"host {host_name} has no service {service!r}"
    return True, "ok"


def _do_restart_service(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Fleet:
    host = fleet.host(host_name)
    service = params["service"]
    restarted = set_service(host, service, "running")
    line = f"systemd[1]: Started {service}.service."
    restarted = append_logs(restarted, (("syslog", latest_ts(restarted), line),))
    return fleet.with_host(restarted)


def _check_rollback_config(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Verdict:
    host = lookup_host(fleet, host_name)
    if host is None:
        return False, f"unknown host: {host_name}"
    if host.previous_config_version is None:
        return False, f"host {host_name} has no previous configuration version"
    return True, "ok"


def _do_rollback_config(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Fleet:
    host = fleet.host(host_name)
    previous = host.previous_config_version
    if previous is None:
        raise ValueError(f"host {host_name} has no previous configuration version")
    return fleet.with_host(replace(host, config_version=previous, previous_config_version=None))


def _check_renew_cert(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Verdict:
    if lookup_host(fleet, host_name) is None:
        return False, f"unknown host: {host_name}"
    return True, "ok"


def _do_renew_cert(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Fleet:
    return fleet.with_host(replace(fleet.host(host_name), cert_days_left=RENEWED_CERT_DAYS))


def _check_restore_volume(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Verdict:
    host = lookup_host(fleet, host_name)
    if host is None:
        return False, f"unknown host: {host_name}"
    volume = params.get("volume")
    if not volume:
        return False, "volume is required"
    if not any(disk.volume == volume for disk in host.disks):
        return False, f"host {host_name} has no customer volume {volume!r}"
    return True, "ok"


def _do_restore_volume(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Fleet:
    host = fleet.host(host_name)
    volume = params["volume"]
    disk = next((item for item in host.disks if item.volume == volume), None)
    if disk is None:
        raise KeyError(f"host {host_name} has no customer volume {volume!r}")
    return fleet.with_host(replace_disk(host, disk.mount, errors=0))


def _check_reimage_host(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Verdict:
    if lookup_host(fleet, host_name) is None:
        return False, f"unknown host: {host_name}"
    return True, "ok"


def _do_reimage_host(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Fleet:
    host = fleet.host(host_name)
    disks = tuple(
        Disk(
            mount=disk.mount,
            size_bytes=disk.size_bytes,
            used_bytes=int(disk.size_bytes * REIMAGE_USED_RATIO),
            inodes_total=disk.inodes_total,
            inodes_used=int(disk.inodes_total * REIMAGE_INODE_RATIO),
        )
        for disk in host.disks
        if disk.volume is None
    )
    processes = tuple(Process(pid=process.pid, name=process.name) for process in host.processes)
    services = tuple((name, "running") for name, _status in host.services)
    reimaged = replace(
        host,
        disks=disks,
        processes=processes,
        services=services,
        mtu=DEFAULT_MTU,
        path_mtu=DEFAULT_MTU,
        config_version=HEALTHY_CONFIG_VERSION,
        previous_config_version=None,
        cert_days_left=RENEWED_CERT_DAYS,
        agent_heartbeat_s=FRESH_HEARTBEAT_S,
        state_lag_s=0,
        wg_peers=tuple((peer, FRESH_HANDSHAKE_S) for peer, _age in host.wg_peers),
        image_cache_bytes=0,
        machines=(),
    )
    return fleet.with_host(reimaged)


_SPECS: tuple[ActionSpec, ...] = (
    ActionSpec("grow_volume", RISK_REVERSIBLE, ("mount",), "inodes_full",
               "Double the size and inode capacity of a non-root filesystem.",
               _check_grow_volume, _do_grow_volume),
    ActionSpec("truncate_deleted_file", RISK_REVERSIBLE, ("pid",), "disk_full",
               "Release the disk space held by a deleted file that a process keeps open.",
               _check_truncate_deleted, _do_truncate_deleted),
    ActionSpec("set_mtu", RISK_REVERSIBLE, ("value",), "mtu_mismatch",
               f"Set the host MTU (allowed range {MIN_MTU}-{MAX_MTU}).",
               _check_set_mtu, _do_set_mtu),
    ActionSpec("restart_service", RISK_REVERSIBLE, ("service",), "service_down",
               "Start a stopped service again.",
               _check_restart_service, _do_restart_service),
    ActionSpec("rollback_config", RISK_REVERSIBLE, (), "bad_config",
               "Roll the host back to its previous configuration version.",
               _check_rollback_config, _do_rollback_config),
    ActionSpec("renew_cert", RISK_REVERSIBLE, (), "cert_expired",
               "Renew the host certificate.",
               _check_renew_cert, _do_renew_cert),
    ActionSpec("restore_customer_volume", RISK_CUSTOMER_DATA, ("volume",), "fs_errors",
               "Clear filesystem errors on a customer volume (touches customer data).",
               _check_restore_volume, _do_restore_volume),
    ActionSpec("reimage_host", RISK_IRREVERSIBLE, (), ANY_PROBLEM,
               "Reinstall the host with healthy defaults; drops its customer volumes and machines.",
               _check_reimage_host, _do_reimage_host),
    *PLATFORM_SPECS,
)

_ACTIONS: Mapping[str, ActionSpec] = MappingProxyType({spec.name: spec for spec in _SPECS})


def get_actions() -> Mapping[str, ActionSpec]:
    """Return the action catalog."""
    return _ACTIONS


def action_specs_text() -> str:
    """Compact ``name(params) [risk, fixes]: description`` list for prompts."""
    return "\n".join(
        f"{spec.name}({', '.join(spec.params)}) [risk={spec.risk}, fixes={spec.fixes}]: "
        f"{spec.description}"
        for spec in sorted(_ACTIONS.values(), key=lambda item: item.name)
    )


def _matches(fixes: str, problem: str) -> bool:
    return fixes == ANY_PROBLEM or problem.startswith(fixes)


def _result(
    proposal: ActionProposal,
    level: str,
    approved: bool | None,
    reason: str,
    *,
    executed: bool = False,
    verified: bool = False,
    rolled_back: bool = False,
    followup: str = "",
) -> ActionResult:
    return ActionResult(
        proposal=proposal,
        level=level,
        approved=approved,
        executed=executed,
        verified=verified,
        rolled_back=rolled_back,
        reason=reason,
        followup=followup,
    )


def _rollback_reason(targeted: set[str], remaining: set[str], new_problems: set[str]) -> str:
    problems: list[str] = []
    if not targeted:
        problems.append("targeted problem was not present")
    if remaining:
        problems.append(f"still present: {', '.join(sorted(remaining))}")
    if new_problems:
        problems.append(f"new problems: {', '.join(sorted(new_problems))}")
    return "; ".join(problems)


def _verify(
    original: Fleet,
    applied: Fleet,
    spec: ActionSpec,
    proposal: ActionProposal,
    level: str,
    approved: bool | None,
) -> tuple[Fleet, ActionResult]:
    before = set(host_health(original, proposal.host))
    after = set(host_health(applied, proposal.host))
    targeted = {problem for problem in before if _matches(spec.fixes, problem)}
    remaining = {problem for problem in after if _matches(spec.fixes, problem)}
    new_problems = after - before
    if targeted and not remaining and not new_problems:
        followup = (
            spec.followup(applied, proposal.host, dict(proposal.params))
            if spec.followup is not None
            else ""
        )
        return applied, _result(
            proposal,
            level,
            approved,
            "verified",
            executed=True,
            verified=True,
            followup=followup,
        )
    reason = _rollback_reason(targeted, remaining, new_problems)
    return original, _result(
        proposal, level, approved, f"rolled back: {reason}", executed=True, rolled_back=True
    )


def execute(
    fleet: Fleet,
    proposal: ActionProposal,
    level: str,
    approved: bool | None,
) -> tuple[Fleet, ActionResult]:
    """Run one proposal under the given policy level; roll back on any failed verification."""
    from .policy import APPROVAL, AUTO, DENY  # imported here to avoid an import cycle

    spec = _ACTIONS.get(proposal.action)
    if spec is None:
        return fleet, _result(proposal, level, approved, f"unknown action: {proposal.action}")
    if level not in (AUTO, APPROVAL, DENY):
        return fleet, _result(proposal, level, approved, f"unknown level: {level}")
    if level == DENY:
        return fleet, _result(proposal, level, approved, "denied by policy")
    if level == APPROVAL and approved is not True:
        reason = "approval denied" if approved is False else "approval required"
        return fleet, _result(proposal, level, approved, reason)
    if lookup_host(fleet, proposal.host) is None:
        return fleet, _result(proposal, level, approved, f"unknown host: {proposal.host}")
    params = dict(proposal.params)
    ok, precheck_reason = spec.precheck(fleet, proposal.host, params)
    if not ok:
        return fleet, _result(proposal, level, approved, f"precheck failed: {precheck_reason}")
    try:
        applied = spec.apply(fleet, proposal.host, params)
    except (KeyError, TypeError, ValueError) as exc:
        return fleet, _result(
            proposal,
            level,
            approved,
            f"rolled back after error: {exc}",
            executed=True,
            rolled_back=True,
        )
    return _verify(fleet, applied, spec, proposal, level, approved)
