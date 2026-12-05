"""Platform fault transforms: health, logs, scan, ticket and determinism (SPEC_PLATFORM.md section 3)."""

import random

import pytest

from incident_swarm.faults import FAULT_ACTION, FAULT_KINDS, inject, make_ticket
from incident_swarm.fleet import build_fleet, host_health
from incident_swarm.tools import run_tool

NOW = "2026-12-02T21:14:05Z"
TARGET = "host-003"

PLATFORM_KINDS = (
    "image_cache_full",
    "host_agent_wedged",
    "state_lag",
    "wireguard_peer_stale",
    "host_hardware_fault",
)

EXPECTED_HEALTH = {
    "image_cache_full": ("disk_full:/",),
    "host_agent_wedged": ("agent_stale",),
    "state_lag": ("state_lag",),
    "host_hardware_fault": ("hw_fault",),
}

PHRASES = {
    "image_cache_full": (
        "image pull failed for app-",
        "no space left on device",
        "machine ",
        "stuck in pending: image unpack failed",
    ),
    "host_agent_wedged": (
        "error: heartbeat overdue",
        "control loop blocked",
        "start request timeout after 30s",
    ),
    "state_lag": (
        "state replica ",
        "behind the cluster; last applied change",
        "routing error: app ",
        "not found in local state",
    ),
    "wireguard_peer_stale": (
        "handshake failed, last handshake",
        "dial tcp [fdaa:0:",
        ":5432: i/o timeout",
    ),
    "host_hardware_fault": (
        "mce: [Hardware Error]: CPU ",
        "Machine Check: 0 Bank ",
        "machine check events logged",
    ),
}


@pytest.fixture(scope="module")
def base():
    return build_fleet(200, seed=7)


def test_platform_kinds_are_appended_in_the_specified_order() -> None:
    assert FAULT_KINDS[-5:] == PLATFORM_KINDS
    assert tuple(FAULT_ACTION[kind] for kind in PLATFORM_KINDS) == (
        "reclaim_images",
        "restart_host_agent",
        "resync_state",
        "reset_wireguard_peer",
        "drain_host",
    )


@pytest.mark.parametrize("kind", PLATFORM_KINDS)
def test_platform_fault_health_logs_scan_ticket_and_determinism(base, kind: str) -> None:
    fleet, truth = inject(base, kind, (TARGET,), random.Random(1), NOW)
    region = fleet.host(TARGET).region
    expected = EXPECTED_HEALTH.get(kind, (f"wg_peer_stale:gw-{region}-1",))

    assert host_health(fleet, TARGET) == expected
    for name in fleet.names():
        if name != TARGET:
            assert host_health(fleet, name) == ()

    text = "\n".join(line.text for line in fleet.host(TARGET).logs)
    for phrase in PHRASES[kind]:
        assert phrase in text

    scan = run_tool(fleet, "fleet_health_scan", {})
    assert scan["ok"] is True
    assert TARGET in [row["host"] for row in scan["result"]]

    ticket = make_ticket("T-P", truth, fleet, random.Random(5))
    lowered = f"{ticket.title} {ticket.description}".lower()
    assert kind.lower() not in lowered
    assert FAULT_ACTION[kind].lower() not in lowered

    again, _ = inject(base, kind, (TARGET,), random.Random(1), NOW)
    assert again == fleet


def test_wireguard_fault_uses_the_regions_failover_gateway(base) -> None:
    hosts = tuple(host.name for host in base.hosts if host.region == "fra")[:10]
    assert len(hosts) == 10

    fleet, _ = inject(base, "wireguard_peer_stale", hosts, random.Random(2), NOW)

    for name in hosts:
        stale = [peer for peer, age in fleet.host(name).wg_peers if age > 180]
        assert stale == ["gw-fra-1"]


def test_image_cache_full_pends_the_first_started_machine(base) -> None:
    target = next(
        host.name for host in base.hosts if any(machine.state == "started" for machine in host.machines)
    )
    before = base.host(target)
    first_started = next(machine for machine in before.machines if machine.state == "started")

    fleet, _ = inject(base, "image_cache_full", (target,), random.Random(1), NOW)

    after = fleet.host(target)
    updated = next(machine for machine in after.machines if machine.id == first_started.id)
    assert updated.state == "pending"
    assert sum(machine.state == "pending" for machine in after.machines) == 1
    assert [machine.id for machine in after.machines] == [m.id for m in before.machines]


def test_image_cache_full_without_machines_writes_only_the_first_fault_line(base) -> None:
    edge = next(host for host in base.hosts if host.role == "edge")
    assert edge.machines == ()

    fleet, _ = inject(base, "image_cache_full", (edge.name,), random.Random(1), NOW)

    added = fleet.host(edge.name).logs[len(edge.logs) :]
    fault_lines = [line for line in added if "image pull failed for app-" in line.text]
    assert len(fault_lines) == 1 and fault_lines[0].source == "agent"
    assert not any("stuck in pending" in line.text for line in added)


@pytest.mark.parametrize("kind", ("host_agent_wedged", "state_lag"))
def test_machine_faults_work_on_a_host_without_machines(base, kind: str) -> None:
    edge = next(host for host in base.hosts if host.role == "edge")

    fleet, _ = inject(base, kind, (edge.name,), random.Random(1), NOW)

    text = "\n".join(line.text for line in fleet.host(edge.name).logs)
    if kind == "host_agent_wedged":
        assert "machine create request timeout after 30s" in text
        assert "start request timeout" not in text.replace(
            "machine create request timeout", ""
        )
    else:
        assert "routing error: app app-" in text
    assert host_health(fleet, edge.name) != ()
