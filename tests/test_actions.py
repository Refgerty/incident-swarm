"""Tests for incident_swarm.actions (SPEC "actions.py")."""

from __future__ import annotations

import dataclasses
import random

import pytest

from incident_swarm.actions import (
    RISK_CUSTOMER_DATA,
    RISK_IRREVERSIBLE,
    RISK_REVERSIBLE,
    action_specs_text,
    execute,
    get_actions,
)
from incident_swarm.faults import FAULT_ACTION, FAULT_KINDS, inject
from incident_swarm.fleet import build_fleet, host_health
from incident_swarm.model import ActionProposal, ActionResult, Fleet
from incident_swarm.policy import APPROVAL, AUTO, DENY

NOW = "2026-12-02T21:14:05Z"
HOST = "host-003"

EXPECTED_FIXES = {
    "grow_volume": "inodes_full",
    "truncate_deleted_file": "disk_full",
    "set_mtu": "mtu_mismatch",
    "restart_service": "service_down",
    "rollback_config": "bad_config",
    "renew_cert": "cert_expired",
    "restore_customer_volume": "fs_errors",
    "reimage_host": "*",
    "reclaim_images": "disk_full",
    "restart_host_agent": "agent_stale",
    "resync_state": "state_lag",
    "reset_wireguard_peer": "wg_peer_stale",
    "drain_host": "hw_fault",
}
EXPECTED_RISK = {
    "grow_volume": RISK_REVERSIBLE,
    "truncate_deleted_file": RISK_REVERSIBLE,
    "set_mtu": RISK_REVERSIBLE,
    "restart_service": RISK_REVERSIBLE,
    "rollback_config": RISK_REVERSIBLE,
    "renew_cert": RISK_REVERSIBLE,
    "restore_customer_volume": RISK_CUSTOMER_DATA,
    "reimage_host": RISK_IRREVERSIBLE,
    "reclaim_images": RISK_REVERSIBLE,
    "restart_host_agent": RISK_REVERSIBLE,
    "resync_state": RISK_REVERSIBLE,
    "reset_wireguard_peer": RISK_REVERSIBLE,
    "drain_host": RISK_REVERSIBLE,
}
EXPECTED_PARAMS = {
    "grow_volume": ("mount",),
    "truncate_deleted_file": ("pid",),
    "set_mtu": ("value",),
    "restart_service": ("service",),
    "rollback_config": (),
    "renew_cert": (),
    "restore_customer_volume": ("volume",),
    "reimage_host": (),
    "reclaim_images": (),
    "restart_host_agent": (),
    "resync_state": (),
    "reset_wireguard_peer": ("peer",),
    "drain_host": (),
}


def _injected(kind: str, host: str = HOST) -> tuple[Fleet, Fleet]:
    base = build_fleet(40, seed=7)
    fleet, _ = inject(base, kind, (host,), random.Random(1), NOW)
    return base, fleet


def _params_for(kind: str, fleet: Fleet, host: str = HOST) -> tuple[tuple[str, str], ...]:
    host_obj = fleet.host(host)
    if kind == "inode_exhaustion":
        return (("mount", "/data"),)
    if kind == "deleted_open_file":
        pid = next(process.pid for process in host_obj.processes if process.name == "logshipper")
        return (("pid", str(pid)),)
    if kind == "mtu_mismatch":
        return (("value", "1400"),)
    if kind == "crashed_service":
        return (("service", "app"),)
    if kind == "customer_volume_errors":
        volume = next(disk.volume for disk in host_obj.disks if disk.volume is not None)
        return (("volume", volume),)
    if kind == "wireguard_peer_stale":
        return (("peer", f"gw-{host_obj.region}-1"),)
    return ()


def _proposal(kind: str, fleet: Fleet, host: str = HOST) -> ActionProposal:
    return ActionProposal(
        action=FAULT_ACTION[kind],
        host=host,
        params=_params_for(kind, fleet, host),
    )


def _run(
    fleet: Fleet,
    proposal: ActionProposal,
    level: str = AUTO,
    approved: bool | None = None,
) -> tuple[Fleet, ActionResult]:
    return execute(fleet, proposal, level, approved)


def test_action_catalog_matches_spec() -> None:
    actions = get_actions()

    assert set(actions) == set(EXPECTED_FIXES)
    for name, spec in actions.items():
        assert spec.name == name
        assert spec.risk == EXPECTED_RISK[name]
        assert spec.params == EXPECTED_PARAMS[name]
        assert spec.fixes == EXPECTED_FIXES[name]
        assert spec.description
        assert callable(spec.precheck)
        assert callable(spec.apply)

    lines = action_specs_text().splitlines()
    assert len(lines) == len(EXPECTED_FIXES)
    for name in EXPECTED_FIXES:
        assert any(line.startswith(f"{name}(") for line in lines)


@pytest.mark.parametrize("kind", FAULT_KINDS)
def test_matching_action_fixes_every_fault(kind: str) -> None:
    _, fleet = _injected(kind)
    proposal = _proposal(kind, fleet)
    snapshot = fleet
    assert host_health(fleet, HOST)

    new_fleet, result = _run(fleet, proposal)

    assert fleet == snapshot
    assert new_fleet is not fleet
    assert result.executed is True
    assert result.verified is True
    assert result.rolled_back is False
    assert result.level == AUTO
    assert result.approved is None
    assert result.proposal is proposal
    assert host_health(new_fleet, HOST) == ()


def test_wrong_action_is_rolled_back_to_the_input_fleet() -> None:
    _, fleet = _injected("inode_exhaustion")
    proposal = ActionProposal(action="restart_service", host=HOST, params=(("service", "app"),))

    new_fleet, result = _run(fleet, proposal)

    assert new_fleet is fleet
    assert result.executed is True
    assert result.verified is False
    assert result.rolled_back is True
    assert "targeted problem was not present" in result.reason
    assert host_health(fleet, HOST) == ("inodes_full:/data",)


def test_valid_value_that_does_not_fix_the_problem_rolls_back() -> None:
    _, fleet = _injected("mtu_mismatch")
    proposal = ActionProposal(action="set_mtu", host=HOST, params=(("value", "9000"),))

    new_fleet, result = _run(fleet, proposal)

    assert new_fleet is fleet
    assert result.executed is True
    assert result.verified is False
    assert result.rolled_back is True
    assert "still present: mtu_mismatch" in result.reason


def test_prechecks_refuse_unsafe_or_impossible_actions() -> None:
    base = build_fleet(40, seed=7)
    app_pid = next(process.pid for process in base.host(HOST).processes if process.name == "app")
    proposals = [
        ActionProposal(action="grow_volume", host=HOST, params=(("mount", "/"),)),
        ActionProposal(action="grow_volume", host=HOST, params=(("mount", "/nope"),)),
        ActionProposal(action="grow_volume", host=HOST),
        ActionProposal(action="set_mtu", host=HOST, params=(("value", "100"),)),
        ActionProposal(action="set_mtu", host=HOST, params=(("value", "9001"),)),
        ActionProposal(action="set_mtu", host=HOST, params=(("value", "abc"),)),
        ActionProposal(
            action="truncate_deleted_file", host=HOST, params=(("pid", str(app_pid)),)
        ),
        ActionProposal(action="truncate_deleted_file", host=HOST, params=(("pid", "999999"),)),
        ActionProposal(action="restart_service", host=HOST, params=(("service", "nope"),)),
        ActionProposal(
            action="restore_customer_volume",
            host=HOST,
            params=(("volume", "vol_zzzzzz"),),
        ),
    ]

    for proposal in proposals:
        new_fleet, result = _run(base, proposal)
        assert new_fleet is base
        assert result.executed is False
        assert result.verified is False
        assert result.rolled_back is False
        assert result.reason.startswith("precheck failed:")

    stripped = dataclasses.replace(base.host(HOST), previous_config_version=None)
    without_history = base.with_host(stripped)
    proposal = ActionProposal(action="rollback_config", host=HOST)
    new_fleet, result = _run(without_history, proposal)
    assert new_fleet is without_history
    assert result.executed is False
    assert result.reason.startswith("precheck failed:")


def test_deny_and_missing_approval_prevent_execution() -> None:
    _, fleet = _injected("cert_expired")
    proposal = ActionProposal(action="renew_cert", host=HOST)

    cases = (
        (DENY, None, "denied"),
        (APPROVAL, None, "approval required"),
        (APPROVAL, False, "approval denied"),
    )
    for level, approved, reason in cases:
        new_fleet, result = _run(fleet, proposal, level, approved)
        assert new_fleet is fleet
        assert result.executed is False
        assert result.rolled_back is False
        assert result.level == level
        assert result.approved is approved
        assert reason in result.reason

    new_fleet, result = _run(fleet, proposal, APPROVAL, True)
    assert new_fleet is not fleet
    assert result.executed is True
    assert result.verified is True
    assert result.approved is True


def test_unknown_action_and_unknown_host_are_not_executed() -> None:
    base = build_fleet(40, seed=7)

    new_fleet, result = _run(base, ActionProposal(action="launch_missiles", host=HOST))
    assert new_fleet is base
    assert result.executed is False
    assert result.rolled_back is False
    assert "unknown action" in result.reason

    new_fleet, result = _run(base, ActionProposal(action="renew_cert", host="host-999"))
    assert new_fleet is base
    assert result.executed is False
    assert "unknown host" in result.reason


def test_reimage_host_fixes_everything_and_removes_customer_volumes() -> None:
    _, fleet = _injected("customer_volume_errors")
    fleet, _ = inject(fleet, "cert_expired", (HOST,), random.Random(2), NOW)
    fleet, _ = inject(fleet, "crashed_service", (HOST,), random.Random(3), NOW)
    assert len(host_health(fleet, HOST)) >= 3

    new_fleet, result = _run(
        fleet, ActionProposal(action="reimage_host", host=HOST)
    )

    assert result.executed is True
    assert result.verified is True
    assert result.rolled_back is False
    assert host_health(new_fleet, HOST) == ()
    host = new_fleet.host(HOST)
    assert all(disk.volume is None for disk in host.disks)
    assert {disk.mount for disk in host.disks} == {"/", "/data"}
    assert dict(host.services) == {name: "running" for name, _ in host.services}
    assert host.cert_days_left == 90
    assert host.mtu == host.path_mtu == 1500


def test_grow_volume_doubles_size_and_inodes() -> None:
    _, fleet = _injected("inode_exhaustion")
    before = next(disk for disk in fleet.host(HOST).disks if disk.mount == "/data")
    proposal = ActionProposal(
        action="grow_volume", host=HOST, params=(("mount", "/data"),)
    )

    new_fleet, result = _run(fleet, proposal)

    assert result.verified is True
    after = next(disk for disk in new_fleet.host(HOST).disks if disk.mount == "/data")
    assert after.size_bytes == before.size_bytes * 2
    assert after.inodes_total == before.inodes_total * 2
    assert after.used_bytes == before.used_bytes


def test_truncate_releases_deleted_bytes_and_clears_process() -> None:
    _, fleet = _injected("deleted_open_file")
    host = fleet.host(HOST)
    shipper = next(process for process in host.processes if process.name == "logshipper")
    root = next(disk for disk in host.disks if disk.mount == "/")
    proposal = ActionProposal(
        action="truncate_deleted_file", host=HOST, params=(("pid", str(shipper.pid)),)
    )

    new_fleet, result = _run(fleet, proposal)

    assert result.verified is True
    new_host = new_fleet.host(HOST)
    new_root = next(disk for disk in new_host.disks if disk.mount == "/")
    assert new_root.used_bytes == root.used_bytes - shipper.deleted_open_bytes
    cleared = next(process for process in new_host.processes if process.pid == shipper.pid)
    assert cleared.deleted_open_bytes == 0
    assert cleared.deleted_path is None


def test_restart_service_marks_it_running_and_appends_a_line() -> None:
    _, fleet = _injected("crashed_service")
    old_count = len(fleet.host(HOST).logs)
    proposal = ActionProposal(
        action="restart_service", host=HOST, params=(("service", "app"),)
    )

    new_fleet, result = _run(fleet, proposal)

    assert result.verified is True
    host = new_fleet.host(HOST)
    assert dict(host.services)["app"] == "running"
    assert len(host.logs) == old_count + 1
    added = host.logs[-1]
    assert added.source == "syslog"
    assert "Started app.service" in added.text


def test_rollback_config_restores_previous_version() -> None:
    _, fleet = _injected("bad_config_deploy")
    proposal = ActionProposal(action="rollback_config", host=HOST)

    new_fleet, result = _run(fleet, proposal)

    assert result.verified is True
    host = new_fleet.host(HOST)
    assert host.config_version == "v41"
    assert host.previous_config_version is None


def test_renew_cert_and_restore_volume_state() -> None:
    _, cert_fleet = _injected("cert_expired")
    new_cert, result = _run(cert_fleet, ActionProposal(action="renew_cert", host=HOST))
    assert result.verified is True
    assert new_cert.host(HOST).cert_days_left == 90

    _, volume_fleet = _injected("customer_volume_errors")
    volume = next(
        disk.volume for disk in volume_fleet.host(HOST).disks if disk.volume is not None
    )
    proposal = ActionProposal(
        action="restore_customer_volume", host=HOST, params=(("volume", volume),)
    )
    new_volume, result = _run(volume_fleet, proposal)
    assert result.verified is True
    disk = next(disk for disk in new_volume.host(HOST).disks if disk.volume == volume)
    assert disk.errors == 0


def test_execute_never_mutates_its_input() -> None:
    _, fleet = _injected("inode_exhaustion")
    snapshot = fleet
    proposals = [
        ActionProposal(action="grow_volume", host=HOST, params=(("mount", "/data"),)),
        ActionProposal(action="restart_service", host=HOST, params=(("service", "app"),)),
        ActionProposal(action="renew_cert", host=HOST),
        ActionProposal(action="launch_missiles", host=HOST),
    ]

    for proposal in proposals:
        execute(fleet, proposal, AUTO, None)
        assert fleet == snapshot
        assert fleet.host(HOST) == snapshot.host(HOST)
