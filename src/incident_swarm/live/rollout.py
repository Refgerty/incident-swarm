"""The rollout of a ticket's plan: one action per machine, deepest layer first, a canary and then
growing batches, each wave verified together and undone where it did not help; then the soak.

A rollback is a rollback of the release: every machine of the group still on that release goes
back, standby machines included (they stay stopped), not just the ones that already failed.

A failing check can outlive its cause, so before every wave the machines still to be restarted are
looked at again, and those that pass every check by now are left alone.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor

from ..audit import AuditLog
from ..budget import BudgetExceeded, BudgetTracker
from ..policy import APPROVAL, AUTO
from .catalog import (RESTART, ROLLBACK, LiveAction, LiveResult, execute, expectation, level_for, precheck, undo,
                      verify_many)
from .config import LiveConfig
from .decision import Decision
from .flyapi import FlyAPI, FlyError
from .lab import LabState, passing_now, unhealthy
from .observe import Signature, Snapshot

LAYER = {"partner": 0, "api": 1, "web": 2}


def expand(decision: Decision, sigs: Sequence[Signature],
           snapshot: Snapshot) -> tuple[list[LiveAction], list[tuple[str, str]]]:
    """One action per machine; a machine failing its precheck is skipped and reported.

    A rollback is a rollback of the release: every machine of the group still on that release goes
    back, standby machines included (they stay stopped), not just the ones that already failed.
    """
    by_id = {s.id: s for s in sigs}
    actions: list[LiveAction] = []
    blocked: list[tuple[str, str]] = []
    taken: set[str] = set()
    for name, sig_id, to_release, memory in decision.plan:
        for machine in targets(name, by_id[sig_id], snapshot):
            action = LiveAction(name, machine, sig_id, to_release, memory)
            problem = "another action already targets it" if machine in taken else precheck(action, snapshot)
            if problem:
                blocked.append((action.describe(), problem))
                continue
            taken.add(machine)
            actions.append(action)
    return actions, blocked


def targets(action: str, sig: Signature, snapshot: Snapshot) -> tuple[str, ...]:
    first = snapshot.view(sig.machines[0])
    if action != ROLLBACK or first is None:
        return sig.machines
    same = tuple(v.id for v in snapshot.machines
                 if v.group == first.group and v.release == first.release and not v.external)
    return tuple(dict.fromkeys((*sig.machines, *same)))


def roll_out(api: FlyAPI, snapshot: Snapshot, actions: Sequence[LiveAction], autonomy: str, config: LiveConfig,
             budget: BudgetTracker, audit: AuditLog) -> tuple[tuple[LiveResult, ...], str | None]:
    """Deepest layer first; in each layer a canary, then growing batches. The first failed
    verification stops the whole rollout (that machine is rolled back)."""
    waiting = tuple(LiveResult(a, APPROVAL, False, False, False, "waiting for a person to approve", 0.0)
                    for a in actions if level_for(a.action, autonomy) != AUTO)
    auto = [a for a in actions if level_for(a.action, autonomy) == AUTO]
    done: list[LiveResult] = []
    plan = ((group, index, wave, recovered) for group, items in layers(auto, snapshot)
            for index, (wave, recovered) in enumerate(waves(api, items, config.batch_size, config.batch_growth)))
    for number, (group, index, wave, recovered) in enumerate(plan):
        done += leave_alone(recovered, audit)
        if not wave:
            continue
        try:
            budget.check()
        except BudgetExceeded as exc:
            return waiting + tuple(done), f"rollout stopped before wave {number + 1}: {exc}"
        audit.record("wave", group=group, index=index, size=len(wave), canary=index == 0)
        results = run_wave(api, wave, snapshot, audit, config)
        done += results
        failed = next((r for r in results if not r.verified), None)
        if failed is not None:
            left = len(auto) - len(done)
            where = f"the {group} canary" if index == 0 else f"{group} batch {index}"
            return waiting + tuple(done), (f"rollout stopped at {where}: {failed.action.describe()}: {failed.reason}"
                                           + (f"; {left} action(s) not run" if left else ""))
    return waiting + tuple(done), None


def layers(actions: Sequence[LiveAction], snapshot: Snapshot) -> list[tuple[str, list[LiveAction]]]:
    by_group: dict[str, list[LiveAction]] = {}
    for action in actions:
        view = snapshot.view(action.machine)
        by_group.setdefault(view.group if view else "?", []).append(action)
    return sorted(by_group.items(), key=lambda item: LAYER.get(item[0], len(LAYER)))


def waves(api: FlyAPI, items: Sequence[LiveAction], first: int,
          growth: int) -> Iterator[tuple[list[LiveAction], list[LiveAction]]]:
    """(the next wave, the restarts nobody needs any more): a canary that still fails, then growing
    batches. Each pair is cut when it is asked for, after the wave before it was verified. Only
    restarts are dropped: a rollback or more memory changes what a machine runs, passing or not."""
    rest, size, following = list(items), 1, first
    while rest:
        passing = passing_now(api, (a.machine for a in rest if a.action == RESTART))
        recovered = [a for a in rest if a.action == RESTART and a.machine in passing]
        rest = [a for a in rest if a.action != RESTART or a.machine not in passing]
        yield rest[:size], recovered
        rest, size, following = rest[size:], following, following * growth


def leave_alone(actions: Sequence[LiveAction], audit: AuditLog) -> list[LiveResult]:
    results = [LiveResult(a, AUTO, False, True, False, "passes every check again, left alone", 0.0) for a in actions]
    for result in results:
        _record(result, audit)
    return results


def run_wave(api: FlyAPI, wave: Sequence[LiveAction], snapshot: Snapshot, audit: AuditLog,
             config: LiveConfig) -> list[LiveResult]:
    """Run a wave in parallel, verify it with one poll of the app per round, undo what failed."""
    started, since, workers = time.monotonic(), time.time(), config.action_parallelism
    ran = parallel(lambda a: _execute_one(api, a, snapshot), wave, workers)
    executed = [(a, before) for a, before, error in ran if before is not None and error is None]
    expected = [expectation(a, _standby(snapshot, a.machine)) for a, _ in executed]
    verdicts = (verify_many(api, expected, since, config.verify_timeout_s, config.poll_s, config.stable_polls)
                if expected else {})
    failed = [(a, before) for a, before in executed if not verdicts[a.machine][0]]
    undone = dict(parallel(lambda job: (job[0].machine, _undo_one(api, *job)), failed, workers))
    results = []
    for action, _, error in ran:
        if error is not None:
            results.append(LiveResult(action, AUTO, False, False, False, f"failed to run: {error}",
                                      time.monotonic() - started))
            continue
        ok, reason = verdicts[action.machine]
        flag, note = undone.get(action.machine, (False, ""))
        results.append(LiveResult(action, AUTO, True, ok, flag, reason + note, time.monotonic() - started))
    for r in results:
        _record(r, audit)
    return results


def _record(r: LiveResult, audit: AuditLog) -> None:
    audit.record("action_result", machine=r.action.machine, action=r.action.action, signature=r.action.signature,
                 to_release=r.action.to_release, executed=r.executed, verified=r.verified, undone=r.undone,
                 reason=r.reason, seconds=round(r.seconds, 1))


def _execute_one(api: FlyAPI, action: LiveAction,
                 snapshot: Snapshot) -> tuple[LiveAction, Mapping[str, object] | None, str | None]:
    try:
        return action, execute(api, action, snapshot), None
    except FlyError as exc:
        return action, None, str(exc)


def _undo_one(api: FlyAPI, action: LiveAction, before: Mapping[str, object]) -> tuple[bool, str]:
    try:
        return undo(api, action, before), ""
    except FlyError as exc:
        return False, f"; undo failed: {exc}"


def _standby(snapshot: Snapshot, machine: str) -> bool:
    view = snapshot.view(machine)
    return bool(view and view.standby)


def settle(api: FlyAPI, lab: LabState, config: LiveConfig) -> tuple[str, ...]:
    """Machines still unhealthy at the end. Done early only once every machine stayed healthy for
    ``soak_s``: a fix that holds for half a minute and then fails again is not a fix."""
    deadline, soak_s = time.monotonic() + config.settle_s, config.soak_s
    healthy_since: float | None = None
    while True:
        sick = unhealthy(api.list_machines(), lab)
        now = time.monotonic()
        healthy_since = None if sick else (healthy_since if healthy_since is not None else now)
        if (healthy_since is not None and now - healthy_since >= soak_s) or now >= deadline:
            return sick
        time.sleep(config.poll_s)


def parallel[T, R](work: Callable[[T], R], items: Sequence[T], workers: int) -> list[R]:
    if not items:
        return []
    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(items)))) as pool:
        return list(pool.map(work, items))
