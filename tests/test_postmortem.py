"""Tests for the postmortem draft built from the report and the audit log (task T9)."""

from __future__ import annotations

import json
import random
import re
from dataclasses import asdict
from datetime import datetime

import pytest

from incident_swarm.actions import get_actions
from incident_swarm.audit import AuditLog
from incident_swarm.budget import BudgetConfig
from incident_swarm.cli import main
from incident_swarm.faults import inject, make_ticket
from incident_swarm.fleet import build_fleet
from incident_swarm.llm import ScriptedLLM
from incident_swarm.model import (
    ActionProposal,
    ActionResult,
    EvidenceRef,
    Finding,
    Fleet,
    GroundTruth,
    Ticket,
)
from incident_swarm.orchestrator import SwarmConfig, TicketReport, handle_ticket
from incident_swarm.policy import AlwaysApprove, Ladder, ladder_for
from incident_swarm.postmortem import render_postmortem
from incident_swarm.tools import get_tools

NOW = "2026-12-02T21:14:05Z"
NO_STOP = BudgetConfig(stop_file=None)
HEADINGS = (
    "## Summary",
    "## Impact",
    "## Timeline",
    "## Root cause and evidence",
    "## What the swarm did",
    "## Follow-ups for people",
    "## Status page draft",
    "## Incident log draft",
)


def _section(text: str, start: str, end: str | None) -> str:
    body = text.split(start, 1)[1]
    return body if end is None else body.split(end, 1)[0]


def _run(
    fleet: Fleet,
    truth: GroundTruth,
    ladder: Ladder,
    llm: ScriptedLLM,
    config: SwarmConfig,
) -> tuple[Fleet, TicketReport, AuditLog]:
    ticket = make_ticket("T-001", truth, fleet, random.Random(2))
    audit = AuditLog()
    after, report, _ = handle_ticket(
        ticket,
        fleet,
        lambda agent_id: llm,
        ladder,
        AlwaysApprove(),
        config,
        audit,
    )
    return after, report, audit


def _first_worker_with_a_volume_machine(base: Fleet) -> str:
    return next(
        host.name
        for host in base.hosts
        if host.role == "worker" and any(machine.volume for machine in host.machines)
    )


def _window(text: str) -> tuple[int, int]:
    match = re.search(r"between (\d{2}):(\d{2}) and (\d{2}):(\d{2}) UTC", text)
    assert match is not None, text
    start = int(match.group(1)) * 60 + int(match.group(2))
    end = int(match.group(3)) * 60 + int(match.group(4))
    return start, end


# --- synthetic inputs for the renderer's edge cases ------------------------------------------


def _ticket(
    ticket_id: str = "T-9",
    title: str = "Synthetic ticket",
    hint_hosts: tuple[str, ...] = ("host-000",),
    region: str | None = None,
) -> Ticket:
    return Ticket(id=ticket_id, title=title, description="", hint_hosts=hint_hosts, region=region)


def _finding(host: str = "host-000", kind: str = "state_lag") -> Finding:
    return Finding(
        host=host,
        kind=kind,
        hypothesis="a synthetic hypothesis",
        confidence=0.9,
        evidence=(EvidenceRef(id=f"{host}/state#1", quote="state replica lagged"),),
    )


def _result(
    host: str = "host-000",
    action: str = "resync_state",
    level: str = "auto",
    verified: bool = True,
    rolled_back: bool = False,
    followup: str = "",
) -> ActionResult:
    return ActionResult(
        proposal=ActionProposal(action=action, host=host),
        level=level,
        approved=None,
        executed=True,
        verified=verified,
        rolled_back=rolled_back,
        reason="",
        followup=followup,
    )


def _report(**overrides: object) -> TicketReport:
    fields: dict[str, object] = {
        "ticket": _ticket(),
        "status": "resolved_auto",
        "root_cause": "state_lag",
        "hosts": ("host-000",),
        "findings": (_finding(),),
        "rejected": (),
        "results": (_result(),),
        "agents": 2,
        "llm_calls": 7,
        "tokens": 420,
        "seconds": 30.0,
        "notes": (),
    }
    fields.update(overrides)
    return TicketReport(**fields)  # type: ignore[arg-type]


# --- acceptance ------------------------------------------------------------------------------


def test_single_host_hardware_fault_drafts_every_section() -> None:
    base = build_fleet(40, seed=7)
    host = _first_worker_with_a_volume_machine(base)
    staying = tuple(machine.id for machine in base.host(host).machines if machine.volume)
    assert staying
    fleet, truth = inject(base, "host_hardware_fault", (host,), random.Random(1), NOW)
    after, report, audit = _run(
        fleet, truth, ladder_for("first"), ScriptedLLM(seed=7), SwarmConfig(budget=NO_STOP)
    )

    text = render_postmortem(report, audit.events(), fleet, after, NOW)

    assert text.startswith(f"# Postmortem draft: T-001: {report.ticket.title}")
    assert "> Draft written by the incident swarm from its audit log." in text
    for heading in HEADINGS:
        assert heading in text
    summary = _section(text, "## Summary", "## Impact")
    assert "1 affected host" in summary
    assert "1 healthy" in summary
    followups = _section(text, "## Follow-ups for people", "## Status page draft")
    assert all(machine_id in followups for machine_id in staying)
    status = _section(text, "## Status page draft", "## Incident log draft")
    assert "Monitoring" in status
    assert "host-" not in status
    assert "m-" not in status
    for name in (*get_actions(), *(tool.name for tool in get_tools().values())):
        assert name not in status
    assert "drain_host" in _section(text, "## Incident log draft", None)


def test_fleet_wide_state_lag_drafts_timeline_impact_and_resolution() -> None:
    base = build_fleet(1000, seed=7)
    hosts = tuple(host.name for host in base.hosts if host.region == "fra")[:40]
    fleet, truth = inject(base, "state_lag", hosts, random.Random(1), NOW)
    after, report, audit = _run(
        fleet, truth, ladder_for("first"), ScriptedLLM(seed=7), SwarmConfig(budget=NO_STOP)
    )
    assert report.status == "resolved_auto"
    assert report.root_cause == "state_lag"
    assert len(report.hosts) == 40

    text = render_postmortem(report, audit.events(), fleet, after, NOW)

    timeline = _section(text, "## Timeline", "## Root cause and evidence")
    rows = [
        line
        for line in timeline.splitlines()
        if line.startswith("| ") and not line.startswith("| t ") and "| --- |" not in line
    ]
    times = [float(line.split("|")[1].strip()) for line in rows]
    assert times == sorted(times)
    canary = next(index for index, line in enumerate(rows) if "canary:" in line)
    batches = [index for index, line in enumerate(rows) if "| batch " in line]
    assert batches
    assert all(index > canary for index in batches)

    status = _section(text, "## Status page draft", "## Incident log draft")
    assert "**Resolved**" in status
    start, end = _window(status)
    assert end > start

    impact = _section(text, "## Impact", "## Timeline")
    machines = [machine for name in report.hosts for machine in fleet.host(name).machines]
    started = sum(1 for machine in machines if machine.state == "started")
    stopped = sum(1 for machine in machines if machine.state == "stopped")
    pending = sum(1 for machine in machines if machine.state == "pending")
    apps = {machine.app for machine in machines}
    assert f"- Machines: {started} started, {stopped} stopped, {pending} pending" in impact
    assert f"- Apps: {len(apps)} distinct" in impact

    assert "canary + 2 batches" in _section(text, "## Incident log draft", None)


def test_escalated_ticket_reports_no_root_cause() -> None:
    base = build_fleet(40, seed=7)
    host = next(host.name for host in base.hosts if host.role == "worker")
    fleet, truth = inject(base, "state_lag", (host,), random.Random(1), NOW)
    outcomes: dict[int, tuple[Fleet, TicketReport, AuditLog]] = {}
    for seed in (7, 8):
        outcomes[seed] = _run(
            fleet,
            truth,
            ladder_for("first"),
            ScriptedLLM(seed=seed, error_rate=1.0),
            SwarmConfig(budget=NO_STOP),
        )

    seeds = [seed for seed, (_, report, _) in outcomes.items() if report.root_cause is None]
    assert seeds == [7]
    seed = seeds[0]
    after, report, audit = outcomes[seed]
    assert report.status == "escalated"

    text = render_postmortem(report, audit.events(), fleet, after, NOW)

    status = _section(text, "## Status page draft", "## Incident log draft")
    assert "Investigating" in status
    assert "no verified root cause" in _section(text, "## Incident log draft", None)


def test_long_rollout_is_cut_to_25_batch_rows() -> None:
    base = build_fleet(1000, seed=7)
    hosts = tuple(host.name for host in base.hosts if host.region == "fra")[:30]
    fleet, truth = inject(base, "state_lag", hosts, random.Random(1), NOW)
    config = SwarmConfig(batch_size=1, batch_growth=1, budget=NO_STOP)
    after, report, audit = _run(
        fleet, truth, ladder_for("first"), ScriptedLLM(seed=7), config
    )
    assert report.status == "resolved_auto"

    text = render_postmortem(report, audit.events(), fleet, after, NOW)

    timeline = _section(text, "## Timeline", "## Root cause and evidence")
    rows = [line for line in timeline.splitlines() if line.startswith("| ")]
    assert len([line for line in rows if "| batch " in line]) == 25
    assert any("... 4 more batches" in line for line in rows)


def test_render_is_pure_and_deterministic() -> None:
    base = build_fleet(40, seed=7)
    host = next(host.name for host in base.hosts if host.role == "worker")
    before, truth = inject(base, "state_lag", (host,), random.Random(1), NOW)
    after, report, audit = _run(
        before, truth, ladder_for("first"), ScriptedLLM(seed=7), SwarmConfig(budget=NO_STOP)
    )
    events = list(audit.events())
    events_snapshot = [dict(event) for event in events]
    report_snapshot = json.dumps(asdict(report), sort_keys=True, default=str)
    before_snapshot = Fleet(hosts=before.hosts, bad_config_versions=before.bad_config_versions)
    after_snapshot = Fleet(hosts=after.hosts, bad_config_versions=after.bad_config_versions)

    first = render_postmortem(report, events, before, after, NOW)
    second = render_postmortem(report, events, before, after, NOW)

    assert first == second
    assert events == events_snapshot
    assert json.dumps(asdict(report), sort_keys=True, default=str) == report_snapshot
    assert before == before_snapshot
    assert after == after_snapshot


def test_cli_demo_with_postmortem_prints_both(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["demo", "--kind", "state_lag", "--autonomy", "first", "--postmortem"])

    out = capsys.readouterr().out
    assert code == 0
    assert out.startswith("# T-001: ")
    assert "\n\n# Postmortem draft: T-001:" in out


# --- renderer edge cases ---------------------------------------------------------------------


def test_summary_counts_human_decisions_and_ignores_other_tickets() -> None:
    fleet = build_fleet(4, seed=7)
    report = _report(hosts=("host-000", "host-001"))
    events = (
        {"event": "approval", "ticket": "T-9", "action": "resync_state", "approved": True, "t": 0.1},
        {"event": "approval", "ticket": "T-9", "action": "resync_state", "approved": None, "t": 0.2},
        {"event": "approval", "ticket": "T-OTHER", "action": "resync_state", "approved": True, "t": 0.3},
        {"event": "llm_call", "agent": "T-9/scout-1", "t": 0.4},
    )

    summary = _section(render_postmortem(report, events, fleet, fleet, NOW), "## Summary", "## Impact")

    assert "- 2 affected hosts (2 healthy afterwards)" in summary
    assert "- Human decisions: 1" in summary


def test_timeline_covers_approval_outcomes_and_an_unrun_canary() -> None:
    fleet = build_fleet(2, seed=7)
    report = _report(status="awaiting_approval", results=())
    events = (
        {"event": "plan", "ticket": "T-9", "scope": 1, "scouts": 1, "t": 0.5},
        {"event": "approval", "ticket": "T-9", "action": "resync_state", "host": "host-000", "approved": True, "t": 1.0},
        {"event": "approval", "ticket": "T-9", "action": "reset_wireguard_peer", "host": "host-000", "approved": False, "t": 1.1},
        {"event": "approval", "ticket": "T-9", "action": "renew_cert", "host": "host-000", "approved": None, "t": 1.2},
        {"event": "canary", "ticket": "T-9", "action": "resync_state", "host": "host-000", "t": 1.3},
        {"event": "ticket_done", "ticket": "T-9", "status": "awaiting_approval", "t": 1.4},
    )

    text = render_postmortem(report, events, fleet, fleet, NOW)
    timeline = _section(text, "## Timeline", "## Root cause and evidence")

    assert "plan: 1 host in scope, 1 scout" in timeline
    assert "approval for resync_state: approved" in timeline
    assert "approval for reset_wireguard_peer: denied" in timeline
    assert "approval for renew_cert: no answer yet" in timeline
    assert "canary: resync_state on host-000: not run" in timeline
    assert "ticket done: awaiting_approval" in timeline
    assert timeline.count("investigation done:") == 1
    assert "No actions were run." in text
    assert "None." in _section(text, "## Follow-ups for people", "## Status page draft")
    assert "No action ran (status awaiting_approval)" in _section(
        text, "## Incident log draft", None
    )


def test_timeline_marks_a_rolled_back_canary_and_counts_batch_results() -> None:
    fleet = build_fleet(2, seed=7)
    results = (
        _result(host="host-000", verified=False, rolled_back=True),
        _result(host="host-001"),
    )
    report = _report(status="partially_resolved", hosts=("host-000", "host-001"), results=results)
    events = (
        {"event": "canary", "ticket": "T-9", "action": "resync_state", "host": "host-000", "t": 1.0},
        {
            "event": "action_result", "ticket": "T-9", "action": "resync_state", "host": "host-000",
            "level": "auto", "executed": True, "verified": False, "rolled_back": True, "t": 1.1,
        },
        {"event": "batch", "ticket": "T-9", "index": 1, "hosts": ["host-001"], "t": 1.2},
        {
            "event": "action_result", "ticket": "T-9", "action": "resync_state", "host": "host-001",
            "level": "auto", "executed": True, "verified": True, "rolled_back": False, "t": 1.3,
        },
        {"event": "ticket_done", "ticket": "T-9", "status": "partially_resolved", "t": 1.4},
    )

    text = render_postmortem(report, events, fleet, fleet, NOW)
    timeline = _section(text, "## Timeline", "## Root cause and evidence")

    assert "canary: resync_state on host-000: rolled back" in timeline
    assert "batch 1: 1 host, 1 verified, 0 rolled back" in timeline
    assert "| resync_state | 2 | auto | 1 | 1 |" in _section(
        text, "## What the swarm did", "## Follow-ups for people"
    )
    log = _section(text, "## Incident log draft", None)
    assert "The swarm ran resync_state on 2 host(s) (canary + 1 batch): 1 verified, 1 rolled back" in log


def test_a_batch_without_results_keeps_its_own_time() -> None:
    fleet = build_fleet(2, seed=7)
    report = _report(status="partially_resolved", hosts=("host-000",), results=(_result(),))
    events = (
        {"event": "canary", "ticket": "T-9", "action": "resync_state", "host": "host-000", "t": 1.0},
        {
            "event": "action_result", "ticket": "T-9", "action": "resync_state", "host": "host-000",
            "level": "auto", "executed": True, "verified": True, "rolled_back": False, "t": 1.1,
        },
        {"event": "batch", "ticket": "T-9", "index": 1, "hosts": [], "t": 1.2},
        {"event": "ticket_done", "ticket": "T-9", "status": "partially_resolved", "t": 1.3},
    )

    timeline = _section(
        render_postmortem(report, events, fleet, fleet, NOW), "## Timeline", "## Root cause and evidence"
    )

    assert "| 1.200 | batch 1: 0 hosts, 0 verified, 0 rolled back |" in timeline


def test_status_and_log_fall_back_without_hosts_or_a_known_cause() -> None:
    fleet = build_fleet(2, seed=7)
    report = _report(
        status="escalated",
        root_cause=None,
        hosts=(),
        findings=(),
        results=(),
        ticket=_ticket(hint_hosts=(), region=None),
    )
    events = ({"event": "ticket_done", "ticket": "T-9", "status": "escalated", "t": 1.0},)

    text = render_postmortem(report, events, fleet, fleet, NOW)

    assert "No affected hosts." in _section(text, "## Impact", "## Timeline")
    status = _section(text, "## Status page draft", "## Incident log draft")
    assert "Investigating" in status
    assert "Some apps had errors" in status
    assert "all regions" in status
    assert "no verified root cause" in _section(text, "## Incident log draft", None)
    assert "No actions were run." in text


def test_unknown_root_cause_uses_the_default_customer_impact() -> None:
    fleet = build_fleet(2, seed=7)
    report = _report(root_cause="mystery_kind", status="resolved_with_approval")

    text = render_postmortem(report, (), fleet, fleet, NOW)

    status = _section(text, "## Status page draft", "## Incident log draft")
    assert "**Resolved**" in status
    assert "Some apps had errors" in status
    assert "an unclassified fault" in _section(text, "## Incident log draft", None)


def test_followups_are_summarized_after_ten() -> None:
    fleet = build_fleet(12, seed=7)
    hosts = tuple(f"host-{index:03d}" for index in range(12))
    results = tuple(_result(host=host, followup=f"repair {host}") for host in hosts)
    report = _report(status="partially_resolved", hosts=hosts, results=results)

    text = render_postmortem(report, (), fleet, fleet, NOW)

    followups = _section(text, "## Follow-ups for people", "## Status page draft")
    assert followups.count("- host-") == 10
    assert "- ... and 2 more" in followups
    assert "- 12 affected hosts (12 healthy afterwards)" in _section(
        text, "## Summary", "## Impact"
    )


def test_evidence_section_lists_at_most_three_findings() -> None:
    fleet = build_fleet(4, seed=7)
    hosts = tuple(f"host-{index:03d}" for index in range(4))
    findings = tuple(_finding(host=host) for host in hosts)
    report = _report(hosts=hosts, findings=findings)

    evidence = _section(
        render_postmortem(report, (), fleet, fleet, NOW),
        "## Root cause and evidence",
        "## What the swarm did",
    )

    assert evidence.count("- `host-") == 3
    assert "host-003" not in evidence


def test_opened_at_is_formatted_as_the_status_page_window() -> None:
    fleet = build_fleet(2, seed=7)
    report = _report(status="resolved_auto", seconds=90.0)

    status = _section(
        render_postmortem(report, (), fleet, fleet, NOW), "## Status page draft", "## Incident log draft"
    )

    opened = datetime.strptime(NOW, "%Y-%m-%dT%H:%M:%SZ")
    assert opened.strftime("%H:%M") == "21:14"
    assert "between 21:14 and 21:16 UTC" in status


def test_repeated_evidence_is_listed_once() -> None:
    fleet = build_fleet(2, seed=7)
    findings = (_finding(), _finding(), _finding(host="host-001"))
    report = _report(hosts=("host-000", "host-001"), findings=findings)

    evidence = _section(
        render_postmortem(report, (), fleet, fleet, NOW),
        "## Root cause and evidence",
        "## What the swarm did",
    )

    assert evidence.count("host-000/state#1") == 1
    assert evidence.count("- `host-") == 2


def test_time_label_and_waves_follow_what_happened() -> None:
    fleet = build_fleet(2, seed=7)
    escalated = _report(status="escalated", root_cause=None, hosts=(), findings=(), results=())
    single = _report(results=(_result(),))
    events = ({"event": "canary", "ticket": "T-9", "action": "resync_state", "host": "host-000"},)

    escalated_text = render_postmortem(escalated, (), fleet, fleet, NOW)
    single_text = render_postmortem(single, events, fleet, fleet, NOW)

    assert "- Time in the swarm (not mitigated): 30.00 s" in escalated_text
    assert "- Time to mitigate: 30.00 s" in single_text
    assert "(canary only): 1 verified, 0 rolled back" in single_text
