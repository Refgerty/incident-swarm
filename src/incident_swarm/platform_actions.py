"""Platform recovery actions (SPEC_PLATFORM.md section 5)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from .action_spec import RISK_REVERSIBLE, ActionSpec, Verdict, latest_ts, lookup_host
from .fleet import GIB, append_logs, replace_disk, set_wg_peer
from .model import Disk, Fleet, Host

IMAGE_CACHE_KEEP_RATIO = 0.04
FRESH_HEARTBEAT_S = 1
FRESH_HANDSHAKE_S = 1


def _root_disk(host: Host) -> Disk | None:
    return next((disk for disk in host.disks if disk.mount == "/"), None)


def _check_reclaim_images(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Verdict:
    host = lookup_host(fleet, host_name)
    if host is None:
        return False, f"unknown host: {host_name}"
    root = _root_disk(host)
    if root is None:
        return False, f"host {host_name} has no / filesystem"
    keep = int(root.size_bytes * IMAGE_CACHE_KEEP_RATIO)
    if host.image_cache_bytes <= keep:
        return False, "image cache is already small"
    return True, "ok"


def _do_reclaim_images(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Fleet:
    host = fleet.host(host_name)
    root = _root_disk(host)
    if root is None:
        raise KeyError(f"host {host_name} has no / filesystem")
    keep = int(root.size_bytes * IMAGE_CACHE_KEEP_RATIO)
    freed = host.image_cache_bytes - keep
    host = replace_disk(host, "/", used_bytes=max(0, root.used_bytes - freed))
    host = replace(
        host,
        image_cache_bytes=keep,
        machines=tuple(
            replace(machine, state="started") if machine.state == "pending" else machine
            for machine in host.machines
        ),
    )
    line = ("agent", latest_ts(host), f"images reclaimed: {freed // GIB} GiB freed")
    return fleet.with_host(append_logs(host, (line,)))


def _check_restart_host_agent(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Verdict:
    if lookup_host(fleet, host_name) is None:
        return False, f"unknown host: {host_name}"
    return True, "ok"


def _do_restart_host_agent(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Fleet:
    host = replace(fleet.host(host_name), agent_heartbeat_s=FRESH_HEARTBEAT_S)
    line = ("agent", latest_ts(host), "agent restarted; heartbeat resumed")
    return fleet.with_host(append_logs(host, (line,)))


def _check_resync_state(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Verdict:
    if lookup_host(fleet, host_name) is None:
        return False, f"unknown host: {host_name}"
    return True, "ok"


def _do_resync_state(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Fleet:
    host = replace(fleet.host(host_name), state_lag_s=0)
    line = ("state", latest_ts(host), "state replica resynced from a cluster snapshot")
    return fleet.with_host(append_logs(host, (line,)))


def _check_reset_wireguard_peer(
    fleet: Fleet, host_name: str, params: Mapping[str, str]
) -> Verdict:
    host = lookup_host(fleet, host_name)
    if host is None:
        return False, f"unknown host: {host_name}"
    peer = params.get("peer")
    if not peer or not any(name == peer for name, _age in host.wg_peers):
        return False, f"host {host_name} has no WireGuard peer {peer!r}"
    return True, "ok"


def _do_reset_wireguard_peer(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Fleet:
    peer = params["peer"]
    host = set_wg_peer(fleet.host(host_name), peer, FRESH_HANDSHAKE_S)
    line = ("wireguard", latest_ts(host), f"peer {peer}: handshake complete")
    return fleet.with_host(append_logs(host, (line,)))


def _check_drain_host(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Verdict:
    host = lookup_host(fleet, host_name)
    if host is None:
        return False, f"unknown host: {host_name}"
    if not host.placement:
        return False, f"host {host_name} is already drained"
    return True, "ok"


def _do_drain_host(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> Fleet:
    host = fleet.host(host_name)
    kept = tuple(machine for machine in host.machines if machine.volume is not None)
    moved = len(host.machines) - len(kept)
    host = replace(host, placement=False, machines=kept)
    line = (
        "agent",
        latest_ts(host),
        f"drain: placement off, {moved} machines moved, {len(kept)} with volumes stay",
    )
    return fleet.with_host(append_logs(host, (line,)))


def _drain_followup(fleet: Fleet, host_name: str, params: Mapping[str, str]) -> str:
    host = fleet.host(host_name)
    note = f"repair {host_name} ({host.hw_errors} hardware errors), then turn placement back on"
    staying = tuple(machine.id for machine in host.machines if machine.volume is not None)
    if staying:
        note += (
            f"; {len(staying)} machine(s) with local volumes stay on {host_name}: "
            f"{', '.join(staying)}; move them together with their owners"
        )
    return note


PLATFORM_SPECS: tuple[ActionSpec, ...] = (
    ActionSpec(
        "reclaim_images",
        RISK_REVERSIBLE,
        (),
        "disk_full",
        "Delete cached machine images that no machine on the host uses; frees space on /.",
        _check_reclaim_images,
        _do_reclaim_images,
    ),
    ActionSpec(
        "restart_host_agent",
        RISK_REVERSIBLE,
        (),
        "agent_stale",
        "Restart the host agent that starts and stops machines.",
        _check_restart_host_agent,
        _do_restart_host_agent,
    ),
    ActionSpec(
        "resync_state",
        RISK_REVERSIBLE,
        (),
        "state_lag",
        "Rebuild the host's state replica from a cluster snapshot.",
        _check_resync_state,
        _do_resync_state,
    ),
    ActionSpec(
        "reset_wireguard_peer",
        RISK_REVERSIBLE,
        ("peer",),
        "wg_peer_stale",
        "Reset one WireGuard peer of the host so it handshakes again.",
        _check_reset_wireguard_peer,
        _do_reset_wireguard_peer,
    ),
    ActionSpec(
        "drain_host",
        RISK_REVERSIBLE,
        (),
        "hw_fault",
        "Stop placing machines on the host and move its machines without volumes away; "
        "machines with local volumes stay for a person.",
        _check_drain_host,
        _do_drain_host,
        followup=_drain_followup,
    ),
)
