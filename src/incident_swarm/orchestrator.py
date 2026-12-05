"""Per-ticket lead: scope the incident, fan out read-only scouts, verify their evidence, then
remediate through a canary and batches with verify, rollback and the autonomy ladder
(SPEC "orchestrator.py").

The steps live in investigation.py, remediation.py and rollout.py, the shared pieces in
swarm_base.py. ``handle_ticket`` never mutates its inputs: fleets and ladders are immutable values,
and the new ones are returned together with the report.
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass

from .audit import AuditLog
from .budget import BudgetExceeded, BudgetTracker
from .evidence import Rejection
from .investigation import Investigation, investigate
from .model import ActionResult, Finding, Fleet, Ticket
from .policy import Approver, Ladder
from .remediation import remediate
from .rollout import Remediation
from .swarm_base import (
    AWAITING_APPROVAL,
    ESCALATED,
    PARTIALLY_RESOLVED,
    RESOLVED_AUTO,
    RESOLVED_WITH_APPROVAL,
    Context,
    LLMFactory,
    SwarmConfig,
)

__all__ = [
    "AWAITING_APPROVAL",
    "ESCALATED",
    "PARTIALLY_RESOLVED",
    "RESOLVED_AUTO",
    "RESOLVED_WITH_APPROVAL",
    "SwarmConfig",
    "TicketReport",
    "handle_ticket",
]


@dataclass(frozen=True)
class TicketReport:
    """What one ticket produced: outcome, evidence, actions, cost and notes."""

    ticket: Ticket
    status: str
    root_cause: str | None
    hosts: tuple[str, ...]
    findings: tuple[Finding, ...]
    rejected: tuple[Rejection, ...]
    results: tuple[ActionResult, ...]
    agents: int
    llm_calls: int
    tokens: int
    seconds: float
    notes: tuple[str, ...]


def handle_ticket(
    ticket: Ticket,
    fleet: Fleet,
    llm_factory: LLMFactory,
    ladder: Ladder,
    approver: Approver,
    config: SwarmConfig,
    audit: AuditLog,
) -> tuple[Fleet, TicketReport, Ladder]:
    """Investigate and remediate one ticket; return the new fleet, the report and the new ladder."""
    started = time.monotonic()
    ctx = Context(ticket, llm_factory, approver, config, BudgetTracker(config.budget), audit)
    try:
        investigation = investigate(ctx, fleet)
    except BudgetExceeded as exc:
        investigation = Investigation(notes=(f"budget: {exc.reason}",))
        remediation = Remediation(fleet, ladder, ESCALATED)
    else:
        remediation = remediate(ctx, fleet, ladder, investigation)
    report = _report(ticket, investigation, remediation, ctx.budget.snapshot(), started)
    audit.record(
        "ticket_done",
        ticket=ticket.id,
        status=report.status,
        agents=report.agents,
        llm_calls=report.llm_calls,
        tokens=report.tokens,
    )
    return remediation.fleet, report, remediation.ladder


def _report(
    ticket: Ticket,
    investigation: Investigation,
    remediation: Remediation,
    usage: Mapping[str, float],
    started: float,
) -> TicketReport:
    return TicketReport(
        ticket=ticket,
        status=remediation.status,
        root_cause=investigation.root_cause,
        hosts=investigation.hosts,
        findings=investigation.findings,
        rejected=investigation.rejected,
        results=remediation.results,
        agents=int(usage["agents"]),
        llm_calls=int(usage["llm_calls"]),
        tokens=int(usage["tokens"]),
        seconds=time.monotonic() - started,
        notes=investigation.notes + remediation.notes,
    )
