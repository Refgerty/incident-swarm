"""Platform actions: precheck, apply, verify, log line and followup (SPEC_PLATFORM.md section 5)."""

import dataclasses
import random

import pytest

from incident_swarm.actions import execute
from incident_swarm.faults import inject
from incident_swarm.fleet import build_fleet, host_health
from incident_swarm.model import ActionProposal, Fleet
from incident_swarm.platform_actions import (
    FRESH_HANDSHAKE_S,
    FRESH_HEARTBEAT_S,
    IMAGE_CACHE_KEEP_RATIO,
)
from incident_swarm.policy import AUTO

NOW = "2026-12-02T21:14:05Z"
HOST = "host-003"

PLATFORM_CASES = (
    ("image_cache_full", "reclaim_images", "agent", "images reclaimed: "),
    ("host_agent_wedged", "restart_host_agent", "agent", "agent restarted; heartbeat resumed"),
    ("state_lag", "resync_state", "state", "state replica resynced from a cluster snapshot"),
    ("wireguard_peer_stale", "reset_wireguard_peer", "wireguard", "handshake complete"),
    ("host_hardware_fault", "drain_host", "agent", "drain: placement off,"),
)


def _injected(kind: str) -> tuple[Fleet, Fleet]:
    base = build_fleet(40, seed=7)
    fleet, _ = inject(base, kind, (HOST,), random.Random(1), NOW)
    return base, fleet


def _params(action: str, fleet: Fleet) -> tuple[tuple[str, str], ...]:
    if action == "reset_wireguard_peer":
        return (("peer", f"gw-{fleet.host(HOST).region}-1"),)
    return ()


@pytest.mark.parametrize(("kind", "action", "source", "needle"), PLATFORM_CASES)
def test_platform_action_verifies_heals_immutably_and_logs(
    kind: str, action: str, source: str, needle: str
) -> None:
    _, fleet = _injected(kind)
    snapshot = fleet
    proposal = ActionProposal(action=action, host=HOST, params=_params(action, fleet))

    new_fleet, result = execute(fleet, proposal, AUTO, None)

    assert fleet == snapshot
    assert result.executed is True and result.verified is True
    assert result.rolled_back is False
    assert host_health(new_fleet, HOST) == ()
    added = new_fleet.host(HOST).logs[-1]
    assert added.source == source and needle in added.text
    if action == "drain_host":
        assert result.followup.startswith(f"repair {HOST} (")
    else:
        assert result.followup == ""


def test_reclaim_images_restores_pending_machines_and_the_cache() -> None:
    _, fleet = _injected("image_cache_full")
    before = fleet.host(HOST)
    pending = [machine.id for machine in before.machines if machine.state == "pending"]
    assert pending
    before_root = next(disk for disk in before.disks if disk.mount == "/")

    new_fleet, result = execute(
        fleet, ActionProposal(action="reclaim_images", host=HOST), AUTO, None
    )

    assert result.verified is True
    after = new_fleet.host(HOST)
    assert all(
        machine.state == "started" for machine in after.machines if machine.id in pending
    )
    assert not any(machine.state == "pending" for machine in after.machines)
    root = next(disk for disk in after.disks if disk.mount == "/")
    assert after.image_cache_bytes == int(root.size_bytes * IMAGE_CACHE_KEEP_RATIO)
    assert root.used_bytes < before_root.used_bytes


def test_reclaim_images_on_a_wedged_agent_is_rolled_back() -> None:
    _, fleet = _injected("host_agent_wedged")

    new_fleet, result = execute(
        fleet, ActionProposal(action="reclaim_images", host=HOST), AUTO, None
    )

    assert new_fleet is fleet
    assert result.executed is True and result.rolled_back is True
    assert result.verified is False
    assert "targeted problem was not present" in result.reason
    assert result.followup == ""


def test_reset_of_a_healthy_peer_leaves_the_stale_one() -> None:
    _, fleet = _injected("wireguard_peer_stale")
    region = fleet.host(HOST).region
    healthy_peer = f"gw-{region}-2"
    proposal = ActionProposal(
        action="reset_wireguard_peer", host=HOST, params=(("peer", healthy_peer),)
    )

    new_fleet, result = execute(fleet, proposal, AUTO, None)

    assert new_fleet is fleet
    assert result.rolled_back is True
    assert f"still present: wg_peer_stale:gw-{region}-1" in result.reason
    assert result.followup == ""


def test_platform_prechecks_refuse_impossible_actions() -> None:
    base = build_fleet(40, seed=7)
    small_cache = Fleet(
        hosts=(dataclasses.replace(base.host(HOST), image_cache_bytes=0),)
    )
    drained = Fleet(
        hosts=(dataclasses.replace(base.host(HOST), placement=False),)
    )
    cases = (
        (
            small_cache,
            ActionProposal(action="reclaim_images", host=HOST),
            "image cache is already small",
        ),
        (
            Fleet(hosts=(dataclasses.replace(base.host(HOST), disks=()),)),
            ActionProposal(action="reclaim_images", host=HOST),
            f"host {HOST} has no / filesystem",
        ),
        (
            base,
            ActionProposal(
                action="reset_wireguard_peer",
                host=HOST,
                params=(("peer", "gw-zzz-1"),),
            ),
            "has no WireGuard peer 'gw-zzz-1'",
        ),
        (
            base,
            ActionProposal(action="reset_wireguard_peer", host=HOST),
            "has no WireGuard peer None",
        ),
        (
            drained,
            ActionProposal(action="drain_host", host=HOST),
            "already drained",
        ),
    )

    for fleet, proposal, message in cases:
        new_fleet, result = execute(fleet, proposal, AUTO, None)
        assert new_fleet is fleet
        assert result.executed is False and result.verified is False
        assert result.rolled_back is False
        assert result.reason.startswith("precheck failed:")
        assert message in result.reason
        assert result.followup == ""


def test_drain_followup_names_errors_and_the_volume_machines_that_stay() -> None:
    base = build_fleet(40, seed=7)
    volume_host = next(
        host for host in base.hosts if any(machine.volume for machine in host.machines)
    )
    fleet, _ = inject(
        base, "host_hardware_fault", (volume_host.name,), random.Random(1), NOW
    )
    before = fleet.host(volume_host.name)
    staying = [machine.id for machine in before.machines if machine.volume is not None]
    errors = before.hw_errors
    assert staying and errors > 0

    new_fleet, result = execute(
        fleet, ActionProposal(action="drain_host", host=volume_host.name), AUTO, None
    )

    assert result.verified is True
    after = new_fleet.host(volume_host.name)
    assert after.placement is False
    assert after.hw_errors == errors
    assert [machine.id for machine in after.machines] == staying
    assert result.followup == (
        f"repair {volume_host.name} ({errors} hardware errors), then turn placement back on; "
        f"{len(staying)} machine(s) with local volumes stay on {volume_host.name}: "
        f"{', '.join(staying)}; move them together with their owners"
    )


def test_drain_followup_without_volume_machines_has_no_move_note() -> None:
    base = build_fleet(40, seed=7)
    plain_host = next(
        host for host in base.hosts if not any(machine.volume for machine in host.machines)
    )
    fleet, _ = inject(
        base, "host_hardware_fault", (plain_host.name,), random.Random(1), NOW
    )
    errors = fleet.host(plain_host.name).hw_errors

    new_fleet, result = execute(
        fleet, ActionProposal(action="drain_host", host=plain_host.name), AUTO, None
    )

    assert result.verified is True
    assert new_fleet.host(plain_host.name).machines == ()
    assert result.followup == (
        f"repair {plain_host.name} ({errors} hardware errors), then turn placement back on"
    )


def test_reimage_resets_platform_state() -> None:
    base = build_fleet(40, seed=7)
    host = base.host(HOST)
    modified = dataclasses.replace(
        host,
        agent_heartbeat_s=999,
        state_lag_s=999,
        wg_peers=tuple((name, 999) for name, _ in host.wg_peers),
        image_cache_bytes=123,
    )
    fleet = base.with_host(modified)

    new_fleet, result = execute(
        fleet, ActionProposal(action="reimage_host", host=HOST), AUTO, None
    )

    assert result.verified is True
    after = new_fleet.host(HOST)
    assert after.agent_heartbeat_s == FRESH_HEARTBEAT_S
    assert after.state_lag_s == 0
    assert after.image_cache_bytes == 0
    assert after.machines == ()
    assert all(age == FRESH_HANDSHAKE_S for _, age in after.wg_peers)
    assert after.hw_errors == 0


def test_reimage_on_a_hardware_fault_host_keeps_the_error_count_and_rolls_back() -> None:
    _, fleet = _injected("host_hardware_fault")

    new_fleet, result = execute(
        fleet, ActionProposal(action="reimage_host", host=HOST), AUTO, None
    )

    assert new_fleet is fleet
    assert result.executed is True and result.rolled_back is True
    assert "still present: hw_fault" in result.reason
    assert result.followup == ""
