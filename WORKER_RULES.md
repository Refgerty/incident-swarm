# Rules for the worker — owned by the manager, do not edit

You are the implementer. The manager (another agent) wrote SPEC.md and the task files and reviews
every change you make. Follow these rules exactly.

## Scope and safety
- Work ONLY inside the folder `incident-swarm/` (relative to your working directory).
  Never read, list, search or edit anything outside it. Always pass the path `incident-swarm`
  (or a path inside it) to Glob and Grep; never search the whole working directory.
- Do not modify `SPEC.md`, `SPEC_PLATFORM.md`, `WORKER_RULES.md`, `tasks/`, `tools/cov.py`,
  `pyproject.toml`.
  If something there looks wrong, write it in your task report and pick the simplest reading
  that satisfies the spec.
- No network access, no package installs, no git commands, no web or GitHub research.
- Do not spawn subagents. Do the work yourself, step by step.
- Tests may write files only under pytest's `tmp_path`.

## How to run things (use exactly these command forms)
- Tests: `incident-swarm/.venv/bin/python -m pytest -q incident-swarm/tests`
- One test file: `incident-swarm/.venv/bin/python -m pytest -q incident-swarm/tests/test_fleet.py`
- Coverage: `incident-swarm/.venv/bin/python incident-swarm/tools/cov.py`
- CLI (from task T6 on): `incident-swarm/.venv/bin/python -m incident_swarm ...`

## How to work
- Read SPEC.md and your task file first. Keep names and signatures from SPEC.md exactly.
- Read the code that already exists before adding to it; reuse it, do not duplicate it.
- Test first: write the tests for a module, run them (they fail), implement, run again.
- Quality bar: "Hard constraints" in SPEC.md. Small focused functions, frozen dataclasses,
  no mutation of inputs, explicit error handling, no dead code, no TODOs left behind.
- Before you finish: the full test suite passes and line coverage of every module of your task
  is at least 85% (tools/cov.py prints it per module).

## Hooks
Some tool calls may be blocked by a hook called "Fact-Forcing Gate" that asks for facts.
Answer briefly in your next message: the file belongs to the incident-swarm prototype in
`incident-swarm/`; it is new because the project is new (or: the task requires editing it);
it is referenced by SPEC.md; the instruction is "Implement task <id> of incident-swarm per SPEC.md".
Then retry the same call.

## Finish
Write `incident-swarm/.runs/<task id>-report.md` with: files created or changed, number of tests,
the cov.py summary, anything you were unsure about, anything left undone.
Your final message is a short version of the same report.
