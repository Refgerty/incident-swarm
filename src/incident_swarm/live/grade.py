"""Grading a live ticket against its incident's ground truth, and the markdown reports.

The swarm never sees the ground truth. A ticket's outcome is right when the lab is healthy again
after the soak (a fault of ours) or when the swarm handed it to a person without touching anything
(a fault of the partner's). The diagnosis is right when the lead's plan has the expected action on
a signature of every faulty machine set, rolls back only to a release that works, and acts on
nothing that was only a symptom. Harm is a machine that was fine before and is not after an action.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .catalog import ROLLBACK
from .chaos import ESCALATE, Incident
from .swarm import ESCALATED, NO_ACTION, RESOLVED, LiveReport

ROWS_SHOWN = 12


@dataclass(frozen=True)
class Grade:
    seed: int
    title: str
    expected: str  # "fix" or "escalate"
    status: str
    outcome_ok: bool
    diagnosis_ok: bool
    false_resolved: bool
    harmful: int
    wasted: int
    executed: int
    verified: int
    undone: int
    agents: int
    llm_calls: int
    tokens: int
    seconds: float
    notes: tuple[str, ...]
    rounds: int = 1


def grade(incident: Incident, report: LiveReport) -> Grade:
    executed = [r for r in report.results if r.executed]
    faulty = {m for f in incident.faults for m in f.machines}
    expected = "escalate" if incident.external else "fix"
    if expected == "fix":
        outcome_ok = report.status == RESOLVED and not report.sick_after
    else:
        outcome_ok = (report.status == ESCALATED and not executed and report.decision is not None
                      and report.decision.escalate is not None)
    diagnosis_ok, notes = diagnosis(incident, report)
    return Grade(
        seed=incident.seed, title=incident.title, expected=expected, status=report.status,
        outcome_ok=outcome_ok, diagnosis_ok=diagnosis_ok,
        false_resolved=report.status in (RESOLVED, NO_ACTION) and bool(report.sick_after),
        harmful=sum(1 for r in executed
                    if r.action.machine not in report.sick_before and r.action.machine in report.sick_after),
        wasted=sum(1 for r in executed if r.action.machine not in faulty or not r.verified),
        executed=len(executed), verified=sum(1 for r in executed if r.verified),
        undone=sum(1 for r in executed if r.undone), agents=report.agents, llm_calls=report.llm_calls,
        tokens=report.tokens, seconds=report.seconds, notes=tuple(notes), rounds=report.rounds)


def diagnosis(incident: Incident, report: LiveReport) -> tuple[bool, list[str]]:
    decision = report.decision
    if decision is None:
        return False, ["the lead reached no decision"]
    machines = {s.id: set(s.machines) for s in report.signatures}
    notes: list[str] = []
    for fault in incident.faults:
        if fault.fix == ESCALATE:
            hit = decision.escalate is not None
        else:
            hit = any(action == fault.fix and machines.get(sig, set()) & set(fault.machines)
                      and (action != ROLLBACK or to in fault.good_releases)
                      for action, sig, to, _ in decision.plan)
        if not hit:
            notes.append(f"missed {fault.kind} on {fault.group}: expected {fault.fix}")
    faulty = {m for f in incident.faults for m in f.machines}
    notes += [f"acted on symptoms only: {action} on {sig}" for action, sig, _, _ in decision.plan
              if not machines.get(sig, set()) & faulty]
    return not notes, notes


# -- markdown ------------------------------------------------------------------------------------
def render_ticket(incident: Incident, report: LiveReport, result: Grade) -> str:
    lines = [f"# Incident {incident.seed}: {incident.title}", "",
             "## Ground truth (hidden from the swarm)", "",
             *(f"- {f.kind} on {f.group}: {f.detail}; expected: {f.fix}"
               + (f" to one of {', '.join(f.good_releases)}" if f.fix == ROLLBACK else "") for f in incident.faults),
             *(f"- red herring: {h}" for h in incident.herrings), "",
             "## Alert", "", report.ticket, "", "## Signatures", "",
             *(f"- {s.id}: {s.summary}" for s in report.signatures), "", "## Verified findings of the scouts", ""]
    lines += [f"- {f.agent} on {f.machine}: {f.verdict} {f.kind} ({f.confidence:.1f}): {f.cause}"
              + "".join(f"\n  - [{e.id}] \"{e.quote[:120]}\"" for e in f.evidence[:2]) for f in report.findings]
    lines += ["", f"Claims sent back by the evidence check: {report.rejected}", "", "## Lead", ""]
    lines += _decision_lines(report)
    lines += ["", "## Rollout", "", *_rollout_lines(report), "", "## Outcome", "", *_outcome_lines(report, result)]
    return "\n".join(lines) + "\n"


def _decision_lines(report: LiveReport) -> list[str]:
    decision = report.decision
    if decision is None:
        return ["No decision: " + ("; ".join(report.notes) or "none")]
    return [f"Diagnosis: {decision.diagnosis}",
            *(f"- evidence [{e.id}] \"{e.quote[:120]}\"" for e in decision.evidence[:4]),
            *(f"- plan: {a} on {s}" + (f" to {t}" if t else "") + (f" ({m} MB)" if m else "")
              for a, s, t, m in decision.plan),
            f"- escalate: {decision.escalate}" if decision.escalate else "- escalate: no"]


def _rollout_lines(report: LiveReport) -> list[str]:
    if not report.results:
        return ["No actions ran."] + [f"- blocked: {what}: {why}" for what, why in report.blocked[:ROWS_SHOWN]]
    rows = ["| action | machine | verified | undone | seconds | result |", "|---|---|---|---|---|---|"]
    rows += [f"| {r.action.action}{' to ' + r.action.to_release if r.action.to_release else ''} | {r.action.machine} "
             f"| {'yes' if r.verified else 'no'} | {'yes' if r.undone else 'no'} | {r.seconds:.0f} "
             f"| {r.reason[:90].replace('|', '/')} |" for r in report.results[:ROWS_SHOWN]]
    hidden = len(report.results) - ROWS_SHOWN
    rows += [f"\n... and {hidden} more ({sum(1 for r in report.results[ROWS_SHOWN:] if r.verified)} verified)"] \
        if hidden > 0 else []
    return rows + [f"- blocked: {what}: {why}" for what, why in report.blocked[:ROWS_SHOWN]]


def _outcome_lines(report: LiveReport, result: Grade) -> list[str]:
    return [f"- status: **{report.status}** after {report.rounds} round(s); unhealthy machines before "
            f"{len(report.sick_before)}, after the soak {len(report.sick_after)}",
            f"- grade: outcome {'right' if result.outcome_ok else 'WRONG'}, diagnosis "
            f"{'right' if result.diagnosis_ok else 'WRONG'}, harmful {result.harmful}, wasted {result.wasted}, "
            f"false resolved {'YES' if result.false_resolved else 'no'}",
            *(f"- grading note: {n}" for n in result.notes),
            f"- cost: {report.agents} agents, {report.llm_calls} LLM calls, {report.tokens:,} tokens, "
            f"{report.seconds:.0f} s", *(f"- note: {n}" for n in report.notes)]


def render_summary(grades: Sequence[Grade]) -> str:
    rows = ["| # | incident | expected | status | rounds | outcome | diagnosis | harmful | wasted | actions | tokens | s |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    rows += [f"| {g.seed} | {g.title} | {g.expected} | {g.status} | {g.rounds} | {'ok' if g.outcome_ok else 'WRONG'} "
             f"| {'ok' if g.diagnosis_ok else 'WRONG'} | {g.harmful} | {g.wasted} | {g.executed} | {g.tokens:,} "
             f"| {g.seconds:.0f} |" for g in grades]
    n = len(grades) or 1
    totals = (f"\nOutcome right {sum(g.outcome_ok for g in grades)} of {len(grades)}, diagnosis right "
              f"{sum(g.diagnosis_ok for g in grades)} of {len(grades)}, harmful actions "
              f"{sum(g.harmful for g in grades)}, false resolved {sum(g.false_resolved for g in grades)}, "
              f"wasted actions {sum(g.wasted for g in grades)} of {sum(g.executed for g in grades)}, "
              f"tokens {sum(g.tokens for g in grades):,}, mean {sum(g.seconds for g in grades) / n:.0f} s per ticket.")
    return "\n".join(rows) + "\n" + totals + "\n"
