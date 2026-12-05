"""Markdown renderings of one ticket report and of a benchmark summary (SPEC "report.py")."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from .model import ActionResult
from .orchestrator import TicketReport
from .policy import Ladder

TOP_EVIDENCE = 5
HOSTS_SHOWN = 10
AUTONOMY_BLOCK = 10  # tickets per point of the autonomy curve
_LADDER_COLUMNS = ("action", "level", "streak", "promotions", "demotions")
_SCALE_COLUMNS = (
    "affected",
    "agents",
    "llm_calls",
    "llm_errors",
    "tokens",
    "seconds",
    "fixed",
    "status",
    "cost_usd",
)
_ACTION_COLUMNS = (
    "#",
    "action",
    "host",
    "level",
    "approved",
    "executed",
    "verified",
    "rolled back",
    "reason",
)


def render_ticket_report(report: TicketReport) -> str:
    """Status, root cause, hosts, top evidence, actions table, guardrail counts and cost."""
    sections = (
        _summary(report),
        _evidence(report),
        _actions(report.results),
        _followups(report.results),
        _notes(report.notes),
    )
    return "\n".join(line for section in sections for line in section) + "\n"


def render_bench_summary(summary: Mapping[str, object]) -> str:
    """Two-column markdown table, one row per summary key, in the mapping's order."""
    rows = tuple(_row((key, _value(value))) for key, value in summary.items())
    return "\n".join((_row(("metric", "value")), _row(("---", "---")), *rows)) + "\n"


def render_bench_report(summary: Mapping[str, object], ladder: Ladder) -> str:
    """summary.md: caveats, the summary table, the autonomy curve and the final ladder."""
    curve = summary.get("autonomy_curve") or []
    points = " -> ".join(f"{_value(point)}%" for point in curve) or "none"  # type: ignore[union-attr]
    lines = (
        "# Bench summary",
        "",
        *_caveats(summary),
        render_bench_summary(summary).rstrip("\n"),
        "",
        "## Autonomy curve",
        "",
        f"Tickets resolved with no human decision, per block of {AUTONOMY_BLOCK} tickets: "
        f"{points}{_partial_block(summary, curve)}",
        "",
        "## Autonomy ladder",
        "",
        render_ladder(ladder).rstrip("\n"),
    )
    return "\n".join(lines) + "\n"


def _partial_block(summary: Mapping[str, object], curve: object) -> str:
    """Name the size of a last block that is shorter than AUTONOMY_BLOCK tickets."""
    tickets = summary.get("tickets")
    if not curve or not isinstance(tickets, int):
        return ""
    rest = tickets % AUTONOMY_BLOCK
    if not rest:
        return ""
    return f" (the last block has {rest} ticket{'' if rest == 1 else 's'})"


def render_ladder(ladder: Ladder) -> str:
    """One row per action: current level, streak of clean approvals, promotions, demotions."""
    rows = tuple(
        _row((name, entry.level, str(entry.streak), str(entry.promotions), str(entry.demotions)))
        for name, entry in ladder.entries
    )
    divider = tuple("---" for _ in _LADDER_COLUMNS)
    return "\n".join((_row(_LADDER_COLUMNS), _row(divider), *rows)) + "\n"


def render_scale_table(rows: Sequence[Mapping[str, object]]) -> str:
    """One row per incident size, with a caption naming the backend and the latency model."""
    if not rows:
        return "No incidents were run.\n"
    first = rows[0]
    latency = first.get("sim_latency_s") or 0
    timing = (
        f"simulated latency {_value(latency)} s per LLM call" if latency else "no simulated latency"
    )
    caption = f"llm={first.get('llm')}, parallelism={first.get('parallelism')}, {timing}"
    divider = tuple("---" for _ in _SCALE_COLUMNS)
    body = tuple(_row(tuple(_value(row.get(column)) for column in _SCALE_COLUMNS)) for row in rows)
    return "\n".join((caption, "", _row(_SCALE_COLUMNS), _row(divider), *body)) + "\n"


def _caveats(summary: Mapping[str, object]) -> tuple[str, ...]:
    lines: tuple[str, ...] = ()
    if summary.get("llm") == "scripted":
        lines += (
            "> Scripted brain: these numbers measure the guardrails and the orchestration, "
            "not model quality. Token counts are estimates.",
            "",
        )
    latency = summary.get("sim_latency_s") or 0
    if latency:
        lines += (
            f"> Simulated latency: {_value(latency)} s per LLM call "
            "(a model of latency, not a measurement).",
            "",
        )
    return lines


def _summary(report: TicketReport) -> tuple[str, ...]:
    rollbacks = sum(1 for result in report.results if result.rolled_back)
    decisions = len({r.proposal.action for r in report.results if r.approved is not None})
    return (
        f"# {report.ticket.id}: {report.ticket.title}",
        "",
        f"- Status: **{report.status}**",
        f"- Root cause: {report.root_cause or 'not found'}",
        f"- Hosts ({len(report.hosts)}): {_hosts(report.hosts)}",
        f"- Guardrails: {_count(len(report.rejected), 'rejected claim')}, "
        f"{_count(rollbacks, 'rollback')}, {_count(decisions, 'approval decision')}",
        f"- Cost: {_count(report.agents, 'agent')}, {_count(report.llm_calls, 'LLM call')}, "
        f"{_count(report.tokens, 'token')}, {report.seconds:.2f} s",
        "",
    )


def _hosts(hosts: Sequence[str]) -> str:
    if not hosts:
        return "none"
    shown = ", ".join(hosts[:HOSTS_SHOWN])
    hidden = len(hosts) - HOSTS_SHOWN
    return f"{shown}, ... (+{hidden} more)" if hidden > 0 else shown


def _evidence(report: TicketReport) -> tuple[str, ...]:
    refs = tuple(
        dict.fromkeys((ref.id, ref.quote) for finding in report.findings for ref in finding.evidence)
    )[:TOP_EVIDENCE]
    if not refs:
        return ("## Evidence", "", "No verified evidence.", "")
    lines = tuple(f'- `{ref_id}`: "{quote}"' for ref_id, quote in refs)
    return ("## Evidence", "", *lines, "")


def _actions(results: Sequence[ActionResult]) -> tuple[str, ...]:
    if not results:
        return ("## Actions", "", "No actions were run.", "")
    header = (_row(_ACTION_COLUMNS), _row(tuple("---" for _ in _ACTION_COLUMNS)))
    rows = tuple(_row(_cells(index, result)) for index, result in enumerate(results, start=1))
    return ("## Actions", "", *header, *rows, "")


def _cells(index: int, result: ActionResult) -> tuple[str, ...]:
    return (
        str(index),
        result.proposal.action,
        result.proposal.host,
        result.level,
        "-" if result.approved is None else _yes_no(result.approved),
        _yes_no(result.executed),
        _yes_no(result.verified),
        _yes_no(result.rolled_back),
        result.reason,
    )


def _followups(results: Sequence[ActionResult]) -> tuple[str, ...]:
    """What people still have to do after verified fixes, one line per host."""
    pending = tuple(result for result in results if result.followup)
    if not pending:
        return ()
    shown = tuple(f"- {r.proposal.host}: {r.followup}" for r in pending[:HOSTS_SHOWN])
    hidden = len(pending) - HOSTS_SHOWN
    more = (f"- ... and {hidden} more",) if hidden > 0 else ()
    return ("## Follow-ups for people", "", *shown, *more, "")


def _notes(notes: Sequence[str]) -> tuple[str, ...]:
    if not notes:
        return ()
    return ("## Notes", "", *(f"- {note}" for note in notes), "")


def _row(cells: Sequence[str]) -> str:
    return "| " + " | ".join(_cell(cell) for cell in cells) + " |"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _value(value: object) -> str:
    if isinstance(value, bool):
        return _yes_no(value)
    if isinstance(value, float):
        return _number(value)
    if isinstance(value, (list, tuple)):
        return ", ".join(_value(item) for item in value)
    return "-" if value is None else str(value)


def _number(value: float) -> str:
    if abs(value) >= 1000:
        return f"{value:.0f}"
    text = f"{value:.2f}" if abs(value) >= 1 else f"{value:.6f}"
    return text.rstrip("0").rstrip(".") or "0"


def _yes_no(flag: bool) -> str:
    return "yes" if flag else "no"


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"
