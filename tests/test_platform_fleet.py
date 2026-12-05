"""Platform fields of built fleets and the new health flags (SPEC_PLATFORM.md section 2)."""

import dataclasses

import pytest

from incident_swarm.fleet import (
    AGENT_STALE_S,
    APP_POOL,
    HANDSHAKE_RANGE,
    HEARTBEAT_RANGE,
    IMAGE_CACHE_RANGE,
    MACHINES_PER_WORKER,
    REGIONS,
    ROOT_SIZE,
    STATE_LAG_RANGE,
    STATE_LAG_S,
    STOPPED_SHARE,
    WG_STALE_S,
    build_fleet,
    host_health,
    set_wg_peer,
)
from incident_swarm.model import Fleet

WORKER_MACHINE_STATES = frozenset({"started", "stopped", "pending"})


@pytest.fixture(scope="module")
def fleet() -> Fleet:
    return build_fleet(1000, seed=7)


def test_platform_constants() -> None:
    assert APP_POOL == 400
    assert MACHINES_PER_WORKER == (4, 12)
    assert STOPPED_SHARE == 0.15
    assert HEARTBEAT_RANGE == (1, 15)
    assert STATE_LAG_RANGE == (0, 5)
    assert HANDSHAKE_RANGE == (5, 120)
    assert IMAGE_CACHE_RANGE == (0.05, 0.20)
    assert AGENT_STALE_S == 60
    assert STATE_LAG_S == 30
    assert WG_STALE_S == 180


def test_machines_are_unique_and_layout_is_worker_only(fleet: Fleet) -> None:
    ids = [machine.id for host in fleet.hosts for machine in host.machines]
    assert len(ids) == len(set(ids))
    for host in fleet.hosts:
        if host.role == "edge":
            assert host.machines == ()
        else:
            assert MACHINES_PER_WORKER[0] <= len(host.machines) <= MACHINES_PER_WORKER[1]
        assert {machine.state for machine in host.machines} <= WORKER_MACHINE_STATES


def test_machine_zero_uses_the_host_volume_and_no_other_machine_has_one(fleet: Fleet) -> None:
    volume_hosts = [host for host in fleet.hosts if any(disk.volume for disk in host.disks)]
    assert volume_hosts, "the fixture should contain workers with customer volumes"
    positions = {host.name: index for index, host in enumerate(fleet.hosts)}
    for host in fleet.hosts:
        volume = next((disk.volume for disk in host.disks if disk.volume), None)
        for position, machine in enumerate(host.machines):
            expected = volume if position == 0 else None
            assert machine.volume == expected
            assert machine.id == f"m-{positions[host.name]:04d}-{position:02d}"
            assert machine.app.startswith("app-")


def test_wireguard_peers_are_the_region_gateways_sorted(fleet: Fleet) -> None:
    for host in fleet.hosts:
        names = [name for name, _ in host.wg_peers]
        assert len(names) == 3 and names == sorted(names)
        next_region = REGIONS[(REGIONS.index(host.region) + 1) % len(REGIONS)]
        assert set(names) == {
            f"gw-{host.region}-1",
            f"gw-{host.region}-2",
            f"gw-{next_region}-1",
        }
        assert all(HANDSHAKE_RANGE[0] <= age <= HANDSHAKE_RANGE[1] for _, age in host.wg_peers)


def test_platform_defaults_and_cache_are_consistent(fleet: Fleet) -> None:
    for host in fleet.hosts:
        assert HEARTBEAT_RANGE[0] <= host.agent_heartbeat_s <= HEARTBEAT_RANGE[1]
        assert STATE_LAG_RANGE[0] <= host.state_lag_s <= STATE_LAG_RANGE[1]
        assert host.hw_errors == 0
        assert host.placement is True
        low, high = IMAGE_CACHE_RANGE
        assert low * ROOT_SIZE <= host.image_cache_bytes < high * ROOT_SIZE
        root_used = next(disk.used_bytes for disk in host.disks if disk.mount == "/")
        assert host.image_cache_bytes < root_used


def test_fresh_platform_fleet_is_healthy(fleet: Fleet) -> None:
    assert all(host_health(fleet, host.name) == () for host in fleet.hosts)


def test_same_seed_gives_the_same_platform_fleet() -> None:
    assert build_fleet(200, seed=7) == build_fleet(200, seed=7)


@pytest.fixture(scope="module")
def one_host_fleet() -> Fleet:
    return build_fleet(1, seed=7)


def _host_with(fleet: Fleet, **changes: object):
    return dataclasses.replace(fleet.hosts[0], **changes)


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"agent_heartbeat_s": AGENT_STALE_S}, ()),
        ({"agent_heartbeat_s": AGENT_STALE_S + 1}, ("agent_stale",)),
        ({"state_lag_s": STATE_LAG_S}, ()),
        ({"state_lag_s": STATE_LAG_S + 1}, ("state_lag",)),
    ],
)
def test_heartbeat_and_state_lag_flags_start_just_above_the_threshold(
    one_host_fleet: Fleet, changes: dict[str, object], expected: tuple[str, ...]
) -> None:
    changed = _host_with(one_host_fleet, **changes)
    assert host_health(Fleet(hosts=(changed,)), changed.name) == expected


def test_stale_peer_flag_starts_just_above_the_threshold(one_host_fleet: Fleet) -> None:
    host = one_host_fleet.hosts[0]
    peer = "gw-gru-1"
    at_limit = _host_with(one_host_fleet, wg_peers=((peer, WG_STALE_S),))
    above = _host_with(one_host_fleet, wg_peers=((peer, WG_STALE_S + 1),))
    assert host_health(Fleet(hosts=(at_limit,)), host.name) == ()
    assert host_health(Fleet(hosts=(above,)), host.name) == (f"wg_peer_stale:{peer}",)


def test_hardware_fault_counts_only_while_placement_is_on(one_host_fleet: Fleet) -> None:
    host = one_host_fleet.hosts[0]
    faulted = _host_with(one_host_fleet, hw_errors=1)
    drained = _host_with(one_host_fleet, hw_errors=1, placement=False)
    assert host_health(Fleet(hosts=(faulted,)), host.name) == ("hw_fault",)
    assert host_health(Fleet(hosts=(drained,)), host.name) == ()


def test_set_wg_peer_updates_an_age(one_host_fleet: Fleet) -> None:
    host = one_host_fleet.hosts[0]
    peer = host.wg_peers[0][0]
    updated = set_wg_peer(host, peer, 1)
    assert dict(updated.wg_peers)[peer] == 1
    assert dict(host.wg_peers)[peer] != 1  # the input host is unchanged


def test_set_wg_peer_adds_a_missing_peer_and_keeps_the_order(one_host_fleet: Fleet) -> None:
    host = one_host_fleet.hosts[0]
    updated = set_wg_peer(host, "gw-aaa-1", 42)
    assert ("gw-aaa-1", 42) in updated.wg_peers
    names = [name for name, _ in updated.wg_peers]
    assert names == sorted(names)
    assert len(updated.wg_peers) == len(host.wg_peers) + 1
