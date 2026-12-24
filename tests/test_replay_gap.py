"""``scripts/replay_gap.py``: which questions of the next run a recorded investigation can answer."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("replay_gap", ROOT / "scripts" / "replay_gap.py")
assert SPEC is not None and SPEC.loader is not None
replay_gap = importlib.util.module_from_spec(SPEC)
sys.modules["replay_gap"] = replay_gap  # dataclasses look their module up by name
SPEC.loader.exec_module(replay_gap)

WEB_1, WEB_2, API_1 = "w1", "w2", "a1"
GROUPS = {WEB_1: "web", WEB_2: "web", API_1: "api"}


def investigation(*asked: tuple[str, dict]) -> object:
    return replay_gap.Investigation(("S1: web",), asked, GROUPS)


def store(folder: Path, seed: int, title: str, right: bool, *events: dict) -> None:
    folder.mkdir(exist_ok=True)
    (folder / f"incident-{seed:03d}.json").write_text(json.dumps({"seed": seed, "title": title, "diagnosis_ok": right}))
    (folder / f"incident-{seed:03d}.audit.jsonl").write_text("\n".join(json.dumps(e) for e in events))


def acted(machine: str) -> dict:
    return {"event": "action_result", "machine": machine}


def test_the_same_question_about_another_machine_of_the_group_needs_the_generous_player():
    recording = investigation(("logs", {"id": WEB_1}))
    following = investigation(("logs", {"id": WEB_2}))
    assert replay_gap.gap([(recording, following)], replay_gap.exact) == replay_gap.Gap(1, 1, 1, 1)
    assert replay_gap.gap([(recording, following)], replay_gap.generous) == replay_gap.Gap(1, 0, 1, 0)


@pytest.mark.parametrize("question", [
    ("logs", {"id": API_1}),             # another group
    ("machine", {"id": WEB_1}),          # the same machine, another tool
    ("releases", {"group": "api"}),      # another history
    ("compare", {"a": WEB_1, "b": API_1}),
])
def test_the_generous_player_has_no_answer_to_a_new_kind_of_question(question):
    recording = investigation(("logs", {"id": WEB_1}), ("releases", {"group": "web"}), ("compare", {"a": WEB_1, "b": WEB_2}))
    assert replay_gap.gap([(recording, investigation(question))], replay_gap.generous).missing == 1


def test_a_comparison_is_the_same_in_both_directions():
    recording, following = investigation(("compare", {"a": WEB_1, "b": API_1})), investigation(("compare", {"a": API_1, "b": WEB_2}))
    assert replay_gap.gap([(recording, following)], replay_gap.generous).missing == 0


def test_the_group_of_a_machine_comes_from_incidents_with_one_faulty_group_and_a_right_diagnosis(tmp_path):
    run = tmp_path / "run"
    store(run, 1, "bad_release/port on api", True, acted("a1"))
    store(run, 2, "stopped_by_mistake on web + hung_process on web (red herring: 1 harmless release)", True, acted("w1"))
    store(run, 3, "bad_release/leak on web + wedged_process on api", True, acted("x1"))  # which of the two?
    store(run, 4, "bad_release/port on api", False, acted("x2"))  # acted on a symptom, perhaps
    assert replay_gap.known_groups([run]) == {"a1": "api", "w1": "web"}


def test_a_machine_in_two_groups_is_an_error_and_not_a_guess(tmp_path):
    run = tmp_path / "run"
    store(run, 1, "bad_release/port on api", True, acted("m"))
    store(run, 2, "bad_release/port on web", True, acted("m"))
    with pytest.raises(ValueError, match="two groups"):
        replay_gap.known_groups([run])


def test_the_overview_and_tools_that_do_not_exist_are_not_counted(tmp_path):
    calls = [{"event": "tool_call", "tool": tool, "args": {"id": "w1"}} for tool in ("overview", "rollback_release", "logs")]
    store(tmp_path / "run", 1, "bad_release/port on web", True, {"event": "ticket_opened", "signatures": ["S2", "S1"]}, *calls)
    found = replay_gap.read(tmp_path / "run", 1, {})
    assert found.symptoms == ("S1", "S2")
    assert found.asked == (("logs", {"id": "w1"}),)


def test_each_run_is_the_recording_for_each_other_run_and_never_for_itself(tmp_path):
    for name in ("one", "two", "three"):
        store(tmp_path / name, 1, "bad_release/port on web", True, {"event": "tool_call", "tool": "group", "args": {"name": name}})
    pairs = replay_gap.unchanged(tmp_path, ("one", "two", "three"), [1])
    assert len(pairs) == 6
    assert all(recording != following for recording, following in pairs)


def test_the_readme_says_what_the_stored_runs_say():
    readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
    again, fixed = replay_gap.unchanged(), replay_gap.after_a_fix()
    alike = [(a, b) for a, b in again if a.symptoms == b.symptoms]
    for pairs, player in ((again, replay_gap.generous), (fixed, replay_gap.exact), (fixed, replay_gap.generous)):
        found = replay_gap.gap(pairs, player)
        row = (f"{found.missing} of {found.asked:,} ({found.missing / found.asked:.0%}) | "
               f"{found.left} of {found.pairs} |")
        assert row in readme
    found = replay_gap.gap(alike, replay_gap.generous)
    assert f"In the {found.pairs} pairs whose tickets opened with the same symptoms it is {found.left}." in readme


def test_the_readme_says_how_often_five_runs_disagreed():
    readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
    right = [{json.loads((replay_gap.RESULTS / run / f"incident-{seed}.json").read_text())["outcome_ok"]
              for run in replay_gap.FIVE_RUNS} for seed in replay_gap.EVERYDAY]
    assert f"in {sum(len(r) == 2 for r in right)} of the {len(right)} incidents" in readme
