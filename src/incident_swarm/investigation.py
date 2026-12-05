"""Investigation: scope the incident, fan out read-only scouts, verify their evidence and pick the
root cause (SPEC "orchestrator.py")."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from .agents import AgentRun, run_scout
from .evidence import Rejection, check_findings
from .model import Finding, Fleet, Ticket
from .swarm_base import AgentJob, Context, SwarmConfig, host_list, run_agents
from .tools import run_tool


HYPOTHESIS_FOCUSES = ("storage", "network", "services")
FLEET_FOCUS = "general"
UNKNOWN_KIND = "unknown"
Plan = tuple[tuple[str, str], ...]  # (host, focus) per scout, in plan order


@dataclass(frozen=True)
class Investigation:
    findings: tuple[Finding, ...] = ()
    rejected: tuple[Rejection, ...] = ()
    root_cause: str | None = None
    hosts: tuple[str, ...] = ()
    capped: bool = False
    unexplained: tuple[str, ...] = ()  # scouted hosts without a verified root-cause finding
    notes: tuple[str, ...] = ()


    @property
    def incomplete(self) -> bool:
        """True when part of the scope was never scouted or never explained."""
        return self.capped or bool(self.unexplained)


def investigate(ctx: Context, fleet: Fleet) -> Investigation:
    scope = _scope(ctx.ticket, fleet)
    plan, cap_note = _plan(scope, ctx.config)
    ctx.audit.record("plan", ticket=ctx.ticket.id, scope=len(scope), scouts=len(plan))
    runs = _run_scouts(ctx, fleet, plan)
    claimed = tuple(finding for run in runs for finding in run.findings)
    verified, rejected = check_findings(fleet, claimed)
    for rejection in rejected:
        ctx.audit.record(
            "finding_rejected",
            ticket=ctx.ticket.id,
            host=rejection.finding.host,
            kind=rejection.finding.kind,
            reason=rejection.reason,
        )
    root_cause = _root_cause(verified)
    hosts = _hosts_with(verified, root_cause)
    scouted = tuple(dict.fromkeys(host for host, _ in plan))
    unexplained = tuple(h for h in scouted if h not in hosts) if root_cause is not None else ()
    candidates = (cap_note, _scout_failures(runs), _unexplained_note(unexplained, len(scouted)))
    return Investigation(
        findings=verified,
        rejected=rejected,
        root_cause=root_cause,
        hosts=hosts,
        capped=cap_note is not None,
        unexplained=unexplained,
        notes=tuple(note for note in candidates if note is not None),
    )


def _scope(ticket: Ticket, fleet: Fleet) -> tuple[str, ...]:
    """Hint hosts first, then hosts with error lines in the ticket's region; unknown names dropped."""
    known = frozenset(fleet.names())
    hinted = tuple(name for name in ticket.hint_hosts if name in known)
    return tuple(dict.fromkeys(hinted + _scanned(ticket.region, fleet)))


def _scanned(region: str | None, fleet: Fleet) -> tuple[str, ...]:
    if region is None:
        return ()
    scan = run_tool(fleet, "fleet_health_scan", {"region": region})
    if not scan.get("ok"):
        raise ValueError(f"fleet_health_scan failed for region {region!r}: {scan.get('error')}")
    return tuple(str(row["host"]) for row in scan["result"])


def _plan(scope: Sequence[str], config: SwarmConfig) -> tuple[Plan, str | None]:
    """Scouts per host; capped so that the fixers for the scouted hosts still fit under max_agents."""
    if len(scope) <= config.small_scope:
        count = len(HYPOTHESIS_FOCUSES)
        focuses = tuple(HYPOTHESIS_FOCUSES[i % count] for i in range(config.hypothesis_scouts))
    else:
        focuses = (FLEET_FOCUS,)
    wanted = tuple((host, focus) for host in scope for focus in focuses)
    size = _scouts_that_fit(len(wanted), max(1, len(focuses)), config)
    if size == len(wanted):
        return wanted, None
    plan = wanted[:size]
    scouted = len({host for host, _ in plan})
    note = (
        f"agent cap: scouted {scouted} of {len(scope)} hosts "
        f"(max_agents={config.budget.max_agents})"
    )
    return plan, note


def _scouts_that_fit(wanted: int, per_host: int, config: SwarmConfig) -> int:
    """The most scouts that fit under max_agents together with one fixer per shard of their hosts."""
    limit = config.budget.max_agents
    size = min(wanted, limit)
    while size > 0 and size + _fixers_for(_ceil_div(size, per_host), config) > limit:
        size -= 1
    return size


def _fixers_for(hosts: int, config: SwarmConfig) -> int:
    return _ceil_div(hosts, max(1, config.fixer_shard))


def _ceil_div(numerator: int, denominator: int) -> int:
    return -(-numerator // denominator)


def _run_scouts(ctx: Context, fleet: Fleet, plan: Plan) -> tuple[AgentRun, ...]:
    """Run the planned scouts concurrently and return their runs in plan order."""
    jobs = tuple(
        _scout_job(ctx, fleet, f"{ctx.ticket.id}/scout-{index}", host, focus)
        for index, (host, focus) in enumerate(plan, start=1)
    )
    return run_agents(ctx, jobs)


def _scout_job(ctx: Context, fleet: Fleet, agent_id: str, host: str, focus: str) -> AgentJob:
    ctx.budget.spawn_agent()


    def job() -> AgentRun:
        llm = ctx.llm_factory(agent_id)
        return run_scout(
            agent_id,
            ctx.ticket,
            host,
            focus,
            fleet,
            llm,
            ctx.budget,
            ctx.audit,
            max_steps=ctx.config.max_scout_steps,
        )

    return agent_id, job


def _scout_failures(runs: Sequence[AgentRun]) -> str | None:
    failed = tuple(run for run in runs if run.error is not None)
    if not failed:
        return None
    first = failed[0]
    return f"{len(failed)} of {len(runs)} scouts failed (first: {first.agent_id}: {first.error})"


def _unexplained_note(unexplained: Sequence[str], scouted: int) -> str | None:
    if not unexplained:
        return None
    return f"{len(unexplained)} of {scouted} scouted hosts unexplained: {host_list(unexplained)}"


def _root_cause(findings: Sequence[Finding]) -> str | None:
    """Most common verified kind; a tie goes to the kind seen first; "unknown" never wins."""
    counts = Counter(finding.kind for finding in findings if finding.kind != UNKNOWN_KIND)
    return counts.most_common(1)[0][0] if counts else None


def _hosts_with(findings: Sequence[Finding], kind: str | None) -> tuple[str, ...]:
    if kind is None:
        return ()
    return tuple(dict.fromkeys(finding.host for finding in findings if finding.kind == kind))
