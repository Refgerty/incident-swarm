"""Shared pieces of the per-ticket swarm: statuses, configuration, the ticket context and the
concurrent fan-out of agents that investigation.py and remediation.py both use."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass

from .agents import AgentRun
from .audit import AuditLog
from .budget import BudgetConfig, BudgetExceeded, BudgetTracker
from .llm import LLM
from .model import Ticket
from .policy import Approver


RESOLVED_AUTO = "resolved_auto"
RESOLVED_WITH_APPROVAL = "resolved_with_approval"
AWAITING_APPROVAL = "awaiting_approval"
PARTIALLY_RESOLVED = "partially_resolved"
ESCALATED = "escalated"
HOSTS_IN_NOTES = 5
LLMFactory = Callable[[str], LLM]


@dataclass(frozen=True)
class SwarmConfig:
    """How wide the swarm fans out and how carefully it changes the fleet."""

    hypothesis_scouts: int = 3
    small_scope: int = 3
    parallelism: int = 16
    max_scout_steps: int = 8
    batch_size: int = 10  # the first batch after the canary
    batch_growth: int = 10  # each later batch is this many times larger: 10, 100, 1000, ...
    fixer_shard: int = 25  # affected hosts per fixer; fixers run in parallel
    budget: BudgetConfig = BudgetConfig()


@dataclass(frozen=True)
class Context:
    """What every step of one ticket needs; built once per handle_ticket call."""

    ticket: Ticket
    llm_factory: LLMFactory
    approver: Approver
    config: SwarmConfig
    budget: BudgetTracker
    audit: AuditLog


AgentJob = tuple[str, Callable[[], AgentRun]]


def run_agents(ctx: Context, jobs: Sequence[AgentJob]) -> tuple[AgentRun, ...]:
    """Run agent jobs concurrently, at most ``parallelism`` at once; runs come back in job order."""
    if not jobs:
        return ()
    pool = ThreadPoolExecutor(max_workers=max(1, min(ctx.config.parallelism, len(jobs))))
    try:
        futures = tuple((agent_id, pool.submit(job)) for agent_id, job in jobs)
        return tuple(_finished(ctx, agent_id, future) for agent_id, future in futures)
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


def _finished(ctx: Context, agent_id: str, future: Future[AgentRun]) -> AgentRun:
    """The agent's run; a crash becomes a failed run, a budget stop still ends the ticket."""
    try:
        return future.result()
    except BudgetExceeded:
        raise
    except Exception as exc:  # one broken agent must not sink the ticket; it is audited and noted
        return _crashed(ctx, agent_id, exc)


def _crashed(ctx: Context, agent_id: str, exc: Exception) -> AgentRun:
    error = f"crashed: {type(exc).__name__}: {exc}"
    ctx.audit.record("agent_crashed", ticket=ctx.ticket.id, agent=agent_id, error=error)
    return AgentRun(
        agent_id=agent_id, findings=(), proposals=(), steps=0, llm_calls=0, tokens=0, error=error
    )


def host_list(hosts: Sequence[str]) -> str:
    """The first HOSTS_IN_NOTES names, then how many more there are."""
    shown = ", ".join(hosts[:HOSTS_IN_NOTES])
    hidden = len(hosts) - HOSTS_IN_NOTES
    return f"{shown}, ... (+{hidden} more)" if hidden > 0 else shown


def counted(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"
