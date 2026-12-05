"""Tests for the per-ticket lead: orchestrator.handle_ticket (task T5)."""

from __future__ import annotations

import copy
import json
import random
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import pytest

from incident_swarm.audit import AuditLog
from incident_swarm.bench import LatencyLLM
from incident_swarm.budget import BudgetConfig
from incident_swarm.faults import inject, make_ticket
from incident_swarm.fleet import build_fleet, host_health
from incident_swarm.llm import LLM, LLMError, LLMReply, ScriptedLLM, parse_json_reply
from incident_swarm.model import ActionProposal, Fleet, Ticket
from incident_swarm.orchestrator import SwarmConfig, TicketReport, handle_ticket
from incident_swarm.policy import (
    APPROVAL,
    AUTO,
    AlwaysApprove,
    Approver,
    Ladder,
    LadderEntry,
    NeverApprove,
    initial_ladder,
)

NOW = "2026-12-02T21:14:05Z"
HOST = "host-003"
NO_STOP = BudgetConfig(stop_file=None)


class SpyApprover:
    """Records every approval request and answers with a fixed decision."""

    def __init__(self, answer: bool) -> None:
        self.answer = answer
        self.calls: list[ActionProposal] = []

    def decide(self, proposal: ActionProposal) -> bool:
        self.calls.append(proposal)
        return self.answer


class StaticLLM:
    """Always answers with the same text."""

    def __init__(self, text: str) -> None:
        self.text = text

    def complete(self, system: str, messages: Sequence[Mapping[str, str]]) -> LLMReply:
        return LLMReply(text=self.text, prompt_tokens=10, completion_tokens=5)


class BrokenLLM:
    def complete(self, system: str, messages: Sequence[Mapping[str, str]]) -> LLMReply:
        raise LLMError("backend unavailable")


class CrashingLLM:
    """Fails the way a broken client library might: with something other than LLMError."""

    def complete(self, system: str, messages: Sequence[Mapping[str, str]]) -> LLMReply:
        raise RuntimeError("connection dropped mid-read")


class NoAnswerYet:
    """An approver whose person has not answered yet."""

    def decide(self, proposal: ActionProposal) -> bool | None:
        return None


class RewrittenFixer:
    """The scripted fixer, with its proposals rewritten (a model that skips or changes some)."""

    def __init__(self, rewrite: Callable[[list[dict]], list[dict]]) -> None:
        self.inner = ScriptedLLM(seed=7)
        self.rewrite = rewrite

    def complete(self, system: str, messages: Sequence[Mapping[str, str]]) -> LLMReply:
        reply = self.inner.complete(system, messages)
        payload = parse_json_reply(reply.text)
        rewritten = {**payload, "proposals": self.rewrite(list(payload.get("proposals", [])))}
        return LLMReply(json.dumps(rewritten), reply.prompt_tokens, reply.completion_tokens)


def _with_fixer(fixer: LLM) -> Callable[[str], LLM]:
    """Scripted scouts; the given fixer."""
    scripted = ScriptedLLM(seed=7)
    return lambda agent_id: fixer if "/fixer" in agent_id else scripted


def _incident(kind: str, hosts: Sequence[str], n_hosts: int = 40) -> tuple[Fleet, Ticket]:
    fleet, truth = inject(build_fleet(n_hosts, seed=7), kind, tuple(hosts), random.Random(1), NOW)
    return fleet, make_ticket("T-001", truth, fleet, random.Random(2))


def _region_incident(kind: str, region: str, count: int) -> tuple[Fleet, Ticket, tuple[str, ...]]:
    base = build_fleet(1000, seed=7)
    hosts = tuple(host.name for host in base.hosts if host.region == region)[:count]
    fleet, truth = inject(base, kind, hosts, random.Random(1), NOW)
    return fleet, make_ticket("T-100", truth, fleet, random.Random(2)), hosts


def _scripted() -> Callable[[str], LLM]:
    llm = ScriptedLLM(seed=7)
    return lambda agent_id: llm


def _final(findings: list[dict[str, object]]) -> str:
    return json.dumps({"action": "final", "findings": findings})


def _claim(host: str, kind: str, evidence_id: str, quote: str, **details: str) -> dict[str, object]:
    return {
        "host": host,
        "kind": kind,
        "hypothesis": f"{kind} on {host}",
        "confidence": 0.9,
        "evidence": [{"id": evidence_id, "quote": quote}],
        "details": details,
    }


def _liar_scouts(scout_text: str) -> Callable[[str], LLM]:
    """Scouts answer with ``scout_text``; the fixer is the scripted brain."""
    scout, fixer = StaticLLM(scout_text), ScriptedLLM(seed=7)
    return lambda agent_id: fixer if "/fixer" in agent_id else scout


def _handle(
    ticket: Ticket,
    fleet: Fleet,
    *,
    factory: Callable[[str], LLM] | None = None,
    ladder: Ladder | None = None,
    approver: Approver | None = None,
    config: SwarmConfig | None = None,
    audit: AuditLog | None = None,
) -> tuple[Fleet, TicketReport, Ladder]:
    return handle_ticket(
        ticket,
        fleet,
        _scripted() if factory is None else factory,
        initial_ladder() if ladder is None else ladder,
        AlwaysApprove() if approver is None else approver,
        SwarmConfig(budget=NO_STOP) if config is None else config,
        AuditLog() if audit is None else audit,
    )


def _entry(ladder: Ladder, action: str) -> LadderEntry:
    return dict(ladder.entries)[action]


def _events(audit: AuditLog, name: str) -> list[dict]:
    return [event for event in audit.events() if event["event"] == name]


def test_single_host_inode_exhaustion_is_fixed_after_one_approval() -> None:
    fleet, ticket = _incident("inode_exhaustion", (HOST,))
    audit = AuditLog()

    new_fleet, report, ladder = _handle(ticket, fleet, audit=audit)

    assert _events(audit, "plan")[0]["scouts"] == 3
    assert report.agents == 4  # three hypothesis scouts and one fixer
    assert report.root_cause == "inode_exhaustion"
    assert report.hosts == (HOST,)
    assert report.status == "resolved_with_approval"
    assert [result.proposal.action for result in report.results] == ["grow_volume"]
    assert host_health(fleet, HOST) != ()
    assert host_health(new_fleet, HOST) == ()
    assert _entry(ladder, "grow_volume").streak == 1
    assert report.llm_calls > 0 and report.tokens > 0 and report.seconds >= 0
    assert _events(audit, "ticket_done")[-1]["status"] == "resolved_with_approval"


def test_an_action_at_auto_runs_without_asking_a_human() -> None:
    fleet, ticket = _incident("inode_exhaustion", (HOST,))
    spy = SpyApprover(answer=False)

    new_fleet, report, _ = _handle(
        ticket, fleet, ladder=initial_ladder(start_level=AUTO), approver=spy
    )

    assert report.status == "resolved_auto"
    assert spy.calls == []
    assert [result.level for result in report.results] == [AUTO]
    assert host_health(new_fleet, HOST) == ()


def test_fleet_wide_incident_fans_out_and_rolls_out_canary_then_batches() -> None:
    fleet, ticket, hosts = _region_incident("bad_config_deploy", "fra", 100)
    audit = AuditLog()
    spy = SpyApprover(answer=True)
    started = time.monotonic()

    new_fleet, report, _ = _handle(ticket, fleet, approver=spy, audit=audit)

    assert time.monotonic() - started < 10
    assert _events(audit, "plan")[0]["scouts"] >= 100
    assert report.status == "resolved_with_approval"
    assert set(report.hosts) == set(hosts)
    assert all(host_health(new_fleet, name) == () for name in hosts)
    assert len(spy.calls) == 1  # asked once per (ticket, action), not once per host
    waves = [event for event in audit.events() if event["event"] in ("canary", "batch")]
    assert waves[0]["event"] == "canary"
    assert {event["event"] for event in waves[1:]} == {"batch"}
    batches = _events(audit, "batch")
    assert [len(batch["hosts"]) for batch in batches] == [10, 89]  # waves grow: 1, 10, 100, ...
    executed = [event["host"] for event in _events(audit, "action_result")]
    assert executed == sorted(hosts)


@pytest.mark.parametrize(
    ("approver", "status", "executed"),
    [
        (AlwaysApprove(), "resolved_with_approval", True),
        (NeverApprove(), "escalated", False),  # a "no" goes back to a person, it is not waiting
        (NoAnswerYet(), "awaiting_approval", False),
    ],
)
def test_customer_volume_repair_always_waits_for_a_human(
    approver: Approver, status: str, executed: bool
) -> None:
    fleet, ticket = _incident("customer_volume_errors", (HOST,))
    trusted = initial_ladder(start_level=AUTO)
    for _ in range(10):
        trusted = trusted.record("restore_customer_volume", APPROVAL, True)

    new_fleet, report, _ = _handle(ticket, fleet, ladder=trusted, approver=approver)

    assert report.status == status
    assert report.results and all(result.level == APPROVAL for result in report.results)
    assert any(result.executed for result in report.results) is executed
    assert (new_fleet == fleet) is not executed


def test_wrong_diagnosis_is_caught_by_the_canary_and_demotes_the_action() -> None:
    fleet, ticket = _incident("inode_exhaustion", (HOST,))
    line = fleet.host(HOST).logs[0]
    claim = _claim(HOST, "crashed_service", line.evidence_id, line.text, service="app")

    new_fleet, report, ladder = _handle(
        ticket,
        fleet,
        factory=_liar_scouts(_final([claim])),
        ladder=initial_ladder(start_level=AUTO),
    )

    assert report.root_cause == "crashed_service"
    assert report.status == "escalated"
    assert "canary rolled back" in report.notes
    assert [result.rolled_back for result in report.results] == [True]
    assert new_fleet == fleet
    assert _entry(ladder, "restart_service").level == APPROVAL
    assert _entry(ladder, "restart_service").demotions == 1


def test_claims_citing_missing_lines_are_rejected_and_nothing_runs() -> None:
    fleet, ticket = _incident("inode_exhaustion", (HOST,))
    claim = _claim(HOST, "inode_exhaustion", f"{HOST}/kernel#999", "no space left on device", mount="/data")

    new_fleet, report, _ = _handle(ticket, fleet, factory=_liar_scouts(_final([claim])))

    assert len(report.rejected) == 3  # one per hypothesis scout
    assert report.findings == ()
    assert report.root_cause is None
    assert report.results == ()
    assert report.status == "escalated"
    assert "no verified root cause" in report.notes
    assert new_fleet == fleet


def test_a_rollback_inside_a_batch_stops_the_rest_of_the_rollout() -> None:
    base = build_fleet(1000, seed=7)
    fra = tuple(host.name for host in base.hosts if host.region == "fra")
    healthy = fra[6]
    affected = fra[:6] + fra[7:13]
    fleet, _ = inject(base, "bad_config_deploy", affected, random.Random(1), NOW)
    ticket = Ticket("T-200", "Elevated errors in fra", "config errors", (healthy,), "fra")
    line = fleet.host(healthy).logs[0]
    liar = StaticLLM(_final([_claim(healthy, "bad_config_deploy", line.evidence_id, line.text)]))
    scripted = ScriptedLLM(seed=7)
    factory = lambda agent_id: liar if agent_id.endswith("/scout-1") else scripted  # noqa: E731

    new_fleet, report, ladder = _handle(
        ticket, fleet, factory=factory, config=SwarmConfig(batch_size=5, batch_growth=1, budget=NO_STOP)
    )

    assert report.status == "partially_resolved"
    assert len(report.results) == 7  # the canary, a batch of 5, then the failing first host of batch 2
    assert [result.rolled_back for result in report.results].count(True) == 1
    assert any(note.startswith("rollback in batch 2") for note in report.notes)
    assert sum(host_health(new_fleet, name) == () for name in affected) == 6  # canary + batch 1
    assert _entry(ladder, "rollback_config").streak == 0


def test_hosts_left_without_a_verified_root_cause_keep_the_ticket_open() -> None:
    fleet, ticket, hosts = _region_incident("bad_config_deploy", "fra", 12)
    line = fleet.host(hosts[0]).logs[0]
    liar = StaticLLM(_final([_claim(hosts[0], "cert_expired", line.evidence_id, line.text)]))
    scripted = ScriptedLLM(seed=7)
    factory = lambda agent_id: liar if agent_id.endswith("/scout-1") else scripted  # noqa: E731

    new_fleet, report, _ = _handle(ticket, fleet, factory=factory)

    assert report.root_cause == "bad_config_deploy"
    assert hosts[0] not in report.hosts
    assert report.status == "partially_resolved"
    assert f"1 of 12 scouted hosts unexplained: {hosts[0]}" in report.notes
    assert host_health(new_fleet, hosts[0]) != ()
    assert sum(host_health(new_fleet, name) == () for name in hosts) == 11


def test_agent_cap_keeps_room_for_the_fixer_and_is_never_called_resolved() -> None:
    fleet, ticket, _ = _region_incident("bad_config_deploy", "ams", 100)
    config = SwarmConfig(budget=BudgetConfig(max_agents=5, stop_file=None))

    _, report, _ = _handle(ticket, fleet, config=config)

    assert report.agents == 5
    assert "agent cap: scouted 4 of 100 hosts (max_agents=5)" in report.notes
    assert report.status == "partially_resolved"
    assert len(report.results) == 4


def test_llm_call_budget_escalates_without_touching_the_fleet() -> None:
    fleet, ticket = _incident("inode_exhaustion", (HOST,))
    config = SwarmConfig(budget=BudgetConfig(max_llm_calls=3, stop_file=None))

    new_fleet, report, _ = _handle(ticket, fleet, config=config)

    assert report.status == "escalated"
    assert any(note.startswith("budget:") for note in report.notes)
    assert report.results == ()
    assert new_fleet == fleet


def test_kill_switch_stops_the_ticket(tmp_path: Path) -> None:
    stop = tmp_path / "STOP"
    stop.write_text("stop\n")
    fleet, ticket = _incident("inode_exhaustion", (HOST,))
    config = SwarmConfig(budget=BudgetConfig(stop_file=str(stop)))

    new_fleet, report, _ = _handle(ticket, fleet, config=config)

    assert report.status == "escalated"
    assert any("kill switch" in note for note in report.notes)
    assert new_fleet == fleet


def test_a_failing_scout_is_noted_and_the_others_carry_on() -> None:
    fleet, ticket = _incident("inode_exhaustion", (HOST,))
    scripted = ScriptedLLM(seed=7)
    factory = lambda agent_id: BrokenLLM() if agent_id.endswith("/scout-1") else scripted  # noqa: E731

    _, report, _ = _handle(ticket, fleet, factory=factory)

    assert report.status == "resolved_with_approval"
    assert any(note.startswith("1 of 3 scouts failed") for note in report.notes)


def test_no_remediation_proposed_escalates() -> None:
    fleet, ticket = _incident("inode_exhaustion", (HOST,))
    line = fleet.host(HOST).logs[0]
    claim = _claim(HOST, "inode_exhaustion", line.evidence_id, line.text, mount="/data")
    scout = StaticLLM(_final([claim]))
    fixer = StaticLLM(json.dumps({"action": "final", "proposals": []}))
    factory = lambda agent_id: fixer if "/fixer" in agent_id else scout  # noqa: E731

    new_fleet, report, _ = _handle(ticket, fleet, factory=factory)

    assert report.status == "escalated"
    assert "no valid remediation proposed" in report.notes
    assert new_fleet == fleet


def test_hosts_the_fixer_skips_keep_the_ticket_open() -> None:
    fleet, ticket, hosts = _region_incident("bad_config_deploy", "fra", 8)
    fixer = RewrittenFixer(lambda proposals: proposals[:3])

    new_fleet, report, _ = _handle(
        ticket, fleet, factory=_with_fixer(fixer), ladder=initial_ladder(start_level=AUTO)
    )

    assert len(report.hosts) == 8
    assert report.status == "partially_resolved"
    assert any(note.startswith("no fix proposed for 5 of 8 affected hosts:") for note in report.notes)
    assert sum(host_health(new_fleet, name) == () for name in hosts) == 3


def test_a_denied_action_next_to_fixed_hosts_is_partially_resolved() -> None:
    fleet, ticket, hosts = _region_incident("bad_config_deploy", "fra", 4)
    fixer = RewrittenFixer(
        lambda proposals: [{**proposals[0], "action": "reimage_host", "params": {}}, *proposals[1:]]
    )

    new_fleet, report, _ = _handle(
        ticket,
        fleet,
        factory=_with_fixer(fixer),
        ladder=initial_ladder(start_level=AUTO),
        approver=NeverApprove(),
    )

    assert report.status == "partially_resolved"
    assert "reimage_host: approval denied (1 host)" in report.notes
    assert sum(host_health(new_fleet, name) == () for name in hosts) == 3


def test_a_crashing_scout_is_noted_and_does_not_sink_the_ticket() -> None:
    fleet, ticket = _incident("inode_exhaustion", (HOST,))
    scripted = ScriptedLLM(seed=7)
    factory = lambda agent_id: CrashingLLM() if agent_id.endswith("/scout-1") else scripted  # noqa: E731
    audit = AuditLog()

    _, report, _ = _handle(ticket, fleet, factory=factory, audit=audit)

    assert report.status == "resolved_with_approval"
    assert any(
        note.startswith("1 of 3 scouts failed") and "crashed: RuntimeError" in note
        for note in report.notes
    )
    assert [event["agent"] for event in _events(audit, "agent_crashed")] == ["T-001/scout-1"]


def test_a_crashing_fixer_escalates_without_touching_the_fleet() -> None:
    fleet, ticket = _incident("inode_exhaustion", (HOST,))

    new_fleet, report, _ = _handle(ticket, fleet, factory=_with_fixer(CrashingLLM()))

    assert report.status == "escalated"
    assert any(note.startswith("fixer failed: crashed: RuntimeError") for note in report.notes)
    assert "no valid remediation proposed" in report.notes
    assert new_fleet == fleet


def test_handle_ticket_never_mutates_its_inputs() -> None:
    fleet, ticket = _incident("mtu_mismatch", (HOST,))
    ladder = initial_ladder()
    before = copy.deepcopy((fleet, ticket, ladder))

    new_fleet, report, new_ladder = _handle(ticket, fleet, ladder=ladder)

    assert (fleet, ticket, ladder) == before
    assert report.status == "resolved_with_approval"
    assert new_fleet != fleet and new_ladder != ladder
    assert host_health(fleet, HOST) != () and host_health(new_fleet, HOST) == ()


def test_large_incidents_get_one_fixer_per_shard_of_hosts() -> None:
    fleet, ticket, hosts = _region_incident("bad_config_deploy", "fra", 60)
    audit = AuditLog()

    new_fleet, report, _ = _handle(ticket, fleet, audit=audit)

    fixers = {event["agent"] for event in _events(audit, "llm_call") if "/fixer" in event["agent"]}
    assert fixers == {"T-100/fixer-1", "T-100/fixer-2", "T-100/fixer-3"}  # 25 + 25 + 10 hosts
    assert report.agents == 60 + 3
    assert report.status == "resolved_with_approval"
    assert all(host_health(new_fleet, name) == () for name in hosts)


def test_a_failing_fixer_shard_leaves_only_its_hosts_open() -> None:
    fleet, ticket, hosts = _region_incident("bad_config_deploy", "fra", 30)
    scripted = ScriptedLLM(seed=7)
    factory = lambda agent_id: BrokenLLM() if agent_id.endswith("/fixer-2") else scripted  # noqa: E731

    new_fleet, report, _ = _handle(ticket, fleet, factory=factory)

    assert report.status == "partially_resolved"
    assert any(note.startswith("1 of 2 fixers failed (first: T-100/fixer-2") for note in report.notes)
    assert any(note.startswith("no fix proposed for 5 of 30 affected hosts") for note in report.notes)
    assert sum(host_health(new_fleet, name) == () for name in hosts) == 25


def test_agent_cap_reserves_one_fixer_per_shard() -> None:
    fleet, ticket, _ = _region_incident("bad_config_deploy", "ams", 100)
    config = SwarmConfig(budget=BudgetConfig(max_agents=54, stop_file=None))

    _, report, _ = _handle(ticket, fleet, config=config)

    assert report.agents == 54  # 51 scouts and 3 fixers (25 + 25 + 1 hosts)
    assert "agent cap: scouted 51 of 100 hosts (max_agents=54)" in report.notes
    assert report.status == "partially_resolved"


class CostlyFixer:
    """A fixer whose one reply costs more tokens than the whole ticket budget."""

    def complete(self, system: str, messages: Sequence[Mapping[str, str]]) -> LLMReply:
        return LLMReply(json.dumps({"action": "final", "proposals": []}), 10**9, 0)


def test_a_fixer_that_breaks_the_budget_escalates_without_touching_the_fleet() -> None:
    fleet, ticket = _incident("inode_exhaustion", (HOST,))

    new_fleet, report, _ = _handle(ticket, fleet, factory=_with_fixer(CostlyFixer()))

    assert report.status == "escalated"
    assert any(note.startswith("budget: token budget exceeded") for note in report.notes)
    assert report.results == ()
    assert new_fleet == fleet


def test_proposals_outside_the_affected_hosts_are_ignored() -> None:
    fleet, ticket, hosts = _region_incident("bad_config_deploy", "fra", 4)
    outsider = next(host.name for host in fleet.hosts if host.region == "ams")
    fixer = RewrittenFixer(
        lambda proposals: [*proposals, proposals[0], {**proposals[0], "host": outsider}]
    )

    new_fleet, report, _ = _handle(ticket, fleet, factory=_with_fixer(fixer))

    assert "2 proposals ignored (duplicate or for a host the fixer was not given)" in report.notes
    assert {result.proposal.host for result in report.results} == set(hosts)
    assert new_fleet.host(outsider) == fleet.host(outsider)
    assert report.status == "resolved_with_approval"


def test_a_tripped_token_cap_stops_queued_scouts_before_they_call_the_model() -> None:
    fleet, ticket, _ = _region_incident("bad_config_deploy", "fra", 100)
    scripted = ScriptedLLM(seed=7)
    slow = LatencyLLM(scripted, 0.3)  # scout-1 is slow, so the lead waits on it while others run
    factory = lambda agent_id: slow if agent_id.endswith("/scout-1") else scripted  # noqa: E731
    audit = AuditLog()
    config = SwarmConfig(parallelism=4, budget=BudgetConfig(max_tokens=20_000, stop_file=None))

    new_fleet, report, _ = _handle(ticket, fleet, factory=factory, config=config, audit=audit)

    assert any(note.startswith("budget: token budget exceeded") for note in report.notes)
    assert report.status == "escalated" and new_fleet == fleet
    # about 17 calls fit under the cap; after it trips, no queued scout may pay for a call
    assert len(_events(audit, "llm_call")) <= 17 + 4 + 2


class StopAfterActions(AuditLog):
    """Creates the kill-switch file once ``after`` actions have run, as a person on call would."""

    def __init__(self, stop: Path, after: int) -> None:
        super().__init__()
        self.stop, self.after, self.actions = stop, after, 0

    def record(self, event: str, **fields: object) -> None:
        super().record(event, **fields)
        if event == "action_result":
            self.actions += 1
            if self.actions == self.after:
                self.stop.write_text("stop", encoding="utf-8")


def test_the_kill_switch_stops_a_batch_before_its_next_action(tmp_path: Path) -> None:
    fleet, ticket, hosts = _region_incident("bad_config_deploy", "fra", 100)
    stop = tmp_path / "STOP"
    audit = StopAfterActions(stop, after=15)  # the canary, a batch of 10, 4 of the 89-host batch
    config = SwarmConfig(budget=BudgetConfig(stop_file=str(stop)))

    new_fleet, report, _ = _handle(ticket, fleet, config=config, audit=audit)

    assert len(report.results) == 15
    assert any(note.startswith("budget: kill switch") for note in report.notes)
    assert report.status == "partially_resolved"
    assert sum(host_health(new_fleet, name) == () for name in hosts) == 15


def test_a_failed_verification_stops_a_large_batch_at_once() -> None:
    base = build_fleet(1000, seed=7)
    fra = tuple(host.name for host in base.hosts if host.region == "fra")
    healthy = fra[20]  # 21st in host order: inside the third wave (hosts 12 to 100)
    affected = fra[:20] + fra[21:100]
    fleet, _ = inject(base, "bad_config_deploy", affected, random.Random(1), NOW)
    ticket = Ticket("T-300", "Elevated errors in fra", "config errors", (healthy,), "fra")
    line = fleet.host(healthy).logs[0]
    liar = StaticLLM(_final([_claim(healthy, "bad_config_deploy", line.evidence_id, line.text)]))
    scripted = ScriptedLLM(seed=7)
    factory = lambda agent_id: liar if agent_id.endswith("/scout-1") else scripted  # noqa: E731

    new_fleet, report, _ = _handle(ticket, fleet, factory=factory)

    assert report.results[-1].proposal.host == healthy
    assert len(report.results) == 21  # the canary, 10, then 10 of the third wave; 79 never ran
    assert [result.rolled_back for result in report.results].count(True) == 1
    assert any(note.startswith("rollback in batch 2") for note in report.notes)
    assert report.status == "partially_resolved"
    assert sum(host_health(new_fleet, name) == () for name in affected) == 20


def test_a_fixer_cannot_propose_for_another_fixers_hosts() -> None:
    fleet, ticket, hosts = _region_incident("bad_config_deploy", "fra", 30)
    target = hosts[-1]  # in the second shard (hosts 26 to 30)

    def poach(proposals: list[dict]) -> list[dict]:
        if all(proposal["host"] != hosts[0] for proposal in proposals):
            return proposals
        return [*proposals, {**proposals[0], "host": target, "action": "reimage_host", "params": {}}]

    _, report, _ = _handle(ticket, fleet, factory=_with_fixer(RewrittenFixer(poach)))

    actions = {result.proposal.host: result.proposal.action for result in report.results}
    assert actions[target] == actions[hosts[0]]  # the second fixer's own proposal, not the poached one
    assert "1 proposal ignored (duplicate or for a host the fixer was not given)" in report.notes
