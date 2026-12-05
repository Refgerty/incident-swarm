"""Remediation: fixers turn the verified findings into one proposal per affected host, then the
rollout runs them (SPEC "orchestrator.py")."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from .agents import AgentRun, run_fixer
from .budget import BudgetExceeded
from .investigation import Investigation
from .model import ActionProposal, Finding, Fleet
from .policy import Ladder
from .rollout import Remediation, execute_plan
from .swarm_base import ESCALATED, AgentJob, Context, counted, host_list, run_agents


def remediate(
    ctx: Context, fleet: Fleet, ladder: Ladder, investigation: Investigation
) -> Remediation:
    if investigation.root_cause is None:
        return Remediation(fleet, ladder, ESCALATED, notes=("no verified root cause",))
    try:
        proposals, fixer_notes = _propose(ctx, fleet, investigation)
    except BudgetExceeded as exc:
        return Remediation(fleet, ladder, ESCALATED, notes=(f"budget: {exc.reason}",))
    if not proposals:
        notes = ("no valid remediation proposed",) + fixer_notes
        return Remediation(fleet, ladder, ESCALATED, notes=notes)
    skipped = _skipped_hosts(investigation.hosts, proposals)
    notes = fixer_notes + _skipped_note(skipped, len(investigation.hosts))
    incomplete = investigation.incomplete or bool(skipped)
    remediation = execute_plan(ctx, fleet, ladder, proposals, incomplete)
    return replace(remediation, notes=notes + remediation.notes)


def _skipped_hosts(hosts: Sequence[str], proposals: Sequence[ActionProposal]) -> tuple[str, ...]:
    """Affected hosts the fixer proposed nothing for: they stay open for a person."""
    proposed = frozenset(proposal.host for proposal in proposals)
    return tuple(host for host in hosts if host not in proposed)


def _skipped_note(skipped: Sequence[str], affected: int) -> tuple[str, ...]:
    if not skipped:
        return ()
    return (f"no fix proposed for {len(skipped)} of {affected} affected hosts: {host_list(skipped)}",)


def _propose(
    ctx: Context, fleet: Fleet, investigation: Investigation
) -> tuple[tuple[ActionProposal, ...], tuple[str, ...]]:
    """Fixers for the root cause, one per shard of hosts, run in parallel; keep one proposal per
    affected host, sorted by host. A failed shard leaves only its own hosts without a fix."""
    findings = _best_finding_per_host(investigation.findings, investigation.root_cause)
    shards = _shards(findings, ctx.config.fixer_shard)
    jobs = tuple(
        _fixer_job(ctx, fleet, f"{ctx.ticket.id}/fixer-{index}", shard)
        for index, shard in enumerate(shards, start=1)
    )
    runs = run_agents(ctx, jobs)
    own = tuple(
        proposal
        for shard, run in zip(shards, runs, strict=True)
        for proposal in _own_proposals(shard, run)
    )
    proposals = _one_per_host(own, frozenset(investigation.hosts))
    notes = _fixer_failures(runs)
    ignored = sum(len(run.proposals) for run in runs) - len(proposals)
    if ignored:
        note = f"{counted(ignored, 'proposal')} ignored (duplicate or for a host the fixer was not given)"
        notes += (note,)
    return proposals, notes


def _own_proposals(shard: Sequence[Finding], run: AgentRun) -> tuple[ActionProposal, ...]:
    """A fixer may only propose for the hosts it was given, never for another shard's hosts."""
    hosts = frozenset(finding.host for finding in shard)
    return tuple(proposal for proposal in run.proposals if proposal.host in hosts)


def _shards(findings: Sequence[Finding], size: int) -> tuple[tuple[Finding, ...], ...]:
    """Findings sorted by host, cut into shards of at most ``size`` hosts."""
    ordered = tuple(sorted(findings, key=lambda finding: finding.host))
    step = max(1, size)
    return tuple(ordered[start : start + step] for start in range(0, len(ordered), step))


def _fixer_job(
    ctx: Context, fleet: Fleet, agent_id: str, findings: Sequence[Finding]
) -> AgentJob:
    ctx.budget.spawn_agent()


    def job() -> AgentRun:
        llm = ctx.llm_factory(agent_id)
        return run_fixer(agent_id, ctx.ticket, findings, fleet, llm, ctx.budget, ctx.audit)

    return agent_id, job


def _fixer_failures(runs: Sequence[AgentRun]) -> tuple[str, ...]:
    failed = tuple(run for run in runs if run.error is not None)
    if not failed:
        return ()
    if len(runs) == 1:
        return (f"fixer failed: {failed[0].error}",)
    first = failed[0]
    return (f"{len(failed)} of {len(runs)} fixers failed (first: {first.agent_id}: {first.error})",)


def _best_finding_per_host(findings: Sequence[Finding], kind: str | None) -> tuple[Finding, ...]:
    """Per host, the finding of ``kind`` with the most details, then the highest confidence."""
    best: dict[str, Finding] = {}
    for finding in findings:
        current = best.get(finding.host)
        if finding.kind == kind and (current is None or _rank(finding) > _rank(current)):
            best[finding.host] = finding
    return tuple(best.values())


def _rank(finding: Finding) -> tuple[int, float]:
    return (len(finding.details), finding.confidence)


def _one_per_host(
    proposals: Sequence[ActionProposal], hosts: frozenset[str]
) -> tuple[ActionProposal, ...]:
    chosen: dict[str, ActionProposal] = {}
    for proposal in proposals:
        if proposal.host in hosts and proposal.host not in chosen:
            chosen[proposal.host] = proposal
    return tuple(sorted(chosen.values(), key=lambda proposal: proposal.host))
