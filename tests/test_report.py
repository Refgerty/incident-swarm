"""Tests for the markdown renderings in report.py (task T5)."""

from __future__ import annotations

from dataclasses import replace

from incident_swarm.evidence import Rejection
from incident_swarm.model import ActionProposal, ActionResult, EvidenceRef, Finding, Ticket
from incident_swarm.orchestrator import TicketReport
from incident_swarm.policy import initial_ladder
from incident_swarm.report import (
    render_bench_report,
    render_bench_summary,
    render_ladder,
    render_scale_table,
    render_ticket_report,
)

HOST = "host-003"


def _finding(host: str, line: int, quote: str) -> Finding:
    return Finding(
        host=host,
        kind="inode_exhaustion",
        hypothesis="inodes are full",
        confidence=0.9,
        evidence=(EvidenceRef(id=f"{host}/kernel#{line}", quote=quote),),
        details=(("mount", "/data"),),
    )


def _result(host: str, verified: bool, rolled_back: bool, reason: str) -> ActionResult:
    return ActionResult(
        proposal=ActionProposal("grow_volume", host, (("mount", "/data"),)),
        level="approval",
        approved=True,
        executed=True,
        verified=verified,
        rolled_back=rolled_back,
        reason=reason,
    )


def _report() -> TicketReport:
    findings = tuple(_finding(f"host-{n:03d}", n, f"no space left on device ({n})") for n in range(7))
    return TicketReport(
        ticket=Ticket("T-007", "Degraded host host-003", "Writes fail."),
        status="partially_resolved",
        root_cause="inode_exhaustion",
        hosts=tuple(finding.host for finding in findings),
        findings=findings,
        rejected=(Rejection(_finding(HOST, 99, "made up quote"), "line does not exist"),),
        results=(
            _result("host-000", True, False, "verified"),
            _result("host-001", False, True, "rolled back: a | b"),
        ),
        agents=8,
        llm_calls=31,
        tokens=12345,
        seconds=1.5,
        notes=("rollback in batch 1: remaining batches stopped",),
    )


def test_ticket_report_shows_outcome_evidence_actions_and_cost() -> None:
    text = render_ticket_report(_report())

    assert text.startswith("# T-007: Degraded host host-003\n")
    assert "- Status: **partially_resolved**" in text
    assert "- Root cause: inode_exhaustion" in text
    assert "- Hosts (7): host-000, host-001" in text
    assert "- Guardrails: 1 rejected claim, 1 rollback, 1 approval decision" in text
    assert "- Cost: 8 agents, 31 LLM calls, 12345 tokens, 1.50 s" in text
    assert '`host-000/kernel#0`: "no space left on device (0)"' in text
    assert "host-005/kernel#5" not in text  # only the top 5 quotes are shown
    assert "| # | action | host | level | approved | executed | verified | rolled back | reason |" in text
    assert "| 1 | grow_volume | host-000 | approval | yes | yes | yes | no | verified |" in text
    assert "rolled back: a \\| b" in text  # pipes inside cells are escaped
    assert "- rollback in batch 1: remaining batches stopped" in text


def test_ticket_report_lists_many_hosts_briefly() -> None:
    hosts = tuple(f"host-{n:03d}" for n in range(25))

    text = render_ticket_report(replace(_report(), hosts=hosts))

    assert "- Hosts (25): host-000, host-001" in text
    assert "host-009, ... (+15 more)" in text


def test_ticket_report_for_an_empty_run() -> None:
    empty = replace(
        _report(),
        status="escalated",
        root_cause=None,
        hosts=(),
        findings=(),
        rejected=(),
        results=(),
        notes=(),
    )

    text = render_ticket_report(empty)

    assert "- Root cause: not found" in text
    assert "- Hosts (0): none" in text
    assert "No verified evidence." in text
    assert "No actions were run." in text
    assert "## Notes" not in text


def test_bench_summary_is_a_markdown_table() -> None:
    summary = {
        "tickets": 40,
        "fixed_pct": 87.5,
        "cost_usd_per_ticket": 0.000412,
        "seconds_median": 0.25,
        "autonomy_curve": [10.0, 50.0, 90.0],
        "llm": "scripted",
        "flag": True,
    }

    lines = render_bench_summary(summary).splitlines()

    assert lines[:2] == ["| metric | value |", "| --- | --- |"]
    assert "| tickets | 40 |" in lines
    assert "| fixed_pct | 87.5 |" in lines
    assert "| cost_usd_per_ticket | 0.000412 |" in lines
    assert "| seconds_median | 0.25 |" in lines
    assert "| autonomy_curve | 10, 50, 90 |" in lines
    assert "| llm | scripted |" in lines
    assert "| flag | yes |" in lines


def test_ladder_table_lists_every_action() -> None:
    ladder = initial_ladder().record("grow_volume", "approval", True)

    lines = render_ladder(ladder).splitlines()

    assert lines[0] == "| action | level | streak | promotions | demotions |"
    assert "| grow_volume | approval | 1 | 0 | 0 |" in lines
    assert len(lines) == 2 + len(ladder.entries)


def test_bench_report_carries_caveats_curve_and_ladder() -> None:
    summary = {"tickets": 20, "llm": "scripted", "sim_latency_s": 1.0, "autonomy_curve": [0.0, 40.0]}

    text = render_bench_report(summary, initial_ladder())

    assert text.startswith("# Bench summary\n")
    assert "not model quality" in text
    assert "Simulated latency: 1 s per LLM call" in text
    assert "per block of 10 tickets: 0% -> 40%" in text
    assert "## Autonomy ladder" in text and "| renew_cert | approval |" in text


def test_bench_report_labels_a_partial_last_block() -> None:
    summary = {"tickets": 15, "llm": "scripted", "autonomy_curve": [0.0, 40.0]}

    text = render_bench_report(summary, initial_ladder())

    assert "per block of 10 tickets: 0% -> 40% (the last block has 5 tickets)" in text


def test_bench_report_for_a_real_model_has_no_scripted_caveat() -> None:
    text = render_bench_report({"tickets": 1, "llm": "deepseek", "autonomy_curve": []}, initial_ladder())

    assert "not model quality" not in text
    assert "Simulated latency" not in text
    assert "per block of 10 tickets: none" in text


def test_scale_table_has_a_caption_and_one_row_per_size() -> None:
    rows = [
        {"affected": 1, "agents": 4, "llm_calls": 19, "llm_errors": 0, "tokens": 22000, "seconds": 7.05,
         "fixed": True, "status": "resolved_with_approval", "cost_usd": 0.0, "llm": "scripted",
         "parallelism": 128, "sim_latency_s": 1.0},
        {"affected": 100, "agents": 101, "llm_calls": 601, "llm_errors": 2, "tokens": 700000,
         "seconds": 7.4, "fixed": True, "status": "resolved_with_approval", "cost_usd": 0.0,
         "llm": "scripted", "parallelism": 128, "sim_latency_s": 1.0},
    ]

    lines = render_scale_table(rows).splitlines()

    assert lines[0] == "llm=scripted, parallelism=128, simulated latency 1 s per LLM call"
    assert lines[2] == (
        "| affected | agents | llm_calls | llm_errors | tokens | seconds | fixed | status | cost_usd |"
    )
    assert lines[4] == "| 1 | 4 | 19 | 0 | 22000 | 7.05 | yes | resolved_with_approval | 0 |"
    assert lines[5].startswith("| 100 | 101 | 601 | 2 |")
    assert len(lines) == 6
    assert render_scale_table([]) == "No incidents were run.\n"
