"""Tests for incident_swarm.scripted (ScriptedLLM through the agent loops)."""

from __future__ import annotations

import json
import random

import pytest

from incident_swarm.agents import AgentRun, run_fixer, run_scout
from incident_swarm.audit import AuditLog
from incident_swarm.budget import BudgetConfig, BudgetTracker
from incident_swarm.evidence import Rejection, check_finding
from incident_swarm.faults import FAULT_ACTION, FAULT_KINDS, inject, make_ticket
from incident_swarm.fleet import build_fleet
from incident_swarm.llm import ScriptedLLM
from incident_swarm.model import EvidenceRef, Finding, Fleet, Ticket

NOW = "2026-12-02T21:14:05Z"
HOST = "host-003"


def _fleet_and_ticket(kind: str) -> tuple[Fleet, Ticket]:
    fleet, truth = inject(build_fleet(40, seed=7), kind, (HOST,), random.Random(1), NOW)
    ticket = make_ticket("T-1", truth, fleet, random.Random(2))
    return fleet, ticket


def _budget() -> BudgetTracker:
    return BudgetTracker(BudgetConfig(stop_file=None))


def _scout(
    fleet: Fleet,
    ticket: Ticket,
    *,
    seed: int = 0,
    error_rate: float = 0.0,
    max_steps: int = 8,
) -> AgentRun:
    return run_scout(
        "scout-1",
        ticket,
        HOST,
        "storage",
        fleet,
        ScriptedLLM(seed=seed, error_rate=error_rate),
        _budget(),
        AuditLog(),
        max_steps=max_steps,
    )


def _expected_params(kind: str, fleet: Fleet) -> tuple[tuple[str, str], ...]:
    host = fleet.host(HOST)
    if kind == "inode_exhaustion":
        return (("mount", "/data"),)
    if kind == "deleted_open_file":
        return (("pid", str(next(p.pid for p in host.processes if p.name == "logshipper"))),)
    if kind == "mtu_mismatch":
        return (("value", "1420"),)
    if kind == "crashed_service":
        return (("service", "app"),)
    if kind == "customer_volume_errors":
        return (("volume", next(d.volume for d in host.disks if d.volume is not None)),)
    if kind == "wireguard_peer_stale":
        return (("peer", f"gw-{host.region}-1"),)
    return ()


@pytest.mark.parametrize("kind", FAULT_KINDS)
def test_scout_finds_every_fault_kind(kind: str) -> None:
    fleet, ticket = _fleet_and_ticket(kind)

    run = _scout(fleet, ticket)

    assert run.error is None
    assert run.steps == run.llm_calls
    assert 1 <= run.steps <= 8
    assert run.tokens > 0
    assert len(run.findings) == 1
    finding = run.findings[0]
    assert finding.host == HOST
    assert finding.kind == kind
    assert not isinstance(check_finding(fleet, finding), Rejection)

    lines = {line.evidence_id: line for line in fleet.host(HOST).logs}
    for ref in finding.evidence:
        assert ref.id in lines
        assert ref.quote in lines[ref.id].text

    if kind == "inode_exhaustion":
        assert finding.detail("mount") == "/data"
    elif kind == "deleted_open_file":
        shipper = next(p for p in fleet.host(HOST).processes if p.name == "logshipper")
        assert finding.detail("pid") == str(shipper.pid)
    elif kind == "mtu_mismatch":
        assert finding.detail("path_mtu") == "1420"
    elif kind == "crashed_service":
        assert finding.detail("service") == "app"
    elif kind == "customer_volume_errors":
        volume = next(d.volume for d in fleet.host(HOST).disks if d.volume is not None)
        assert finding.detail("volume") == volume


def test_healthy_host_gives_no_findings() -> None:
    fleet = build_fleet(40, seed=7)
    ticket = Ticket(
        id="T-2",
        title="Routine check",
        description="Nothing reported on host-003.",
        hint_hosts=(HOST,),
    )

    run = _scout(fleet, ticket)

    assert run.error is None
    assert run.findings == ()
    assert run.steps >= 3


def test_scout_runs_are_deterministic() -> None:
    fleet, ticket = _fleet_and_ticket("deleted_open_file")

    first = _scout(fleet, ticket)
    second = _scout(fleet, ticket)

    assert first == second


@pytest.mark.parametrize("kind", FAULT_KINDS)
def test_fixer_maps_every_kind_to_its_action(kind: str) -> None:
    fleet, ticket = _fleet_and_ticket(kind)
    scout = _scout(fleet, ticket)

    run = run_fixer(
        "fixer-1", ticket, scout.findings, fleet, ScriptedLLM(seed=0), _budget(), AuditLog()
    )

    assert run.error is None
    assert len(run.proposals) == 1
    proposal = run.proposals[0]
    assert proposal.action == FAULT_ACTION[kind]
    assert proposal.host == HOST
    assert proposal.params == _expected_params(kind, fleet)
    assert set(proposal.evidence_ids) <= {
        ref.id for ref in scout.findings[0].evidence
    }


def test_fixer_makes_one_proposal_per_finding() -> None:
    fleet = build_fleet(40, seed=7)
    findings = tuple(
        Finding(
            host=f"host-{index:03d}",
            kind="mtu_mismatch",
            hypothesis="path mtu smaller than interface mtu",
            confidence=0.9,
            evidence=(EvidenceRef(id=f"host-{index:03d}/proxy#1", quote="upstream timeout"),),
            details=(("path_mtu", "1420"),),
        )
        for index in range(30)
    )
    ticket = Ticket(
        id="T-3",
        title="Elevated errors in fra: 30 hosts",
        description="Large downloads time out on many hosts.",
        hint_hosts=(fleet.names()[0],),
        region="fra",
    )

    run = run_fixer(
        "fixer-1", ticket, findings, fleet, ScriptedLLM(seed=0), _budget(), AuditLog()
    )

    assert run.error is None
    assert len(run.proposals) == 30
    assert [p.host for p in run.proposals] == [f"host-{index:03d}" for index in range(30)]
    assert all(
        p.action == "set_mtu" and p.param("value") == "1420" for p in run.proposals
    )


def test_error_rate_makes_both_mistake_kinds_deterministically() -> None:
    rejected: list[Finding] = []
    wrong_kinds: list[Finding] = []
    for kind in FAULT_KINDS:
        fleet, ticket = _fleet_and_ticket(kind)
        first = _scout(fleet, ticket, seed=0, error_rate=1.0)
        second = _scout(fleet, ticket, seed=0, error_rate=1.0)
        assert first == second
        assert len(first.findings) == 1
        finding = first.findings[0]
        outcome = check_finding(fleet, finding)
        if isinstance(outcome, Rejection):
            rejected.append(finding)
        else:
            assert finding.kind != kind
            lines = {line.evidence_id: line for line in fleet.host(HOST).logs}
            for ref in finding.evidence:
                assert ref.id in lines
                assert ref.quote in lines[ref.id].text
            wrong_kinds.append(finding)

    assert rejected, "error_rate=1.0 must produce a finding rejected by the evidence checker"
    assert wrong_kinds, "error_rate=1.0 must also produce a wrong kind with real evidence"


def test_scripted_fixer_returns_no_proposals_for_no_findings() -> None:
    fleet = build_fleet(40, seed=7)
    ticket = Ticket(id="T-4", title="Clean", description="Nothing wrong.", hint_hosts=(HOST,))

    run = run_fixer("fixer-1", ticket, (), fleet, ScriptedLLM(seed=0), _budget(), AuditLog())

    assert run.error is None
    assert run.proposals == ()
