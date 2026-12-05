"""End-to-end: the swarm diagnoses and fixes the five platform faults (task T8).

One host per fault, a fleet-wide state lag and a fleet-wide WireGuard incident, the
seeded mistakes, and the CLI demo. ``ScriptedLLM`` drives every agent, so these
tests measure the guardrails and the orchestration, never model quality.
"""

from __future__ import annotations

import random
import time

import pytest

from incident_swarm.audit import AuditLog
from incident_swarm.budget import BudgetConfig
from incident_swarm.cli import main
from incident_swarm.faults import FAULT_ACTION, FAULT_KINDS, inject, make_ticket
from incident_swarm.fleet import build_fleet, host_health
from incident_swarm.llm import ScriptedLLM
from incident_swarm.model import ActionProposal, Fleet, GroundTruth
from incident_swarm.orchestrator import SwarmConfig, handle_ticket
from incident_swarm.policy import AlwaysApprove, Ladder, ladder_for

NOW = "2026-12-02T21:14:05Z"
PLATFORM_KINDS = FAULT_KINDS[-5:]
SOFTWARE_KINDS = PLATFORM_KINDS[:4]
HARDWARE_KIND = "host_hardware_fault"
RESOLVED = ("resolved_auto", "resolved_with_approval")
NO_STOP = BudgetConfig(stop_file=None)


class SpyApprover:
    """Approves everything and remembers what it was asked."""

    def __init__(self) -> None:
        self.calls: list[ActionProposal] = []

    def decide(self, proposal: ActionProposal) -> bool:
        self.calls.append(proposal)
        return True


def _injected(base: Fleet, kind: str, hosts: tuple[str, ...]) -> tuple[Fleet, GroundTruth]:
    return inject(base, kind, hosts, random.Random(1), NOW)


def _handle(
    fleet: Fleet, truth: GroundTruth, ladder: Ladder, approver: object
) -> tuple[Fleet, object, AuditLog]:
    ticket = make_ticket("T-001", truth, fleet, random.Random(2))
    audit = AuditLog()
    llm = ScriptedLLM(seed=7)
    after, report, _ = handle_ticket(
        ticket,
        fleet,
        lambda agent_id: llm,
        ladder,
        approver,  # type: ignore[arg-type]
        SwarmConfig(budget=NO_STOP),
        audit,
    )
    return after, report, audit


def _first_worker(base: Fleet) -> str:
    return next(host.name for host in base.hosts if host.role == "worker")


def _first_worker_with_a_volume_machine(base: Fleet) -> str:
    return next(
        host.name
        for host in base.hosts
        if host.role == "worker" and any(machine.volume for machine in host.machines)
    )


@pytest.mark.parametrize("kind", SOFTWARE_KINDS)
def test_a_single_host_software_fault_is_resolved_automatically(kind: str) -> None:
    base = build_fleet(40, seed=7)
    host = _first_worker(base)
    fleet, truth = _injected(base, kind, (host,))

    after, report, _audit = _handle(fleet, truth, ladder_for("first"), AlwaysApprove())

    assert report.root_cause == kind
    assert [(result.proposal.action, result.verified) for result in report.results] == [
        (FAULT_ACTION[kind], True)
    ]
    assert host_health(after, host) == ()
    assert report.status == "resolved_auto"


def test_a_hardware_fault_is_drained_and_left_partially_resolved_for_a_person() -> None:
    base = build_fleet(40, seed=7)
    host = _first_worker_with_a_volume_machine(base)
    staying = tuple(
        machine.id for machine in base.host(host).machines if machine.volume is not None
    )
    assert staying
    fleet, truth = _injected(base, HARDWARE_KIND, (host,))

    after, report, _audit = _handle(fleet, truth, ladder_for("first"), AlwaysApprove())

    assert report.root_cause == HARDWARE_KIND
    assert [(result.proposal.action, result.verified) for result in report.results] == [
        ("drain_host", True)
    ]
    assert host_health(after, host) == ()
    assert report.status == "partially_resolved"
    note = next(note for note in report.notes if note.startswith("follow-up for a person"))
    assert host in note
    assert all(machine_id in note for machine_id in staying)


@pytest.mark.parametrize("kind", SOFTWARE_KINDS)
def test_earned_autonomy_asks_a_person_once_per_action(kind: str) -> None:
    base = build_fleet(40, seed=7)
    host = _first_worker(base)
    fleet, truth = _injected(base, kind, (host,))
    spy = SpyApprover()

    after, report, _audit = _handle(fleet, truth, ladder_for("earned"), spy)

    assert report.status == "resolved_with_approval"
    assert [call.action for call in spy.calls] == [FAULT_ACTION[kind]]
    assert host_health(after, host) == ()


def test_fleet_wide_state_lag_rolls_out_canary_then_batches() -> None:
    base = build_fleet(1000, seed=7)
    hosts = tuple(host.name for host in base.hosts if host.region == "fra")[:100]
    fleet, truth = _injected(base, "state_lag", hosts)
    started = time.monotonic()

    after, report, audit = _handle(fleet, truth, ladder_for("first"), AlwaysApprove())

    elapsed = time.monotonic() - started
    assert elapsed < 15
    assert report.status == "resolved_auto"
    assert all(host_health(after, name) == () for name in hosts)
    events = [event["event"] for event in audit.events()]
    assert "canary" in events and events.count("batch") >= 1
    assert events.index("canary") < events.index("batch")


def test_fleet_wide_wireguard_resets_the_regions_gateway_on_every_host() -> None:
    base = build_fleet(300, seed=7)
    region = "ams"
    hosts = tuple(host.name for host in base.hosts if host.region == region)[:30]
    assert len(hosts) == 30
    fleet, truth = _injected(base, "wireguard_peer_stale", hosts)

    after, report, _audit = _handle(fleet, truth, ladder_for("first"), AlwaysApprove())

    assert len(report.results) == len(hosts)
    assert all(result.proposal.action == "reset_wireguard_peer" for result in report.results)
    assert {result.proposal.param("peer") for result in report.results} == {
        f"gw-{region}-1"
    }
    assert all(host_health(after, name) == () for name in hosts)


@pytest.mark.parametrize("seed", (7, 8))
@pytest.mark.parametrize("kind", PLATFORM_KINDS)
def test_seeded_mistakes_never_resolve_and_never_hurt_a_host(seed: int, kind: str) -> None:
    base = build_fleet(40, seed=7)
    host = _first_worker(base)
    fleet, truth = _injected(base, kind, (host,))
    ticket = make_ticket("T-001", truth, fleet, random.Random(2))
    llm = ScriptedLLM(seed=seed, error_rate=1.0)

    after, report, _ladder = handle_ticket(
        ticket,
        fleet,
        lambda agent_id: llm,
        ladder_for("first"),
        AlwaysApprove(),
        SwarmConfig(budget=NO_STOP),
        AuditLog(),
    )

    assert report.status not in RESOLVED
    assert host_health(after, host) != ()
    assert host_health(after, host) == host_health(fleet, host)
    for name in fleet.names():
        assert set(host_health(after, name)) <= set(host_health(fleet, name))


@pytest.mark.parametrize("kind", PLATFORM_KINDS)
def test_cli_demo_works_for_every_platform_kind(
    kind: str, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["demo", "--kind", kind, "--autonomy", "first"])

    out = capsys.readouterr().out
    assert code == 0
    assert out.startswith("# T-001: ")
    assert f"- Root cause: {kind}" in out
