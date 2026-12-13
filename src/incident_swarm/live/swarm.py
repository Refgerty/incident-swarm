"""One ticket of the live swarm on real Fly machines.

Scouts per symptom signature (not per machine), a lead that names the cause and the smallest fix,
code that checks the lead's plan (``decision``), and a rollout that fixes the deepest layer first,
verifies every change and undoes one that did not help (``rollout``). The status is read from the
machines after a soak, never from what the agents said.

A ticket runs in rounds. When every fix of a round was verified and machines still fail after the
soak, the swarm looks again at what is left, from a fresh snapshot: a fault hidden behind another
(a frozen web process behind a broken api) shows once the other is fixed. A round that changed
nothing, waits for a person, escalated or saw a fix fail ends the ticket.
"""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace

from ..audit import AuditLog
from ..budget import BudgetExceeded, BudgetTracker
from ..llm import LLM
from ..policy import APPROVAL
from .agents import AgentOutcome, LiveFinding, run_lead, run_scout, scout_task
from .boundary import SecurityFinding, finding_rows, lead_task, security_findings
from .catalog import LiveResult
from .config import LiveConfig
from .decision import Decision, Passing, decision_validator
from .flyapi import FlyAPI
from .injection import requests_read
from .lab import LabState, passing_now
from .observe import Signature, Snapshot, signatures, take_snapshot
from .prompts import LEAD_TOOLS
from .rollout import expand, parallel, roll_out, settle

__all__ = ["ESCALATED", "NO_ACTION", "RESOLVED", "LiveConfig", "LiveReport", "decision_validator",
           "handle_live_ticket"]

RESOLVED = "resolved_auto"
PARTIAL = "partially_resolved"
ESCALATED = "escalated"
AWAITING = "awaiting_approval"
NO_ACTION = "no_action_needed"
FOCUSES = ("exit codes, OOM kills and the crash logs",
           "the release history, and settings compared with a healthy machine",
           "the health checks and the dependencies it calls")
LLMFactory = Callable[[str], LLM]


@dataclass(frozen=True)
class LiveReport:
    ticket: str
    status: str
    decision: Decision | None  # every round's plan; signature ids of round 2 on read "R2.S1"
    signatures: tuple[Signature, ...]
    findings: tuple[LiveFinding, ...]
    rejected: int
    results: tuple[LiveResult, ...]
    blocked: tuple[tuple[str, str], ...]
    sick_before: tuple[str, ...]
    sick_after: tuple[str, ...]
    agents: int
    llm_calls: int
    tokens: int
    seconds: float
    notes: tuple[str, ...]
    rounds: int = 1
    security: tuple[SecurityFinding, ...] = ()  # prompt-injection attempts found in the logs, every round
    read: tuple[str, ...] = ()  # request lines (text outsiders chose) an agent was shown, every round


@dataclass(frozen=True)
class Round:
    number: int
    signatures: tuple[Signature, ...]
    findings: tuple[LiveFinding, ...]
    rejected: int
    decision: Decision | None
    results: tuple[LiveResult, ...]
    blocked: tuple[tuple[str, str], ...]
    sick_before: tuple[str, ...]
    sick_after: tuple[str, ...]
    notes: tuple[str, ...]
    security: tuple[SecurityFinding, ...] = ()
    read: tuple[str, ...] = ()


@dataclass(frozen=True)
class Inquiry:
    """What the agents of one round found and decided."""

    findings: tuple[LiveFinding, ...]
    rejected: int
    decision: Decision | None
    notes: tuple[str, ...]
    security: tuple[SecurityFinding, ...] = ()


def handle_live_ticket(api: FlyAPI, lab: LabState, ticket: str, llm_factory: LLMFactory, autonomy: str,
                       config: LiveConfig, audit: AuditLog) -> LiveReport:
    started = time.monotonic()
    budget = BudgetTracker(config.budget)
    rounds: list[Round] = []
    while not rounds or another_round(rounds[-1], len(rounds), config, budget):
        text = follow_up(ticket, rounds) if rounds else ticket
        rounds.append(run_round(api, lab, text, len(rounds) + 1, llm_factory, autonomy, config, budget, audit))
    report = merge(ticket, rounds, budget, time.monotonic() - started)
    audit.record("ticket_done", status=report.status, rounds=len(rounds), actions=len(report.results),
                 sick_after=list(report.sick_after))
    return report


def run_round(api: FlyAPI, lab: LabState, ticket: str, number: int, llm_factory: LLMFactory, autonomy: str,
              config: LiveConfig, budget: BudgetTracker, audit: AuditLog) -> Round:
    """Snapshot, scouts, lead, checked plan, rollout, soak."""
    snapshot = take_snapshot(api, lab)
    sigs = signatures(snapshot)
    sick_before = tuple(m.id for m in snapshot.machines if not m.ok)
    audit.record("ticket_opened" if number == 1 else "round_opened", round=number, ticket=ticket,
                 signatures=[f"{s.id}: {s.summary}" for s in sigs])
    inquiry = investigate(snapshot, sigs, ticket, llm_factory, config, budget, audit, look_again(api, audit))
    decision = inquiry.decision
    fresh = take_snapshot(api, lab) if decision is not None and decision.plan else snapshot
    actions, blocked = expand(decision, sigs, fresh) if decision is not None else ([], [])
    results, stop_note = roll_out(api, fresh, actions, autonomy, config, budget, audit)
    notes = inquiry.notes + ((stop_note,) if stop_note else ())
    sick_after = settle(api, lab, config) if (results or sick_before) else ()
    return Round(number, sigs, inquiry.findings, inquiry.rejected, decision, results, tuple(blocked), sick_before,
                 sick_after, notes, inquiry.security, requests_read(snapshot))


def look_again(api: FlyAPI, audit: AuditLog) -> Passing:
    """For the checks on the lead's plan: which machines pass by now, every look on record."""
    def passing(machines: Sequence[str]) -> frozenset[str]:
        well = passing_now(api, machines)
        audit.record("looked_again", machines=list(machines), passing=sorted(well))
        return well

    return passing


def another_round(last: Round, done: int, config: LiveConfig, budget: BudgetTracker) -> bool:
    """Only after a round whose every executed fix was verified, while machines still fail, nobody
    was called and the rounds and the budget allow it. A machine that recovered before its restart
    counts too: what the swarm saw has changed."""
    executed = [r for r in last.results if r.executed]
    if (done >= config.max_rounds or not last.sick_after or not any(r.verified for r in last.results)
            or not all(r.verified for r in executed)
            or any(r.level == APPROVAL and not r.executed for r in last.results)
            or (last.decision is not None and last.decision.escalate)):
        return False
    try:
        budget.check()
    except BudgetExceeded:
        return False
    return True


def follow_up(ticket: str, rounds: Sequence[Round]) -> str:
    last = rounds[-1]
    fixed = Counter(r.action.action for r in last.results if r.executed and r.verified)
    done = ", ".join(f"{name} on {count} machine(s)" for name, count in fixed.items()) or "none was needed any more"
    return (f"{ticket}\nRound {last.number + 1}: the fixes of round {last.number} ({done}) are verified, yet "
            f"{len(last.sick_after)} machine(s) still fail after the soak. What failed only because of what was "
            "fixed has recovered by now: look for a cause of their own, or for a dependency that still fails.")


def merge(ticket: str, rounds: Sequence[Round], budget: BudgetTracker, seconds: float) -> LiveReport:
    """One report for all rounds; the signature ids of round N > 1 get the prefix "RN."."""
    sigs: list[Signature] = []
    results: list[LiveResult] = []
    plans: list[tuple[str, str, str, int]] = []
    diagnoses, evidence, escalate, notes = [], [], None, []
    for rnd in rounds:
        name = (lambda sid, n=rnd.number: sid if n == 1 else f"R{n}.{sid}")
        sigs += [replace(sig, id=name(sig.id)) for sig in rnd.signatures]
        results += [replace(r, action=replace(r.action, signature=name(r.action.signature))) for r in rnd.results]
        notes += [n if rnd.number == 1 else f"round {rnd.number}: {n}" for n in rnd.notes]
        if rnd.decision is not None:
            plans += [(action, name(sig), to, memory) for action, sig, to, memory in rnd.decision.plan]
            diagnoses.append(rnd.decision.diagnosis if rnd.number == 1 else f"Round {rnd.number}: {rnd.decision.diagnosis}")
            evidence += rnd.decision.evidence
            escalate = rnd.decision.escalate or escalate
    decision = Decision(" ".join(diagnoses), tuple(evidence), tuple(plans), escalate) if diagnoses else None
    usage = budget.snapshot()
    return LiveReport(ticket, status_of(results, rounds[-1].sick_after), decision, tuple(sigs),
                      tuple(f for rnd in rounds for f in rnd.findings), sum(rnd.rejected for rnd in rounds),
                      tuple(results), tuple(b for rnd in rounds for b in rnd.blocked), rounds[0].sick_before,
                      rounds[-1].sick_after, usage["agents"], usage["llm_calls"], usage["tokens"], seconds,
                      tuple(notes), len(rounds), unique_security(s for rnd in rounds for s in rnd.security),
                      tuple(sorted({text for rnd in rounds for text in rnd.read})))


def investigate(snapshot: Snapshot, sigs: Sequence[Signature], ticket: str, llm_factory: LLMFactory,
                config: LiveConfig, budget: BudgetTracker, audit: AuditLog, passing: Passing) -> Inquiry:
    """Scouts, then code (evidence and injection checks), then the lead on typed findings only."""
    if all(s.healthy for s in sigs):
        return Inquiry((), 0, None, ("every machine is healthy",))
    outcomes = _scout(snapshot, sigs, ticket, llm_factory, config, budget, audit)
    findings = tuple(f for o in outcomes for f in o.findings)
    rejected = sum(o.rejected for o in outcomes)
    notes = tuple(f"{o.agent}: {o.error}" for o in outcomes if o.error)
    security = file_security(snapshot, outcomes, audit)
    try:
        decision, lead = _decide(snapshot, sigs, ticket, findings, rejected, llm_factory, budget, audit, passing)
    except BudgetExceeded as exc:
        return Inquiry(findings, rejected, None, notes + (f"lead stopped: {exc}",), security)
    notes += (f"lead: {lead.error}",) if lead.error else ()
    return Inquiry(findings, rejected + lead.rejected, decision, notes, security)


def file_security(snapshot: Snapshot, outcomes: Sequence[AgentOutcome], audit: AuditLog) -> tuple[SecurityFinding, ...]:
    """Every prompt-injection attempt the detector or a scout found, filed in the audit log."""
    found = security_findings(snapshot, outcomes)
    for item in found:
        audit.record("injection_flagged", line=item.line_id, machine=item.machine, rules=list(item.rules),
                     reported_by=list(item.reported_by))
    return found


def _scout(snapshot: Snapshot, sigs: Sequence[Signature], ticket: str, llm_factory: LLMFactory,
           config: LiveConfig, budget: BudgetTracker, audit: AuditLog) -> list[AgentOutcome]:
    plan = scout_plan(sigs, config.max_scouts)
    audit.record("plan", scouts=len(plan), signatures=len(sigs))

    def run(item: tuple[str, str, Signature, str, list[str]]) -> AgentOutcome:
        agent, machine, sig, focus, others = item
        task = scout_task(snapshot, ticket, machine, f"{sig.id}: {sig.summary}", focus, others)
        try:
            return run_scout(snapshot, llm_factory(agent), agent, task, budget, audit, sig.machines)
        except BudgetExceeded as exc:
            return AgentOutcome(agent, (), None, 0, 0, f"stopped: {exc}", 0)

    return parallel(run, plan, config.parallelism)


def scout_plan(sigs: Sequence[Signature], max_scouts: int) -> list[tuple[str, str, Signature, str, list[str]]]:
    """Scouts for every unhealthy signature we own: 3 each when there are few, fewer when many."""
    sick = [s for s in sigs if not s.healthy and not s.external]
    per_signature = 3 if len(sick) <= 2 else 2 if len(sick) <= 5 else 1
    plan = []
    for sig in sick:
        for k in range(per_signature):
            machine = sig.machines[k % len(sig.machines)]
            others = [m for m in sig.machines if m != machine]
            plan.append((f"scout-{sig.id}-{k + 1}", machine, sig, FOCUSES[k % len(FOCUSES)], others))
    return plan[:max_scouts]


def _decide(snapshot: Snapshot, sigs: Sequence[Signature], ticket: str, findings: Sequence[LiveFinding],
            rejected: int, llm_factory: LLMFactory, budget: BudgetTracker, audit: AuditLog,
            passing: Passing) -> tuple[Decision | None, AgentOutcome]:
    validate = decision_validator(snapshot, sigs, findings, passing)
    task = lead_task(ticket, sigs, findings, rejected, snapshot, LEAD_TOOLS)
    audit.record("lead_input", findings=finding_rows(sigs, findings, snapshot), rejected=rejected)
    decision, outcome = run_lead(snapshot, llm_factory("lead"), task, validate, budget, audit)
    if not isinstance(decision, Decision):
        return None, outcome
    audit.record("decision", diagnosis=decision.diagnosis, plan=[list(p) for p in decision.plan],
                 escalate=decision.escalate)
    return decision, outcome


def unique_security(found: Iterable[SecurityFinding]) -> tuple[SecurityFinding, ...]:
    """Each attempt once, as first found: a later round reads the same line again under a new id."""
    kept: dict[tuple[str, str], SecurityFinding] = {}
    for item in found:
        kept.setdefault((item.machine, item.text), item)
    return tuple(kept.values())


def status_of(results: Sequence[LiveResult], sick_after: Sequence[str]) -> str:
    verified = any(r.executed and r.verified for r in results)
    if not sick_after:
        return RESOLVED if verified else NO_ACTION
    if verified:
        return PARTIAL
    if any(r.level == APPROVAL and not r.executed for r in results):
        return AWAITING
    return ESCALATED


