"""Tests for incident_swarm.faults (SPEC "faults.py")."""

from __future__ import annotations

import dataclasses
import random
import time

import pytest

from incident_swarm.faults import FAULT_ACTION, FAULT_KINDS, inject, make_ticket
from incident_swarm.fleet import build_fleet, host_health
from incident_swarm.model import Fleet, GroundTruth

NOW = "2026-12-02T21:14:05Z"

EXPECTED_HEALTH = {
    "inode_exhaustion": ("inodes_full:/data",),
    "deleted_open_file": ("disk_full:/",),
    "mtu_mismatch": ("mtu_mismatch",),
    "crashed_service": ("service_down:app",),
    "bad_config_deploy": ("bad_config",),
    "cert_expired": ("cert_expired",),
    "image_cache_full": ("disk_full:/",),
    "host_agent_wedged": ("agent_stale",),
    "state_lag": ("state_lag",),
    "host_hardware_fault": ("hw_fault",),
}

BANNED_WORDS = ("inode", "mtu", "deleted", "rollback", "expired", "volume")


def _health_of(fleet: Fleet, name: str, kind: str) -> tuple[str, ...]:
    health = host_health(fleet, name)
    if kind == "customer_volume_errors":
        assert len(health) == 1
        assert health[0].startswith("fs_errors:")
    elif kind == "wireguard_peer_stale":
        assert health == (f"wg_peer_stale:gw-{fleet.host(name).region}-1",)
    else:
        assert health == EXPECTED_HEALTH[kind]
    return health


def _logs_text(fleet: Fleet, name: str) -> str:
    return "\n".join(line.text for line in fleet.host(name).logs)


def _assert_symptom_only(text: str, kind: str) -> None:
    lowered = text.lower()
    assert kind.lower() not in lowered
    assert FAULT_ACTION[kind].lower() not in lowered
    for word in BANNED_WORDS:
        assert word not in lowered


def test_fault_kinds_and_actions_match_spec() -> None:
    assert FAULT_KINDS == (
        "inode_exhaustion",
        "deleted_open_file",
        "mtu_mismatch",
        "crashed_service",
        "bad_config_deploy",
        "cert_expired",
        "customer_volume_errors",
        "image_cache_full",
        "host_agent_wedged",
        "state_lag",
        "wireguard_peer_stale",
        "host_hardware_fault",
    )
    assert FAULT_ACTION == {
        "inode_exhaustion": "grow_volume",
        "deleted_open_file": "truncate_deleted_file",
        "mtu_mismatch": "set_mtu",
        "crashed_service": "restart_service",
        "bad_config_deploy": "rollback_config",
        "cert_expired": "renew_cert",
        "customer_volume_errors": "restore_customer_volume",
        "image_cache_full": "reclaim_images",
        "host_agent_wedged": "restart_host_agent",
        "state_lag": "resync_state",
        "wireguard_peer_stale": "reset_wireguard_peer",
        "host_hardware_fault": "drain_host",
    }


@pytest.mark.parametrize("kind", FAULT_KINDS)
def test_inject_one_host(kind: str) -> None:
    base = build_fleet(60, seed=7)
    target = "host-003"

    new_fleet, truth = inject(base, kind, (target,), random.Random(1), NOW)

    assert new_fleet is not base
    assert truth == GroundTruth(kind=kind, hosts=(target,), action=FAULT_ACTION[kind])
    _health_of(new_fleet, target, kind)
    for name in new_fleet.names():
        if name != target:
            assert host_health(new_fleet, name) == ()
    assert base == build_fleet(60, seed=7)


@pytest.mark.parametrize("kind", FAULT_KINDS)
def test_inject_thirty_hosts_of_one_region(kind: str) -> None:
    base = build_fleet(240, seed=7)
    hosts = tuple(host.name for host in base.hosts if host.region == "fra")
    assert len(hosts) == 30

    new_fleet, truth = inject(base, kind, hosts, random.Random(2), NOW)

    assert truth.hosts == hosts
    assert truth.action == FAULT_ACTION[kind]
    affected = set(hosts)
    for name in hosts:
        _health_of(new_fleet, name, kind)
    for name in new_fleet.names():
        if name not in affected:
            assert host_health(new_fleet, name) == ()
    assert base == build_fleet(240, seed=7)


@pytest.mark.parametrize(
    ("kind", "phrases"),
    [
        ("inode_exhaustion", ("no space left on device", "/data/cache/")),
        ("deleted_open_file", ("no space left on device", "journald: disk usage of / at 9")),
        ("mtu_mismatch", ("upstream timeout", "GET /download/")),
        (
            "crashed_service",
            ("Killed process", "Main process exited, code=killed, status=9/KILL", "502 bad gateway"),
        ),
        ("bad_config_deploy", ("config v42 applied", "unknown upstream pool")),
        ("cert_expired", ("certificate has expired",)),
        ("customer_volume_errors", ("EXT4-fs error", "vdb holds volume")),
        ("image_cache_full", ("image pull failed", "no space left on device")),
        ("host_agent_wedged", ("heartbeat overdue", "control loop blocked")),
        ("state_lag", ("state replica", "routing error")),
        ("wireguard_peer_stale", ("handshake failed", "i/o timeout")),
        ("host_hardware_fault", ("Machine Check", "machine check events logged")),
    ],
)
def test_symptom_lines_exist(kind: str, phrases: tuple[str, ...]) -> None:
    base = build_fleet(10, seed=7)

    new_fleet, _ = inject(base, kind, ("host-003",), random.Random(3), NOW)

    text = _logs_text(new_fleet, "host-003")
    for phrase in phrases:
        assert phrase in text


def test_deleted_open_file_state() -> None:
    base = build_fleet(10, seed=7)

    new_fleet, _ = inject(base, "deleted_open_file", ("host-003",), random.Random(3), NOW)

    host = new_fleet.host("host-003")
    shipper = next(process for process in host.processes if process.name == "logshipper")
    assert shipper.deleted_open_bytes >= 30 * 1024**3
    assert shipper.deleted_path == "/var/log/journal/system@0001.journal (deleted)"
    root = next(disk for disk in host.disks if disk.mount == "/")
    assert 0.98 <= root.used_bytes / root.size_bytes <= 0.99


def test_bad_config_deploy_state() -> None:
    base = build_fleet(10, seed=7)

    new_fleet, _ = inject(base, "bad_config_deploy", ("host-003",), random.Random(3), NOW)

    host = new_fleet.host("host-003")
    assert host.config_version == "v42"
    assert host.previous_config_version == "v41"
    assert "v42" in new_fleet.bad_config_versions
    assert "v42" not in base.bad_config_versions


def test_customer_volume_errors_state() -> None:
    base = build_fleet(40, seed=7)
    with_volume = next(
        host.name for host in base.hosts if any(disk.volume is not None for disk in host.disks)
    )
    without_volume = next(
        host.name for host in base.hosts if not any(disk.volume is not None for disk in host.disks)
    )

    new_fleet, _ = inject(
        base, "customer_volume_errors", (with_volume, without_volume), random.Random(3), NOW
    )

    existing = next(
        disk for disk in new_fleet.host(with_volume).disks if disk.volume is not None
    )
    assert existing.errors == 3
    added = next(
        disk for disk in new_fleet.host(without_volume).disks if disk.volume is not None
    )
    assert added.errors == 3
    assert added.mount == f"/vol/{added.volume}"


@pytest.mark.parametrize("kind", FAULT_KINDS)
@pytest.mark.parametrize("count", [1, 3])
def test_small_ticket_is_symptom_only(kind: str, count: int) -> None:
    base = build_fleet(40, seed=7)
    hosts = tuple(base.names()[:count])
    new_fleet, truth = inject(base, kind, hosts, random.Random(4), NOW)

    ticket = make_ticket("T-1", truth, new_fleet, random.Random(5))

    assert ticket.id == "T-1"
    assert ticket.hint_hosts == hosts
    assert ticket.region is None
    _assert_symptom_only(f"{ticket.title} {ticket.description}", kind)


@pytest.mark.parametrize("kind", FAULT_KINDS)
def test_fleet_wide_ticket(kind: str) -> None:
    base = build_fleet(240, seed=7)
    hosts = tuple(host.name for host in base.hosts if host.region == "ams")
    new_fleet, truth = inject(base, kind, hosts, random.Random(6), NOW)

    ticket = make_ticket("T-2", truth, new_fleet, random.Random(7))

    assert ticket.id == "T-2"
    assert ticket.region == "ams"
    assert ticket.hint_hosts == hosts[:2]
    assert "ams" in ticket.title
    assert "30 hosts" in ticket.title
    _assert_symptom_only(f"{ticket.title} {ticket.description}", kind)


def test_inject_rejects_unknown_kind_and_host() -> None:
    base = build_fleet(10, seed=7)
    with pytest.raises(ValueError):
        inject(base, "meteor_strike", ("host-003",), random.Random(1), NOW)
    with pytest.raises(KeyError):
        inject(base, "inode_exhaustion", ("host-999",), random.Random(1), NOW)


def test_make_ticket_requires_hosts() -> None:
    base = build_fleet(10, seed=7)
    truth = GroundTruth(kind="mtu_mismatch", hosts=(), action="set_mtu")
    with pytest.raises(ValueError):
        make_ticket("T-3", truth, base, random.Random(1))


def test_make_ticket_rejects_unknown_kind() -> None:
    base = build_fleet(10, seed=7)
    truth = GroundTruth(kind="meteor_strike", hosts=("host-003",), action="duck")
    with pytest.raises(ValueError):
        make_ticket("T-4", truth, base, random.Random(1))


def test_inject_requires_expected_disks_and_processes() -> None:
    base = build_fleet(10, seed=7)
    host = base.host("host-003")
    no_disks = Fleet(hosts=(dataclasses.replace(host, disks=()),))
    no_processes = Fleet(hosts=(dataclasses.replace(host, processes=()),))

    with pytest.raises(KeyError):
        inject(no_disks, "inode_exhaustion", ("host-003",), random.Random(1), NOW)
    with pytest.raises(KeyError):
        inject(no_processes, "deleted_open_file", ("host-003",), random.Random(1), NOW)


def test_inject_is_deterministic_for_a_seed() -> None:
    base = build_fleet(20, seed=7)
    first, _ = inject(base, "mtu_mismatch", ("host-001",), random.Random(3), NOW)
    second, _ = inject(base, "mtu_mismatch", ("host-001",), random.Random(3), NOW)
    assert first == second


def test_build_1000_and_fleetwide_inject_under_two_seconds() -> None:
    started = time.perf_counter()

    base = build_fleet(1000, seed=7)
    hosts = tuple(host.name for host in base.hosts if host.region == "fra")
    inject(base, "deleted_open_file", hosts, random.Random(8), NOW)

    assert time.perf_counter() - started < 2.0
