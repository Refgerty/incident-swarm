"""The lead's plan, checked in code before anything runs.

Every action must name a signature we own that is not healthy, be backed by verified evidence from
that signature's machines, and carry what it needs (a release, a memory size). The lead cites line ids
only: it never reads log text, so a log line counts only when a verified finding cited it, and a line
that carries a prompt injection never counts. A rollback of a
release that runs with passing checks on other machines of the group is sent back once: a release
that works there is rarely the cause, and a release-wide rollback would touch those machines too.
If the lead looks again and still proposes it, the plan stands. The same holds for a decision that
cites log lines from before their machine started failing that have not been written since: such a
line belongs to an earlier problem, and the lead is asked once to base the cause on what the machines
show now. And a failing signature left alone as a symptom, while every machine it calls passes its
checks, is sent back once: it cannot fail because of them, unless it passes by now too. So the code
looks again before it objects.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from ..model import EvidenceRef
from .agents import LiveFinding
from .boundary import evidence_problem
from .catalog import ACTIONS, MEMORY, ROLLBACK
from .lab import DEPENDS_ON
from .observe import Signature, Snapshot, clock, is_history

PEERS_NAMED = 3
LINES_NAMED = 3
HISTORY = "history"  # the doubt about evidence from before the failure, raised once per decision
SYMPTOM = "symptom"  # the doubt about a failing signature left alone while its dependency is healthy
Passing = Callable[[Sequence[str]], frozenset[str]]  # those of the given machines that pass by now


def nobody(machines: Sequence[str]) -> frozenset[str]:
    """Without a way to look again, the snapshot stands."""
    return frozenset()


@dataclass(frozen=True)
class Decision:
    diagnosis: str
    evidence: tuple[EvidenceRef, ...]
    plan: tuple[tuple[str, str, str, int], ...]  # (action, signature, to_release, memory_mb)
    escalate: str | None


def decision_validator(snapshot: Snapshot, sigs: Sequence[Signature], findings: Sequence[LiveFinding],
                       passing: Passing = nobody) -> Callable[[Mapping[str, object]], Decision]:
    by_id = {s.id: s for s in sigs}
    faulty = {f.machine for f in findings if f.verdict == "faulty"}
    read = {ref.id for f in findings for ref in f.evidence}  # log lines a verified finding quoted
    challenged: set[str] = set()  # doubts already raised (signatures, HISTORY); the lead may insist

    def validate(data: Mapping[str, object]) -> Decision:
        diagnosis = str(data.get("diagnosis") or "").strip()
        if not diagnosis:
            raise ValueError("the diagnosis is empty")
        evidence, problems = lead_refs(data.get("evidence"), snapshot, read)
        if problems:
            raise ValueError("fix your evidence: " + "; ".join(problems[:4]))
        cited = {ref.id.split("/", 1)[0] for ref in evidence}
        items = data.get("actions")
        plan = tuple(_planned(item, by_id, faulty | cited) for item in (items if isinstance(items, list) else []))
        escalate = _escalation(data.get("escalate"))
        if not plan and escalate is None:
            raise ValueError("propose actions or escalate with a reason")
        doubt = history_doubt(snapshot, evidence)
        if doubt and HISTORY not in challenged:
            challenged.add(HISTORY)
            raise ValueError(doubt)
        for action, sig_id, _, _ in plan:
            doubt = release_doubt(snapshot, sigs, by_id[sig_id]) if action == ROLLBACK else ""
            if doubt and sig_id not in challenged:
                challenged.add(sig_id)
                raise ValueError(doubt)
        acted = {sig_id for _, sig_id, _, _ in plan}
        doubt = "" if SYMPTOM in challenged else symptom_doubt(snapshot, sigs, acted, passing)
        if doubt:
            challenged.add(SYMPTOM)
            raise ValueError(doubt)
        return Decision(diagnosis, evidence, plan, escalate)

    return validate


def lead_refs(items: object, snapshot: Snapshot,
              read: set[str]) -> tuple[tuple[EvidenceRef, ...], list[str]]:
    """The lead's evidence: line ids, as strings or {"id": ...}. Code fills in each line's text for
    the people who read the report; the lead itself never sees it."""
    refs: list[EvidenceRef] = []
    problems: list[str] = []
    for item in items if isinstance(items, list) else []:
        line_id = str(item.get("id", "") if isinstance(item, Mapping) else item).strip().strip("[]")
        problem = evidence_problem(snapshot, line_id)
        if problem is None and "/log/" in line_id and line_id not in read:
            problem = (f"{line_id} is a log line no verified finding cited: you do not read logs, so cite log "
                       "lines only as the findings show them, or a line of a tool result")
        if problem:
            problems.append(problem)
            continue
        refs.append(EvidenceRef(id=line_id, quote=snapshot.find(line_id).text))  # type: ignore[union-attr]
    return tuple(dict.fromkeys(refs)), problems


def _planned(item: object, by_id: Mapping[str, Signature], backed: set[str]) -> tuple[str, str, str, int]:
    if not isinstance(item, Mapping):
        raise ValueError("every action must be an object")
    action, sig_id = str(item.get("action", "")), str(item.get("signature", ""))
    if action not in ACTIONS:
        raise ValueError(f"unknown action {action!r}; use one of {', '.join(ACTIONS)}")
    sig = by_id.get(sig_id)
    if sig is None:
        raise ValueError(f"no signature {sig_id!r}; use the ids of overview()")
    if sig.external:
        raise ValueError(f"{sig_id} is owned by the partner; we cannot change it, escalate instead")
    if sig.healthy:
        raise ValueError(f"{sig_id} is healthy or standby; do not act on it")
    if not set(sig.machines) & backed:
        raise ValueError(f"no verified evidence that {sig_id} itself is faulty: cite one of its lines or leave it")
    to_release, memory = str(item.get("to_release") or ""), _int(item.get("memory_mb"))
    if action == ROLLBACK and not to_release:
        raise ValueError("rollback_release needs to_release")
    if action == MEMORY and not memory:
        raise ValueError("raise_memory needs memory_mb")
    return action, sig_id, to_release, memory


def _int(value: object) -> int:
    try:
        return int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return 0


def _escalation(value: object) -> str | None:
    if isinstance(value, Mapping):
        value = value.get("reason")
    text = str(value or "").strip()
    return text or None




def history_doubt(snapshot: Snapshot, evidence: Sequence[EvidenceRef]) -> str:
    """Why the cited log lines look like an earlier problem's, or "" when none does."""
    stale = [ref.id for ref in evidence if is_history(snapshot, ref.id)]
    if not stale:
        return ""
    view = snapshot.view(stale[0].split("/", 1)[0])
    since = clock(view.failing_since)  # type: ignore[union-attr]  (is_history found the machine)
    return (f"{', '.join(stale[:LINES_NAMED])} {'was' if len(stale) == 1 else 'were'} written before the machine "
            f"started failing (health checks failing since {since}) and not since: what stopped before the failure "
            "belongs to an earlier problem and is not its cause. Base the cause on what the machines show now: "
            "their health checks and the lines written since they started failing. If you still find that these "
            "lines explain the failure, decide again with them")


def symptom_doubt(snapshot: Snapshot, sigs: Sequence[Signature], acted: set[str],
                  passing: Passing = nobody) -> str:
    """Why a failing signature the plan leaves alone cannot be a symptom, or "": every machine of the
    group it calls passes its checks, so it does not fail because of them. Machines that pass by now
    were one after all: their check outlived the cause."""
    for sig in sigs:
        view = snapshot.view(sig.machines[0])
        if sig.healthy or sig.external or sig.id in acted or view is None:
            continue
        upstream = DEPENDS_ON.get(view.group, "")
        called = [v for v in snapshot.group(upstream) if not v.standby]
        if not called or not all(v.healthy for v in called):
            continue
        failing = set(sig.machines) - passing(sig.machines)
        if failing:
            return (f"{sig.id} ({len(failing)} {view.group} machine(s)) still fails, yet every {upstream} "
                    f"machine it calls passes its checks ({len(called)} of {len(called)}): it does not fail because "
                    "of them. Find its own cause and cite one of its lines: a process that hangs or refuses work "
                    "needs restart_machine, a machine stopped by mistake start_machine, a bad release of its own a "
                    "rollback. If you still find that it needs nothing, decide again")
    return ""


def release_doubt(snapshot: Snapshot, sigs: Sequence[Signature], sig: Signature) -> str:
    """Why a rollback of ``sig``'s release is doubtful, or "" when no healthy machine runs it."""
    view = snapshot.view(sig.machines[0])
    if view is None:
        return ""
    peers = [v for v in snapshot.machines if v.group == view.group and v.release == view.release
             and v.healthy and not v.standby]
    if not peers:
        return ""
    where = {m: s.id for s in sigs for m in s.machines}
    named = sorted({where.get(v.id, "?") for v in peers})[:PEERS_NAMED]
    return (f"{sig.id} runs {view.group} {view.release}, and {len(peers)} other {view.group} machine(s) run "
            f"{view.release} with passing checks ({', '.join(named)}): a release that works there is rarely the "
            "cause, and rolling it back would touch them too. Look again: a process that hangs or refuses work "
            "on a release that works elsewhere needs restart_machine. If you still find that the release breaks "
            "these machines, propose the rollback again")
