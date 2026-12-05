"""A verified fix that still needs a person keeps the ticket open (follow-ups, SPEC_PLATFORM.md)."""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import replace

import pytest

from incident_swarm import rollout
from incident_swarm.actions import execute
from incident_swarm.audit import AuditLog
from incident_swarm.budget import BudgetConfig
from incident_swarm.faults import inject, make_ticket
from incident_swarm.fleet import build_fleet, host_health
from incident_swarm.llm import ScriptedLLM
from incident_swarm.model import ActionProposal, ActionResult, Fleet
from incident_swarm.orchestrator import SwarmConfig, TicketReport, handle_ticket
from incident_swarm.policy import AUTO, AlwaysApprove, initial_ladder
from incident_swarm.report import render_ticket_report

NOW = "2026-12-02T21:14:05Z"
NO_STOP = BudgetConfig(stop_file=None)


def _with_followup(text_for: Callable[[str], str]) -> Callable[..., tuple[Fleet, ActionResult]]:
    """execute, but every verified result carries a follow-up for a person."""

    def wrapped(
        fleet: Fleet, proposal: ActionProposal, level: str, approved: bool | None
    ) -> tuple[Fleet, ActionResult]:
        new_fleet, result = execute(fleet, proposal, level, approved)
        if result.verified:
            result = replace(result, followup=text_for(proposal.host))
        return new_fleet, result

    return wrapped


def _run(hosts: tuple[str, ...]) -> tuple[Fleet, TicketReport, AuditLog]:
    fleet, truth = inject(build_fleet(40, seed=7), "inode_exhaustion", hosts, random.Random(1), NOW)
    ticket = make_ticket("T-001", truth, fleet, random.Random(2))
    llm = ScriptedLLM(seed=7)
    audit = AuditLog()
    new_fleet, report, _ = handle_ticket(
        ticket,
        fleet,
        lambda agent_id: llm,
        initial_ladder(start_level=AUTO),
        AlwaysApprove(),
        SwarmConfig(budget=NO_STOP),
        audit,
    )
    return new_fleet, report, audit


def _results(audit: AuditLog) -> list[dict]:
    return [event for event in audit.events() if event["event"] == "action_result"]


def test_a_verified_fix_with_a_follow_up_is_only_partially_resolved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rollout, "execute", _with_followup(lambda host: f"repair {host}"))

    new_fleet, report, audit = _run(("host-003",))

    assert report.status == "partially_resolved"
    assert all(result.verified for result in report.results)
    assert host_health(new_fleet, "host-003") == ()
    assert "follow-up for a person: repair host-003" in report.notes
    assert _results(audit)[0]["followup"] == "repair host-003"


def test_follow_ups_on_several_hosts_share_one_note(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rollout, "execute", _with_followup(lambda host: f"repair {host}"))

    _, report, _ = _run(("host-001", "host-002", "host-003"))

    assert report.status == "partially_resolved"
    assert "follow-up for people on 3 hosts (first: repair host-001)" in report.notes


def test_without_follow_ups_the_ticket_is_resolved_and_the_audit_has_no_followup_field() -> None:
    _, report, audit = _run(("host-003",))

    assert report.status == "resolved_auto"
    assert not any("follow-up" in note for note in report.notes)
    assert all("followup" not in event for event in _results(audit))


def test_the_ticket_report_lists_follow_ups_and_cuts_long_lists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rollout, "execute", _with_followup(lambda host: f"repair {host}"))
    _, report, _ = _run(("host-003",))
    many = tuple(
        replace(report.results[0], proposal=replace(report.results[0].proposal, host=f"h-{i:02d}"),
                followup=f"repair h-{i:02d}")
        for i in range(12)
    )

    one = render_ticket_report(report)
    cut = render_ticket_report(replace(report, results=many))

    assert "## Follow-ups for people" in one
    assert "- host-003: repair host-003" in one
    assert "- h-09: repair h-09" in cut
    assert "h-10: repair" not in cut
    assert "- ... and 2 more" in cut
    assert "## Follow-ups" not in render_ticket_report(replace(report, results=()))
