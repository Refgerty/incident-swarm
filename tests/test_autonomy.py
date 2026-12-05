"""Autonomy profiles: "earned" (reversible actions ask until they earn trust) and "first"
(they run at once, guarded by canary, verification, rollback and budgets)."""

from __future__ import annotations

import random
from collections.abc import Sequence

import pytest

from incident_swarm.actions import RISK_REVERSIBLE, get_actions
from incident_swarm.audit import AuditLog
from incident_swarm.bench import bench_run, run_scale
from incident_swarm.budget import BudgetConfig
from incident_swarm.cli import main
from incident_swarm.faults import inject, make_ticket
from incident_swarm.fleet import build_fleet
from incident_swarm.llm import ScriptedLLM
from incident_swarm.model import ActionProposal
from incident_swarm.orchestrator import SwarmConfig, handle_ticket
from incident_swarm.policy import (
    APPROVAL,
    AUTO,
    AUTONOMY_EARNED,
    AUTONOMY_FIRST,
    AUTONOMY_PROFILES,
    decide,
    initial_ladder,
    ladder_for,
)

NOW = "2026-12-02T21:14:05Z"


class SpyApprover:
    def __init__(self) -> None:
        self.calls: list[ActionProposal] = []

    def decide(self, proposal: ActionProposal) -> bool:
        self.calls.append(proposal)
        return True


def _run_cli(argv: Sequence[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    try:
        code = main(list(argv))
    except SystemExit as exc:
        code = int(exc.code or 0)
    out, err = capsys.readouterr()
    return code, out, err


def test_the_profiles_are_earned_and_first() -> None:
    assert AUTONOMY_PROFILES == (AUTONOMY_EARNED, AUTONOMY_FIRST) == ("earned", "first")


def test_earned_autonomy_starts_from_the_initial_ladder() -> None:
    assert ladder_for(AUTONOMY_EARNED) == initial_ladder()
    assert ladder_for(AUTONOMY_EARNED, promote_after=5) == initial_ladder(5)


def test_autonomy_first_runs_reversible_actions_at_once_and_still_asks_for_risky_ones() -> None:
    ladder = ladder_for(AUTONOMY_FIRST, promote_after=4)

    assert ladder.promote_after == 4
    for name, spec in get_actions().items():
        assert decide(ladder, name) == (AUTO if spec.risk == RISK_REVERSIBLE else APPROVAL)


def test_an_unknown_autonomy_profile_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown autonomy profile 'yolo'"):
        ladder_for("yolo")


def test_customer_data_still_waits_for_a_person_under_autonomy_first() -> None:
    base = build_fleet(40, seed=7)
    fleet, truth = inject(base, "customer_volume_errors", ("host-003",), random.Random(1), NOW)
    ticket = make_ticket("T-001", truth, fleet, random.Random(2))
    llm = ScriptedLLM(seed=7)
    spy = SpyApprover()

    _, report, _ = handle_ticket(
        ticket, fleet, lambda agent_id: llm, ladder_for(AUTONOMY_FIRST), spy,
        SwarmConfig(budget=BudgetConfig(stop_file=None)), AuditLog(),
    )

    assert [call.action for call in spy.calls] == ["restore_customer_volume"]
    assert report.status == "resolved_with_approval"


def test_autonomy_first_needs_fewer_human_decisions_on_the_same_tickets() -> None:
    earned = bench_run(n_tickets=20, hosts=300, seed=7, error_rate=0.0)
    first = bench_run(n_tickets=20, hosts=300, seed=7, error_rate=0.0, autonomy=AUTONOMY_FIRST)

    assert (earned.summary["autonomy"], first.summary["autonomy"]) == ("earned", "first")
    assert first.summary["human_decisions"] < earned.summary["human_decisions"]
    assert first.summary["resolved_without_human_pct"] > earned.summary["resolved_without_human_pct"]
    assert first.summary["diagnosis_correct_pct"] == earned.summary["diagnosis_correct_pct"]
    assert first.summary["resolved_but_not_fixed"] == 0


def test_scale_under_autonomy_first_resolves_without_a_person() -> None:
    earned = run_scale(sizes=(10,), hosts=200)
    first = run_scale(sizes=(10,), hosts=200, autonomy=AUTONOMY_FIRST)

    assert earned[0]["status"] == "resolved_with_approval"
    assert first[0]["status"] == "resolved_auto"


def test_cli_demo_with_autonomy_first_resolves_without_approval(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out, _ = _run_cli(
        ["demo", "--kind", "mtu_mismatch", "--hosts", "100", "--autonomy", "first"], capsys
    )

    assert code == 0
    assert "- Status: **resolved_auto**" in out


def test_cli_bench_reports_the_autonomy_profile(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = _run_cli(
        ["bench", "--tickets", "5", "--hosts", "200", "--autonomy", "first"], capsys
    )

    assert code == 0
    assert "| autonomy | first |" in out


def test_cli_rejects_an_unknown_autonomy_profile(capsys: pytest.CaptureFixture[str]) -> None:
    code, _, err = _run_cli(["demo", "--kind", "mtu_mismatch", "--autonomy", "maybe"], capsys)

    assert code == 2
    assert "invalid choice" in err
