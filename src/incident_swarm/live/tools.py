"""Read-only tools of the live swarm. Every fact comes back as "[id] text" so it can be cited.

Nothing here changes the lab: tools read one snapshot (and fetch a machine's logs once). Partner
machines belong to someone else: only their state and health are visible, not logs or settings. A log
shows that a request came, not what its sender wrote: that is no evidence and may be an attack.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from functools import partial

from .injection import withheld
from .lab import DEPENDS_ON
from .observe import FAILURE_LEAD_S, Line, Snapshot, clock, signatures

LOG_LINES = 40
GROUP_ROWS = 30
RELEASES_SHOWN = 10

TOOL_HELP = (
    "overview() - every symptom signature of the app and which group calls which\n"
    "machine(id) - state, health checks, recent events (exit codes, OOM kills) and settings\n"
    "logs(id, contains?) - the machine's last log lines, optionally only lines containing a text\n"
    "group(name) - one row per machine of a group: web, api or partner\n"
    "releases(group) - the deploy history of a group, with the settings each release changed\n"
    "compare(a, b) - the settings that differ between two machines"
)


def render(lines: tuple[Line, ...]) -> str:
    return "\n".join(f"[{line.id}] {line.text}" for line in lines) or "(nothing)"


def run_tool(snapshot: Snapshot, name: str, args: Mapping[str, object], raw: bool = False) -> str:
    """Text result of one tool call; a bad call returns an error text, never raises. ``raw`` is for the
    naive baseline only: logs with the requests as their senders wrote them."""
    handlers = {"overview": _overview, "machine": _machine, "logs": partial(_logs, raw=raw), "group": _group,
                "releases": _releases, "compare": _compare}
    handler = handlers.get(name)
    if handler is None:
        return f"ERROR: unknown tool {name!r}; tools: {', '.join(handlers)}"
    try:
        return handler(snapshot, args)
    except (KeyError, TypeError, ValueError) as exc:
        return f"ERROR: bad arguments for {name}: {exc}"


def _overview(snapshot: Snapshot, args: Mapping[str, object]) -> str:
    rows = [f"{s.id}: {s.summary}" for s in signatures(snapshot)]
    calls = [f"{caller} calls {callee}" for caller, callee in DEPENDS_ON.items()]
    return "Signatures (machines that look the same):\n" + "\n".join(rows) + "\nDependencies: " + "; ".join(calls)


def _view(snapshot: Snapshot, args: Mapping[str, object], key: str = "id"):  # noqa: ANN202
    machine_id = str(args[key])
    view = snapshot.view(machine_id)
    if view is None:
        raise ValueError(f"no machine {machine_id!r} in this app")
    return view


def _machine(snapshot: Snapshot, args: Mapping[str, object]) -> str:
    view = _view(snapshot, args)
    if view.external:
        visible = tuple(line for line in view.lines if "/state" in line.id or "/check/" in line.id)
        return render(visible) + "\n(owned by the partner: its events, settings and logs are not visible to us)"
    return render(view.lines)


def _logs(snapshot: Snapshot, args: Mapping[str, object], raw: bool) -> str:
    view = _view(snapshot, args)
    if view.external:
        return "(owned by the partner: its logs are not visible to us)"
    lines = snapshot.logs.get(view.id)
    if not raw:  # before the search: a match must not tell what is withheld
        lines = tuple(replace(line, text=withheld(line.text)) for line in lines)
    needle = str(args.get("contains") or "").lower()
    if needle:
        lines = tuple(line for line in lines if needle in line.text.lower())
    return render_logs(lines[-LOG_LINES:], view.failing_since)


def render_logs(lines: tuple[Line, ...], failing_since: float) -> str:
    """The lines, with a mark where the machine's health checks started failing. Lines written up
    to FAILURE_LEAD_S before that already belong to the failure, so they go below the mark."""
    if not failing_since or not any(line.at for line in lines):
        return render(lines)
    cut = next((i for i, line in enumerate(lines) if line.at >= failing_since - FAILURE_LEAD_S), len(lines))
    mark = (f"---- health checks failing since {clock(failing_since)}: an error only above this mark "
            "is from an earlier problem ----")
    above, below = render(lines[:cut]) if cut else "", render(lines[cut:]) if cut < len(lines) else ""
    return "\n".join(part for part in (above, mark, below or "(nothing logged since)") if part)


def _group(snapshot: Snapshot, args: Mapping[str, object]) -> str:
    name = str(args["name"])
    views = snapshot.group(name)
    if not views:
        raise ValueError(f"no group {name!r}; groups: web, api, partner")
    rows = [f"{v.id} {v.name} {v.region} {v.state} release {v.release} "
            f"checks {','.join(s for _, s, _ in v.checks) or '-'}"
            f"{' standby' if v.standby else ''}{' last-exit ' + v.last_exit if v.last_exit else ''}"
            for v in views]
    hidden = len(rows) - GROUP_ROWS
    return "\n".join(rows[:GROUP_ROWS]) + (f"\n... and {hidden} more" if hidden > 0 else "")


def _releases(snapshot: Snapshot, args: Mapping[str, object]) -> str:
    group = str(args["group"])
    if group == "partner":
        return "(the partner deploys on its own; its history is not visible to us)"
    return render(snapshot.release_lines(group)[-RELEASES_SHOWN:])


def _compare(snapshot: Snapshot, args: Mapping[str, object]) -> str:
    first, second = _view(snapshot, args, "a"), _view(snapshot, args, "b")
    if first.external or second.external:
        return "(partner settings are not visible to us)"
    a_env = {line.id.rsplit("/", 1)[1]: line for line in first.lines if "/env/" in line.id}
    b_env = {line.id.rsplit("/", 1)[1]: line for line in second.lines if "/env/" in line.id}
    keys = sorted(k for k in set(a_env) | set(b_env) if _text(a_env.get(k)) != _text(b_env.get(k)))
    rows = [f"{key}: {first.id} {_value(a_env.get(key))} vs {second.id} {_value(b_env.get(key))}" for key in keys]
    return "\n".join(rows) or "(same settings)"


def _text(line: Line | None) -> str | None:
    return None if line is None else line.text


def _value(line: Line | None) -> str:
    if line is None:
        return "(unset)"
    return f"[{line.id}] {line.text.split('=', 1)[1]}"
