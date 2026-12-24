"""How much of the next investigation would a recorded one have answered?

A recording holds every tool call of an investigation and its result. It can be played to the next version
of an agent as long as that version asks what the old one asked. This script counts how often that is so in
the audit logs stored in ``results/``: of two runs of the same incident one is the recording, and the other
is the next version that asks its questions. No model is called.

It knows two players. The ``exact`` one has an answer only for the same tool with the same arguments. For the
``generous`` one any machine of the same group will do, so it stands for the best a clever player could reach.

    .venv/bin/python scripts/replay_gap.py
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from itertools import permutations
from pathlib import Path

RESULTS = Path(__file__).resolve().parent.parent / "results"
# The overview is part of every run's first message, and a tool that does not exist always gives the same error.
TOOLS = frozenset({"machine", "logs", "group", "releases", "compare"})
FAULTY_GROUP = re.compile(r" on (web|api|partner)")
OTHER = "other"

# the baseline, unchanged: incidents 601 to 614 five times
FIVE_RUNS = tuple(f"live-sim-naive-20261212T{time}Z" for time in ("111149", "111152", "111455", "111458", "111501"))
EVERYDAY = range(601, 615)
# the swarm before and after a fix: the same incident on the same 90 real machines
REAL_TWICE = ((305, ("live-20261204T103724Z", "live-20261204T111653Z")),
              (702, ("live-20261212T164816Z", "live-20261213T130343Z")))
REAL_RUNS = "live-2*"

Args = Mapping[str, object]
Groups = Mapping[str, str]
Player = Callable[[str, Args, Groups], object]


@dataclass(frozen=True)
class Investigation:
    symptoms: tuple[str, ...]
    asked: tuple[tuple[str, Args], ...]
    groups: Groups


@dataclass(frozen=True)
class Gap:
    pairs: int
    left: int  # pairs in which the next run asked at least one thing the recording has no answer to
    asked: int
    missing: int


def exact(tool: str, args: Args, groups: Groups) -> object:
    return tool, json.dumps(args, sort_keys=True)


def generous(tool: str, args: Args, groups: Groups) -> object:
    if tool in ("machine", "logs"):
        return tool, groups.get(str(args.get("id")), OTHER)
    if tool == "compare":
        return tool, tuple(sorted(groups.get(str(args.get(side)), OTHER) for side in ("a", "b")))
    return exact(tool, args, groups)


def events(folder: Path, incident: int) -> list[dict]:
    text = (folder / f"incident-{incident:03d}.audit.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def known_groups(folders: Iterable[Path]) -> dict[str, str]:
    """Machine id to group. The logs hold ids only, and the in-memory API hands them out anew in every run, so
    the group is read from what was done: when all faults of an incident sat in one group and the diagnosis was
    right, every machine acted on belongs to that group. A machine never acted on stays unknown."""
    groups: dict[str, str] = {}
    for folder in folders:
        for path in sorted(folder.glob("incident-*.json")):
            score = json.loads(path.read_text(encoding="utf-8"))
            faulty = set(FAULTY_GROUP.findall(score["title"]))
            if not score["diagnosis_ok"] or len(faulty) != 1:
                continue
            group = faulty.pop()
            for event in events(folder, score["seed"]):
                if event["event"] == "action_result" and groups.setdefault(event["machine"], group) != group:
                    raise ValueError(f"{folder.name}: machine {event['machine']} in two groups")
    return groups


def read(folder: Path, incident: int, groups: Groups) -> Investigation:
    log = events(folder, incident)
    symptoms = next((e["signatures"] for e in log if e["event"] == "ticket_opened"), [])
    asked = tuple((e["tool"], e.get("args") or {}) for e in log if e["event"] == "tool_call" and e["tool"] in TOOLS)
    return Investigation(tuple(sorted(symptoms)), asked, groups)


def gap(pairs: Iterable[tuple[Investigation, Investigation]], player: Player) -> Gap:
    count = left = asked = missing = 0
    for recording, following in pairs:
        answers = {player(tool, args, recording.groups) for tool, args in recording.asked}
        unanswered = sum(player(tool, args, following.groups) not in answers for tool, args in following.asked)
        count, asked, missing, left = count + 1, asked + len(following.asked), missing + unanswered, left + bool(unanswered)
    return Gap(count, left, asked, missing)


def unchanged(results: Path = RESULTS, runs: Sequence[str] = FIVE_RUNS,
              incidents: Iterable[int] = EVERYDAY) -> tuple[tuple[Investigation, Investigation], ...]:
    """Every run of an incident as the recording for each of its other runs."""
    groups = {run: known_groups([results / run]) for run in runs}
    return tuple(pair for incident in incidents
                 for pair in permutations([read(results / run, incident, groups[run]) for run in runs], 2))


def after_a_fix(results: Path = RESULTS) -> tuple[tuple[Investigation, Investigation], ...]:
    groups = known_groups(sorted(results.glob(REAL_RUNS)))  # real machines keep their ids from run to run
    return tuple(pair for incident, runs in REAL_TWICE
                 for pair in permutations([read(results / run, incident, groups) for run in runs], 2))


def main() -> None:
    again, fixed = unchanged(), after_a_fix()
    alike = tuple((a, b) for a, b in again if a.symptoms == b.symptoms)
    for name, pairs, player in (("the baseline again, generous", again, generous),
                                ("  only with the same symptoms", alike, generous),
                                ("the swarm after a fix, exact", fixed, exact),
                                ("the swarm after a fix, generous", fixed, generous)):
        found = gap(pairs, player)
        print(f"{name:33} {found.missing:4} of {found.asked:4} questions have no answer ({found.missing / found.asked:.0%}), "
              f"in {found.left} of {found.pairs} runs ({found.left / found.pairs:.0%})")


if __name__ == "__main__":
    main()
