"""A ticket is only resolved when every host it fixed passes every health check (review R1-1).

The host has two independent problems: an expired certificate, then exhausted inodes. The ticket
is about the inodes. grow_volume fixes them and verifies, because verification only checks the
problem the action targets; the certificate stays expired. The ticket must not report resolved.
"""

from __future__ import annotations

import random

import pytest

from incident_swarm.audit import AuditLog
from incident_swarm.budget import BudgetConfig
from incident_swarm.faults import inject, make_ticket
from incident_swarm.fleet import build_fleet, host_health
from incident_swarm.llm import ScriptedLLM
from incident_swarm.orchestrator import PARTIALLY_RESOLVED, SwarmConfig, handle_ticket
from incident_swarm.policy import AlwaysApprove, ladder_for

NOW = "2026-12-02T21:14:05Z"
HOST = "host-003"


@pytest.mark.parametrize("profile", ("first", "earned"))
def test_a_second_unrelated_problem_keeps_the_ticket_open(profile: str) -> None:
    base = build_fleet(40, seed=7)
    fleet, _ = inject(base, "cert_expired", (HOST,), random.Random(1), NOW)
    fleet, truth = inject(fleet, "inode_exhaustion", (HOST,), random.Random(2), NOW)
    ticket = make_ticket("T-001", truth, fleet, random.Random(3))

    after, report, _ = handle_ticket(
        ticket,
        fleet,
        lambda agent_id: ScriptedLLM(seed=7),
        ladder_for(profile),
        AlwaysApprove(),
        SwarmConfig(budget=BudgetConfig(stop_file=None)),
        AuditLog(),
    )

    assert report.root_cause == "inode_exhaustion"
    assert all(result.verified for result in report.results)
    assert host_health(after, HOST) == ("cert_expired",)
    assert report.status == PARTIALLY_RESOLVED
    assert any(
        "still unhealthy after the fix" in note and f"{HOST} (cert_expired)" in note
        for note in report.notes
    )


def test_a_single_fault_still_resolves() -> None:
    base = build_fleet(40, seed=7)
    fleet, truth = inject(base, "inode_exhaustion", (HOST,), random.Random(2), NOW)
    ticket = make_ticket("T-001", truth, fleet, random.Random(3))

    after, report, _ = handle_ticket(
        ticket,
        fleet,
        lambda agent_id: ScriptedLLM(seed=7),
        ladder_for("first"),
        AlwaysApprove(),
        SwarmConfig(budget=BudgetConfig(stop_file=None)),
        AuditLog(),
    )

    assert host_health(after, HOST) == ()
    assert report.status == "resolved_auto"
    assert not any("still unhealthy" in note for note in report.notes)
