"""Tests for incident_swarm.agents (SPEC "agents.py")."""

from __future__ import annotations

import json
import random
from collections.abc import Mapping, Sequence

import pytest

from incident_swarm.actions import get_actions
from incident_swarm.agents import FIXER_SYSTEM, SCOUT_SYSTEM, AgentRun, run_fixer, run_scout
from incident_swarm.audit import AuditLog
from incident_swarm.budget import BudgetConfig, BudgetExceeded, BudgetTracker
from incident_swarm.faults import inject
from incident_swarm.fleet import append_logs, build_fleet
from incident_swarm.llm import LLMError, LLMReply, ScriptedLLM
from incident_swarm.model import EvidenceRef, Finding, LogLine, Ticket
from incident_swarm.tools import get_tools

NOW = "2026-12-02T21:14:05Z"
HOST = "host-003"
TICKET = Ticket(
    id="T-10",
    title="Degraded host host-003",
    description="Application writes fail and clients see errors.",
    hint_hosts=(HOST,),
)


class FakeLLM:
    """Returns a scripted sequence of raw reply texts and records every call."""

    def __init__(self, replies: Sequence[str], tokens: tuple[int, int] = (10, 5)) -> None:
        self._replies = list(replies)
        self._tokens = tokens
        self.calls: list[tuple[str, list[dict[str, str]]]] = []

    def complete(self, system: str, messages: Sequence[Mapping[str, str]]) -> LLMReply:
        self.calls.append((system, [dict(message) for message in messages]))
        index = min(len(self.calls) - 1, len(self._replies) - 1)
        return LLMReply(
            text=self._replies[index],
            prompt_tokens=self._tokens[0],
            completion_tokens=self._tokens[1],
        )


class FailingLLM:
    def complete(self, system: str, messages: Sequence[Mapping[str, str]]) -> LLMReply:
        raise LLMError("endpoint down")


def _budget(**changes: object) -> BudgetTracker:
    settings: dict[str, object] = {"stop_file": None}
    settings.update(changes)
    return BudgetTracker(BudgetConfig(**settings))  # type: ignore[arg-type]


def _tool(name: str, host: str = HOST) -> str:
    return json.dumps({"action": "tool", "tool": name, "args": {"host": host}})


def _run_cert_scout() -> tuple[FakeLLM, BudgetTracker, AuditLog, AgentRun, LogLine]:
    """Run one scout against a host with an expired certificate."""
    fleet, _ = inject(build_fleet(40, seed=7), "cert_expired", (HOST,), random.Random(1), NOW)
    line = next(
        item for item in fleet.host(HOST).logs if "certificate has expired" in item.text
    )
    final = {
        "action": "final",
        "findings": [
            {
                "host": HOST,
                "kind": "cert_expired",
                "hypothesis": "the certificate expired",
                "confidence": 0.8,
                "evidence": [{"id": line.evidence_id, "quote": "certificate has expired"}],
                "details": {},
            }
        ],
    }
    llm = FakeLLM([_tool("host_overview"), json.dumps(final)])
    budget = _budget()
    audit = AuditLog()
    run = run_scout("scout-7", TICKET, HOST, "services", fleet, llm, budget, audit)
    return llm, budget, audit, run, line


def test_system_prompts_start_with_roles_and_list_capabilities() -> None:
    assert SCOUT_SYSTEM.startswith("ROLE: scout")
    assert FIXER_SYSTEM.startswith("ROLE: fixer")
    for name in get_tools():
        assert name in SCOUT_SYSTEM
    for name in get_actions():
        assert name in FIXER_SYSTEM


def test_scout_runs_tools_and_returns_final_findings() -> None:
    _llm, budget, audit, run, line = _run_cert_scout()

    assert run.agent_id == "scout-7"
    assert run.error is None
    assert run.steps == run.llm_calls == 2
    assert run.tokens == 30
    assert run.proposals == ()
    assert run.findings == (
        Finding(
            host=HOST,
            kind="cert_expired",
            hypothesis="the certificate expired",
            confidence=0.8,
            evidence=(EvidenceRef(id=line.evidence_id, quote="certificate has expired"),),
        ),
    )

    assert budget.snapshot()["llm_calls"] == 2
    assert budget.snapshot()["tokens"] == 30

    events = audit.events()
    llm_events = [event for event in events if event["event"] == "llm_call"]
    tool_events = [event for event in events if event["event"] == "tool_call"]
    assert len(llm_events) == 2
    assert all(event["agent"] == "scout-7" for event in llm_events)
    assert [event["prompt_tokens"] for event in llm_events] == [10, 10]
    assert [event["completion_tokens"] for event in llm_events] == [5, 5]
    assert len(tool_events) == 1
    assert tool_events[0]["agent"] == "scout-7"
    assert tool_events[0]["tool"] == "host_overview"
    assert tool_events[0]["ok"] is True


def test_scout_prompts_carry_the_ticket_host_focus_and_tool_results() -> None:
    llm, *_rest = _run_cert_scout()

    first_message = llm.calls[0][1][0]["content"]
    assert TICKET.title in first_message
    assert TICKET.description in first_message
    assert f"HOST: {HOST}" in first_message
    assert "FOCUS: services" in first_message

    tool_result = llm.calls[1][1][-1]
    assert tool_result["role"] == "user"
    assert tool_result["content"].startswith("TOOL_RESULT host_overview: ")
    assert HOST in tool_result["content"]


def test_scout_drops_malformed_findings_and_audits() -> None:
    fleet = build_fleet(40, seed=7)
    line = fleet.host(HOST).logs[0]
    good = {
        "host": HOST,
        "kind": "cert_expired",
        "hypothesis": "the certificate expired",
        "confidence": 0.5,
        "evidence": [{"id": line.evidence_id, "quote": line.text}],
        "details": {},
    }
    malformed = [
        {"kind": "cert_expired", "hypothesis": "h", "confidence": 0.5, "evidence": []},
        {"host": HOST, "kind": 5, "hypothesis": "h", "confidence": 0.5, "evidence": []},
        {"host": HOST, "kind": "cert_expired", "hypothesis": "h", "confidence": "high",
         "evidence": []},
        {"host": HOST, "kind": "cert_expired", "hypothesis": "h", "confidence": 0.5,
         "evidence": [{"id": line.evidence_id}]},
        {"host": HOST, "kind": "cert_expired", "hypothesis": "h", "confidence": 0.5,
         "evidence": [], "details": {"mount": ["/data"]}},
        {"host": HOST, "kind": "cert_expired", "hypothesis": "h", "confidence": 0.5,
         "evidence": "not-a-list"},
        "not-an-object",
    ]
    llm = FakeLLM([json.dumps({"action": "final", "findings": [good, *malformed]})])
    audit = AuditLog()

    run = run_scout("scout-4", TICKET, HOST, "storage", fleet, llm, _budget(), audit)

    assert run.error is None
    assert run.findings == (
        Finding(
            host=HOST,
            kind="cert_expired",
            hypothesis="the certificate expired",
            confidence=0.5,
            evidence=(EvidenceRef(id=line.evidence_id, quote=line.text),),
        ),
    )
    dropped = [event for event in audit.events() if event["event"] == "finding_dropped"]
    assert len(dropped) == len(malformed)
    assert all(event["agent"] == "scout-4" and event["reason"] for event in dropped)


def test_scout_accepts_numeric_and_misplaced_details() -> None:
    # Real models often send numbers and sometimes put details inside an evidence item.
    fleet = build_fleet(40, seed=7)
    line = fleet.host(HOST).logs[0]
    finding = {
        "host": HOST,
        "kind": "deleted_open_file",
        "hypothesis": "a deleted file is held open",
        "confidence": 0.8,
        "evidence": [{"id": line.evidence_id, "quote": line.text, "details": {"pid": 4242}}],
        "details": {"path_mtu": 1420.0},
    }
    llm = FakeLLM([json.dumps({"action": "final", "findings": [finding]})])

    run = run_scout("scout-9", TICKET, HOST, "storage", fleet, llm, _budget(), AuditLog())

    assert len(run.findings) == 1
    assert run.findings[0].details == (("path_mtu", "1420"), ("pid", "4242"))


def test_invalid_replies_are_retried_twice_then_fail() -> None:
    llm = FakeLLM(["not json at all"])
    audit = AuditLog()

    run = run_scout(
        "scout-9", TICKET, HOST, "storage", build_fleet(40, seed=7), llm, _budget(), audit
    )

    assert run.error is not None
    assert "invalid reply" in run.error
    assert run.findings == ()
    assert run.steps == run.llm_calls == 3
    assert len(llm.calls) == 3
    assert llm.calls[1][1][-1]["content"].startswith("ERROR: ")
    assert llm.calls[2][1][-1]["content"].startswith("ERROR: ")
    assert sum(1 for event in audit.events() if event["event"] == "llm_call") == 3


def test_scout_stops_after_max_steps() -> None:
    llm = FakeLLM([_tool("host_overview")])
    audit = AuditLog()

    run = run_scout(
        "scout-2", TICKET, HOST, "storage", build_fleet(40, seed=7), llm, _budget(), audit,
        max_steps=4,
    )

    assert run.steps == run.llm_calls == 4
    assert run.findings == ()
    assert run.error is not None
    assert "max steps" in run.error
    assert sum(1 for event in audit.events() if event["event"] == "tool_call") == 4


def test_unknown_tool_is_answered_with_an_error_result() -> None:
    llm = FakeLLM(
        [
            json.dumps({"action": "tool", "tool": "launch_missiles", "args": {}}),
            json.dumps({"action": "final", "findings": []}),
        ]
    )
    audit = AuditLog()

    run = run_scout(
        "scout-3", TICKET, HOST, "storage", build_fleet(40, seed=7), llm, _budget(), audit
    )

    assert run.error is None
    assert run.findings == ()
    tool_events = [event for event in audit.events() if event["event"] == "tool_call"]
    assert len(tool_events) == 1
    assert tool_events[0]["ok"] is False
    assert '"ok": false' in llm.calls[1][1][-1]["content"]


def test_tool_results_are_truncated_to_4000_chars() -> None:
    fleet = build_fleet(5, seed=7)
    entries = [("app", NOW, "x" * 200) for _ in range(60)]
    fleet = fleet.with_host(append_logs(fleet.host(HOST), entries))
    llm = FakeLLM([_tool("read_logs"), json.dumps({"action": "final", "findings": []})])

    run_scout("scout-5", TICKET, HOST, "storage", fleet, llm, _budget(), AuditLog())

    assert len(llm.calls[1][1][-1]["content"]) == 4000


def test_scout_raises_when_the_llm_budget_is_exhausted() -> None:
    fleet = build_fleet(40, seed=7)
    budget = _budget(max_llm_calls=2)

    with pytest.raises(BudgetExceeded):
        run_scout("scout-1", TICKET, HOST, "storage", fleet, ScriptedLLM(seed=0), budget,
                  AuditLog())


def test_a_call_that_breaks_the_token_budget_is_still_audited_for_cost() -> None:
    llm = FakeLLM([json.dumps({"action": "final", "findings": []})], tokens=(900, 200))
    audit = AuditLog()

    with pytest.raises(BudgetExceeded):
        run_scout("scout-1", TICKET, HOST, "storage", build_fleet(40, seed=7), llm,
                  _budget(max_tokens=1000), audit)

    calls = [event for event in audit.events() if event["event"] == "llm_call"]
    assert [(call["prompt_tokens"], call["completion_tokens"]) for call in calls] == [(900, 200)]


def test_scout_honours_the_kill_switch(tmp_path: object) -> None:
    stop = tmp_path / "STOP"  # type: ignore[operator]
    stop.write_text("stop", encoding="utf-8")
    llm = FakeLLM([json.dumps({"action": "final", "findings": []})])

    with pytest.raises(BudgetExceeded):
        run_scout(
            "scout-1", TICKET, HOST, "storage", build_fleet(40, seed=7), llm,
            _budget(stop_file=str(stop)), AuditLog(),
        )
    assert llm.calls == []


def test_llm_errors_end_the_agent_without_raising() -> None:
    audit = AuditLog()

    run = run_scout(
        "scout-6", TICKET, HOST, "storage", build_fleet(40, seed=7), FailingLLM(),
        _budget(), audit,
    )

    assert run.error is not None
    assert "endpoint down" in run.error
    assert run.steps == 0
    assert run.findings == ()
    assert any(event["event"] == "llm_error" for event in audit.events())


def _fixer_proposals() -> list[dict[str, object]]:
    """Two valid proposals mixed with six invalid ones."""
    return [
        {"action": "renew_cert", "host": "host-003",
         "evidence": ["host-003/proxy#2"], "reason": "expired"},
        {"action": "launch_missiles", "host": "host-003"},
        {"action": "set_mtu", "host": "host-004"},
        {"action": "set_mtu", "host": "host-004", "params": {"value": "1420", "extra": "1"}},
        {"action": "set_mtu", "host": "host-004", "params": {"value": {"nested": 1}}},
        {"action": "renew_cert", "host": "host-003", "evidence": ["host-003/proxy#99"]},
        {"action": "renew_cert", "host": "host-003", "evidence": "host-003/proxy#2"},
        {"action": "set_mtu", "host": "host-004", "params": {"value": 1420},
         "evidence": ["host-004/proxy#1"]},
    ]


def test_fixer_validates_and_drops_bad_proposals() -> None:
    findings = (
        Finding(
            host="host-003",
            kind="cert_expired",
            hypothesis="h",
            confidence=0.9,
            evidence=(EvidenceRef(id="host-003/proxy#2", quote="certificate has expired"),),
        ),
        Finding(
            host="host-004",
            kind="mtu_mismatch",
            hypothesis="h",
            confidence=0.9,
            evidence=(EvidenceRef(id="host-004/proxy#1", quote="upstream timeout"),),
            details=(("path_mtu", "1420"),),
        ),
    )
    proposals = _fixer_proposals()
    llm = FakeLLM([json.dumps({"action": "final", "proposals": proposals})])
    audit = AuditLog()

    run = run_fixer(
        "fixer-3", TICKET, findings, build_fleet(40, seed=7), llm, _budget(), audit
    )

    assert run.error is None
    assert len(run.proposals) == 2
    renew, set_mtu = run.proposals
    assert renew.action == "renew_cert"
    assert renew.host == "host-003"
    assert renew.params == ()
    assert renew.evidence_ids == ("host-003/proxy#2",)
    assert renew.reason == "expired"
    assert set_mtu.action == "set_mtu"
    assert set_mtu.host == "host-004"
    assert set_mtu.params == (("value", "1420"),)
    assert set_mtu.evidence_ids == ("host-004/proxy#1",)
    dropped = [event for event in audit.events() if event["event"] == "proposal_dropped"]
    assert len(dropped) == len(proposals) - 2
    assert all(event["agent"] == "fixer-3" and event["reason"] for event in dropped)


def test_fixer_rejects_a_tool_call_and_retries() -> None:
    llm = FakeLLM(
        [
            json.dumps({"action": "tool", "tool": "read_logs", "args": {}}),
            json.dumps({"action": "final", "proposals": []}),
        ]
    )

    run = run_fixer(
        "fixer-1", TICKET, (), build_fleet(40, seed=7), llm, _budget(), AuditLog()
    )

    assert run.error is None
    assert run.proposals == ()
    assert run.steps == 2
    assert llm.calls[1][1][-1]["content"].startswith("ERROR: ")
