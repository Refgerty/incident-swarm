"""Rollout: approvals, a canary, growing batches with verify and rollback, the ladder update and
the ticket status (SPEC "orchestrator.py")."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass

from .actions import execute
from .budget import BudgetExceeded
from .fleet import host_health
from .model import ActionProposal, ActionResult, Fleet
from .policy import APPROVAL, AUTO, Ladder, decide
from .swarm_base import (
    AWAITING_APPROVAL,
    ESCALATED,
    PARTIALLY_RESOLVED,
    RESOLVED_AUTO,
    RESOLVED_WITH_APPROVAL,
    Context,
    counted,
)


@dataclass(frozen=True)
class Remediation:
    fleet: Fleet
    ladder: Ladder
    status: str
    results: tuple[ActionResult, ...] = ()
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Rollout:
    fleet: Fleet
    results: tuple[ActionResult, ...] = ()
    stop_note: str | None = None
    canary_failed: bool = False


def execute_plan(
    ctx: Context,
    fleet: Fleet,
    ladder: Ladder,
    proposals: tuple[ActionProposal, ...],
    incomplete: bool,
) -> Remediation:
    """Ask for approvals, roll out canary then batches, update the ladder, pick the status."""
    levels = {action: decide(ladder, action) for action in dict.fromkeys(p.action for p in proposals)}
    approvals = _ask_approvals(ctx, proposals, levels)
    allowed = tuple(_allowed(levels[p.action], approvals.get(p.action)) for p in proposals)
    runnable = tuple(p for p, ok in zip(proposals, allowed) if ok)
    held = tuple(p for p, ok in zip(proposals, allowed) if not ok)
    blocked = _blocked_results(ctx, fleet, held, levels, approvals)
    rollout = _roll_out(ctx, fleet, runnable, levels, approvals)
    stop_notes = () if rollout.stop_note is None else (rollout.stop_note,)
    unhealthy = _still_unhealthy(rollout.fleet, rollout.results)
    return Remediation(
        fleet=rollout.fleet,
        ladder=_record(ladder, rollout.results),
        status=_status(rollout, blocked, incomplete, bool(unhealthy)),
        results=rollout.results + blocked,
        notes=stop_notes
        + _blocked_notes(blocked)
        + _followup_notes(rollout.results)
        + _unhealthy_notes(unhealthy),
    )


def _ask_approvals(
    ctx: Context, proposals: Sequence[ActionProposal], levels: Mapping[str, str]
) -> dict[str, bool | None]:
    """Ask once per action that needs approval, showing the action's first proposal.

    ``None`` records that the person has not answered yet.
    """
    answers: dict[str, bool | None] = {}
    for proposal in proposals:
        if levels[proposal.action] != APPROVAL or proposal.action in answers:
            continue
        answer = ctx.approver.decide(proposal)
        answers[proposal.action] = None if answer is None else bool(answer)
        ctx.audit.record(
            "approval",
            ticket=ctx.ticket.id,
            action=proposal.action,
            host=proposal.host,
            approved=answers[proposal.action],
        )
    return answers


def _allowed(level: str, approved: bool | None) -> bool:
    return level == AUTO or (level == APPROVAL and approved is True)


def _blocked_results(
    ctx: Context,
    fleet: Fleet,
    held: Sequence[ActionProposal],
    levels: Mapping[str, str],
    approvals: Mapping[str, bool | None],
) -> tuple[ActionResult, ...]:
    """Results for proposals that policy or a human held back; nothing is executed."""
    results = tuple(
        execute(fleet, proposal, levels[proposal.action], approvals.get(proposal.action))[1]
        for proposal in held
    )
    for result in results:
        ctx.audit.record(
            "action_blocked",
            ticket=ctx.ticket.id,
            action=result.proposal.action,
            host=result.proposal.host,
            level=result.level,
            reason=result.reason,
        )
    return results


def _roll_out(
    ctx: Context,
    fleet: Fleet,
    runnable: tuple[ActionProposal, ...],
    levels: Mapping[str, str],
    approvals: Mapping[str, bool | None],
) -> _Rollout:
    """Canary first, then growing batches. The first failed verification stops the rollout at
    once, even inside a batch; the budget and the kill switch are checked before every action."""
    results: tuple[ActionResult, ...] = ()
    waves = _waves(runnable, ctx.config.batch_size, ctx.config.batch_growth)
    for index, wave in enumerate(waves):
        stop = _budget_stop(ctx)
        if stop is not None:
            return _Rollout(fleet, results, stop_note=stop)
        _record_wave(ctx, index, wave)
        fleet, wave_results, stop = _run_wave(ctx, fleet, wave, levels, approvals)
        results += wave_results
        if not all(result.verified for result in wave_results):
            note = _stop_note(index, wave_results)
            return _Rollout(fleet, results, stop_note=note, canary_failed=index == 0)
        if stop is not None:
            return _Rollout(fleet, results, stop_note=stop)
    return _Rollout(fleet, results)


def _budget_stop(ctx: Context) -> str | None:
    """The note for a budget or kill-switch stop, or ``None`` when the ticket may go on."""
    try:
        ctx.budget.check()
    except BudgetExceeded as exc:
        return f"budget: {exc.reason}"
    return None


def _waves(
    runnable: tuple[ActionProposal, ...], batch_size: int, growth: int
) -> tuple[tuple[ActionProposal, ...], ...]:
    """The canary alone, then batches of ``batch_size``, ``batch_size * growth``, ...

    With the defaults (10, x10) a thousand hosts take four waves: 1, 10, 100, 889.
    """
    if not runnable:
        return ()
    batches = _growing_batches(runnable[1:], max(1, batch_size), max(1, growth))
    return ((runnable[0],),) + tuple(batches)


def _growing_batches(
    rest: tuple[ActionProposal, ...], size: int, growth: int
) -> Iterator[tuple[ActionProposal, ...]]:
    start = 0
    while start < len(rest):
        yield rest[start : start + size]
        start += size
        size *= growth


def _record_wave(ctx: Context, index: int, wave: Sequence[ActionProposal]) -> None:
    if index == 0:
        ctx.audit.record("canary", ticket=ctx.ticket.id, action=wave[0].action, host=wave[0].host)
        return
    ctx.audit.record("batch", ticket=ctx.ticket.id, index=index, hosts=[p.host for p in wave])


def _run_wave(
    ctx: Context,
    fleet: Fleet,
    wave: Sequence[ActionProposal],
    levels: Mapping[str, str],
    approvals: Mapping[str, bool | None],
) -> tuple[Fleet, tuple[ActionResult, ...], str | None]:
    """Run the wave's actions one by one; stop right after the first one that failed verification,
    or before the next one when the budget or the kill switch says so (returned as a note)."""
    results: list[ActionResult] = []
    for proposal in wave:
        stop = _budget_stop(ctx)
        if stop is not None:
            return fleet, tuple(results), stop
        fleet, result = execute(fleet, proposal, levels[proposal.action], approvals.get(proposal.action))
        _record_result(ctx, proposal, result)
        results.append(result)
        if not result.verified:
            break
    return fleet, tuple(results), None


def _record_result(ctx: Context, proposal: ActionProposal, result: ActionResult) -> None:
    ctx.audit.record(
        "action_result",
        ticket=ctx.ticket.id,
        action=proposal.action,
        host=proposal.host,
        level=result.level,
        executed=result.executed,
        verified=result.verified,
        rolled_back=result.rolled_back,
        reason=result.reason,
        **({"followup": result.followup} if result.followup else {}),
    )


def _stop_note(index: int, results: Sequence[ActionResult]) -> str:
    failed = next(result for result in results if not result.verified)
    if index == 0:
        return "canary rolled back" if failed.rolled_back else f"canary failed: {failed.reason}"
    what = "rollback" if failed.rolled_back else "failure"
    return (
        f"{what} in batch {index}: rest of the rollout stopped "
        f"({failed.proposal.host}: {failed.reason})"
    )


def _record(ladder: Ladder, results: Sequence[ActionResult]) -> Ladder:
    """One ladder update per action used: success only if every attempt verified."""
    outcomes: dict[str, tuple[str, bool]] = {}
    for result in results:
        level, ok = outcomes.get(result.proposal.action, (result.level, True))
        outcomes[result.proposal.action] = (level, ok and result.verified)
    for action, (level, ok) in outcomes.items():
        ladder = ladder.record(action, level, ok)
    return ladder


def _status(
    rollout: _Rollout, blocked: Sequence[ActionResult], incomplete: bool, unhealthy: bool
) -> str:
    """Resolved only when every proposal ran and verified, nothing is left open and every host
    the rollout changed passes every health check (not only the one its action targeted).

    A "no" from a person or from policy hands the rest back to a person (escalated, or partially
    resolved when other hosts were fixed); only an unanswered approval keeps the ticket waiting.
    A verified fix that still needs a person (a follow-up, such as a hardware repair) leaves the
    ticket partially resolved.
    """
    if rollout.canary_failed:
        return ESCALATED
    if rollout.stop_note is None and any(_unanswered(result) for result in blocked):
        return AWAITING_APPROVAL
    if not rollout.results:
        return ESCALATED
    if rollout.stop_note is not None or blocked or incomplete:
        return PARTIALLY_RESOLVED
    if unhealthy or any(result.followup for result in rollout.results):
        return PARTIALLY_RESOLVED
    if all(result.level == AUTO for result in rollout.results):
        return RESOLVED_AUTO
    return RESOLVED_WITH_APPROVAL


def _unanswered(result: ActionResult) -> bool:
    return result.level == APPROVAL and result.approved is None


def _still_unhealthy(
    fleet: Fleet, results: Sequence[ActionResult]
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Hosts with a verified fix that still fail a health check, with their remaining problems.

    Verification only checks the problem an action targets; a second, unrelated problem on the
    same host must still keep the ticket from being reported as resolved.
    """
    hosts = dict.fromkeys(result.proposal.host for result in results if result.verified)
    return tuple((host, problems) for host in hosts if (problems := host_health(fleet, host)))


def _unhealthy_notes(unhealthy: Sequence[tuple[str, tuple[str, ...]]]) -> tuple[str, ...]:
    if not unhealthy:
        return ()
    host, problems = unhealthy[0]
    first = f"{host} ({', '.join(problems)})"
    if len(unhealthy) == 1:
        return (f"still unhealthy after the fix, outside this ticket's root cause: {first}",)
    return (
        f"{len(unhealthy)} hosts still unhealthy after the fix, outside this ticket's root cause "
        f"(first: {first})",
    )


def _followup_notes(results: Sequence[ActionResult]) -> tuple[str, ...]:
    """One note for what people still have to do after verified fixes; the report lists all."""
    followups = tuple(result.followup for result in results if result.followup)
    if not followups:
        return ()
    if len(followups) == 1:
        return (f"follow-up for a person: {followups[0]}",)
    return (f"follow-up for people on {len(followups)} hosts (first: {followups[0]})",)


def _blocked_notes(blocked: Sequence[ActionResult]) -> tuple[str, ...]:
    counts = Counter((result.proposal.action, result.reason) for result in blocked)
    return tuple(
        f"{action}: {reason} ({counted(count, 'host')})" for (action, reason), count in counts.items()
    )
