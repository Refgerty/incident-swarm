"""Postmortem draft built from one ticket report and its audit events (task T9).

Pure: the renderer reads its inputs and returns markdown. It never posts anything; a person
reviews the draft first.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta

from .fleet import host_health
from .model import ActionResult, Fleet
from .orchestrator import TicketReport
from .postmortem_text import (
    CUSTOMER_IMPACT,
    DEFAULT_CUSTOMER_IMPACT,
    DEFAULT_INTERNAL_CAUSE,
    INTERNAL_CAUSE,
    apps_line,
    approval_text,
    count,
    followup_summary,
    seconds_text,
    table_cell,
    time_label,
    waves_text,
)

OPENED_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
TIME_FORMAT = "%H:%M"
DATE_FORMAT = "%Y-%m-%d"
EVIDENCE_SHOWN = 3
FOLLOWUPS_SHOWN = 10
BATCHES_SHOWN = 25
UNKNOWN_REGION = "all regions"
BOUNDARY_EVENTS = frozenset({"approval", "canary", "ticket_done"})
WAVE_END_EVENTS = frozenset({"canary", "batch", "ticket_done"})
Row = tuple[float, str, bool]  # (seconds, text, is_batch_row)


def render_postmortem(
    report: TicketReport,
    events: Sequence[Mapping[str, object]],
    before: Fleet,
    after: Fleet,
    opened_at: str,
) -> str:
    """Markdown postmortem draft for one ticket. Pure: reads its inputs, returns text."""
    ticket_events = _ticket_events(report.ticket.id, events)
    sections = (
        _header(report),
        _summary(report, ticket_events, after),
        _impact(report, before),
        _timeline(report, ticket_events),
        _evidence(report),
        _actions(report.results),
        _followups(report.results),
        _status_page(report, before, opened_at),
        _incident_log(report, ticket_events, before, opened_at),
    )
    return "\n".join(line for section in sections for line in section) + "\n"


def _header(report: TicketReport) -> tuple[str, ...]:
    return (
        f"# Postmortem draft: {report.ticket.id}: {report.ticket.title}",
        "",
        "> Draft written by the incident swarm from its audit log. "
        "A person reviews it before anything is posted.",
        "",
    )


def _summary(
    report: TicketReport, events: Sequence[Mapping[str, object]], after: Fleet
) -> tuple[str, ...]:
    healthy = sum(1 for name in report.hosts if _healthy(after, name))
    return (
        "## Summary",
        "",
        f"- Status: {report.status}",
        f"- Root cause: {report.root_cause or 'not found'}",
        f"- {count(len(report.hosts), 'affected host')} ({healthy} healthy afterwards)",
        f"- {time_label(report.status)}: {report.seconds:.2f} s",
        f"- Agents: {report.agents}, model calls: {report.llm_calls}, tokens: {report.tokens}",
        f"- Human decisions: {_human_decisions(events)}",
        "",
    )


def _impact(report: TicketReport, before: Fleet) -> tuple[str, ...]:
    names = _affected(report)
    if not names:
        return ("## Impact", "", "No affected hosts.", "")
    regions = sorted({region for name in names if (region := _host_region(before, name))})
    machines = tuple(machine for name in names for machine in _machines(before, name))
    states = Counter(machine.state for machine in machines)
    apps = sorted({machine.app for machine in machines})
    volumes = sum(1 for machine in machines if machine.volume)
    return (
        "## Impact",
        "",
        f"- Regions: {', '.join(regions) or 'unknown'}",
        f"- Machines: {states['started']} started, {states['stopped']} stopped, "
        f"{states['pending']} pending",
        f"- Machines with local volumes: {volumes}",
        apps_line(apps),
        "",
    )


def _timeline(report: TicketReport, events: Sequence[Mapping[str, object]]) -> tuple[str, ...]:
    rows = _truncate_batches(_timeline_rows(report, events))
    body = tuple(f"| {seconds_text(moment)} | {table_cell(text)} |" for moment, text, _ in rows)
    return ("## Timeline", "", "| t (s) | event |", "| --- | --- |", *body, "")


def _timeline_rows(report: TicketReport, events: Sequence[Mapping[str, object]]) -> list[Row]:
    rows: list[Row] = [(0.0, f"ticket opened: {report.ticket.title}", False)]
    investigated = False
    for index, event in enumerate(events):
        name = event.get("event")
        if not investigated and name in BOUNDARY_EVENTS:
            rows.append((_t(event), _investigation_text(report), False))
            investigated = True
        if name == "plan":
            scope, scouts = _int(event.get("scope")), _int(event.get("scouts"))
            text = f"plan: {count(scope, 'host')} in scope, {count(scouts, 'scout')}"
            rows.append((_t(event), text, False))
        elif name == "approval":
            text = f"approval for {event.get('action')}: {approval_text(event.get('approved'))}"
            rows.append((_t(event), text, False))
        elif name == "canary":
            rows.append(_canary_row(event, events, index))
        elif name == "batch":
            rows.append(_batch_row(event, events, index))
        elif name == "ticket_done":
            rows.append((_t(event), f"ticket done: {event.get('status')}", False))
    return rows


def _canary_row(
    event: Mapping[str, object], events: Sequence[Mapping[str, object]], index: int
) -> Row:
    host = event.get("host")
    result = next(
        (
            later
            for later in events[index + 1 :]
            if later.get("event") == "action_result" and later.get("host") == host
        ),
        None,
    )
    action = event.get("action")
    if result is None:
        return (_t(event), f"canary: {action} on {host}: not run", False)
    outcome = "verified" if result.get("verified") else "rolled back"
    return (_t(result), f"canary: {action} on {host}: {outcome}", False)


def _batch_row(
    event: Mapping[str, object], events: Sequence[Mapping[str, object]], index: int
) -> Row:
    results = _results_in_wave(events, index)
    text = (
        f"batch {event.get('index')}: {count(len(results), 'host')}, "
        f"{_flagged(results, 'verified')} verified, "
        f"{_flagged(results, 'rolled_back')} rolled back"
    )
    moment = _t(results[-1]) if results else _t(event)
    return (moment, text, True)


def _results_in_wave(
    events: Sequence[Mapping[str, object]], index: int
) -> list[Mapping[str, object]]:
    stop = next(
        (
            later
            for later in range(index + 1, len(events))
            if events[later].get("event") in WAVE_END_EVENTS
        ),
        len(events),
    )
    return [event for event in events[index + 1 : stop] if event.get("event") == "action_result"]


def _truncate_batches(rows: list[Row]) -> list[Row]:
    positions = [index for index, row in enumerate(rows) if row[2]]
    if len(positions) <= BATCHES_SHOWN:
        return rows
    cut = positions[BATCHES_SHOWN - 1]
    hidden = len(positions) - BATCHES_SHOWN
    summary: Row = (rows[cut][0], f"... {hidden} more batches", False)
    rest = [row for index, row in enumerate(rows) if index > cut and not row[2]]
    return rows[: cut + 1] + [summary] + rest


def _evidence(report: TicketReport) -> tuple[str, ...]:
    cited = (ref for finding in report.findings for ref in finding.evidence)
    refs = tuple(dict.fromkeys(cited))[:EVIDENCE_SHOWN]
    lines = ["## Root cause and evidence", ""]
    lines += [f'- `{ref.id}`: "{ref.quote}"' for ref in refs] if refs else ["No verified findings."]
    lines.append("")
    return tuple(lines)


def _actions(results: Sequence[ActionResult]) -> tuple[str, ...]:
    if not results:
        return ("## What the swarm did", "", "No actions were run.", "")
    groups = _grouped(results)
    lines = [
        "## What the swarm did",
        "",
        "| action | hosts | level | verified | rolled back |",
        "| --- | --- | --- | --- | --- |",
        *(
            f"| {action} | {len(group)} | {level} | {_verified(group)} | {_rolled_back(group)} |"
            for (action, level), group in groups.items()
        ),
        "",
    ]
    return tuple(lines)


def _grouped(results: Sequence[ActionResult]) -> dict[tuple[str, str], list[ActionResult]]:
    groups: dict[tuple[str, str], list[ActionResult]] = {}
    for result in results:
        groups.setdefault((result.proposal.action, result.level), []).append(result)
    return groups


def _followups(results: Sequence[ActionResult]) -> tuple[str, ...]:
    notes = tuple((result.proposal.host, result.followup) for result in results if result.followup)
    if not notes:
        return ("## Follow-ups for people", "", "None.", "")
    shown = [f"- {host}: {followup}" for host, followup in notes[:FOLLOWUPS_SHOWN]]
    if (hidden := len(notes) - FOLLOWUPS_SHOWN) > 0:
        shown.append(f"- ... and {hidden} more")
    return ("## Follow-ups for people", "", *shown, "")


def _status_page(report: TicketReport, before: Fleet, opened_at: str) -> tuple[str, ...]:
    region = _status_region(report, before)
    start, end = _window(opened_at, report.seconds)
    impact = CUSTOMER_IMPACT.get(report.root_cause or "", DEFAULT_CUSTOMER_IMPACT)
    if report.status.startswith("resolved_"):
        line = (
            f"**Resolved**: {impact} in {region} between {start} and {end} UTC. "
            "We fixed it on all affected hosts and keep monitoring."
        )
    elif report.status == "partially_resolved":
        line = (
            f"**Monitoring**: {impact} in {region} since {start} UTC. "
            "Most affected systems are fixed; engineers are working on the rest."
        )
    else:
        line = (
            f"**Investigating**: {impact} in {region} since {start} UTC. "
            "Engineers are working on it."
        )
    return ("## Status page draft", "", line, "")


def _incident_log(
    report: TicketReport,
    events: Sequence[Mapping[str, object]],
    before: Fleet,
    opened_at: str,
) -> tuple[str, ...]:
    date = datetime.strptime(opened_at, OPENED_FORMAT).strftime(DATE_FORMAT)
    start, end = _window(opened_at, report.seconds)
    region = _status_region(report, before)
    cause = INTERNAL_CAUSE.get(report.root_cause or "", DEFAULT_INTERNAL_CAUSE)
    executed = _executed_actions(report.results)
    if report.root_cause is None:
        text = f"{date} {start} UTC, {region}: the swarm found no verified root cause; handed to people."
    elif not executed:
        text = (
            f"{date} {start} UTC, {region}: {cause} on {len(report.hosts)} host(s). "
            f"No action ran (status {report.status}); handed to people."
        )
    else:
        text = (
            f"{date} {start}-{end} UTC, {region}: {cause} on {len(report.hosts)} host(s). "
            f"The swarm ran {' and '.join(executed)} on {_executed_hosts(report.results)} host(s) "
            f"({waves_text(_batch_count(events))}): {_verified(report.results)} verified, "
            f"{_rolled_back(report.results)} rolled back, "
            f"{_human_decisions(events)} human decisions. {followup_summary(report.results)}"
        )
    return ("## Incident log draft", "", text, "")


def _window(opened_at: str, seconds: float) -> tuple[str, str]:
    moment = datetime.strptime(opened_at, OPENED_FORMAT)
    end = _ceil_minute(moment + timedelta(seconds=seconds))
    return moment.strftime(TIME_FORMAT), end.strftime(TIME_FORMAT)


def _ceil_minute(moment: datetime) -> datetime:
    floor = moment.replace(second=0, microsecond=0)
    return floor if moment == floor else floor + timedelta(minutes=1)


def _status_region(report: TicketReport, before: Fleet) -> str:
    if report.ticket.region:
        return report.ticket.region
    regions = [region for name in _affected(report) if (region := _host_region(before, name))]
    if not regions:
        return UNKNOWN_REGION
    return Counter(regions).most_common(1)[0][0]


def _executed_hosts(results: Sequence[ActionResult]) -> int:
    return len({result.proposal.host for result in results if result.executed})


def _int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _executed_actions(results: Sequence[ActionResult]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(result.proposal.action for result in results if result.executed))


def _human_decisions(events: Sequence[Mapping[str, object]]) -> int:
    return sum(
        1
        for event in events
        if event.get("event") == "approval" and event.get("approved") is not None
    )


def _batch_count(events: Sequence[Mapping[str, object]]) -> int:
    return sum(1 for event in events if event.get("event") == "batch")


def _flagged(events: Sequence[Mapping[str, object]], key: str) -> int:
    return sum(1 for event in events if event.get(key))


def _verified(results: Sequence[ActionResult]) -> int:
    return sum(1 for result in results if result.verified)


def _rolled_back(results: Sequence[ActionResult]) -> int:
    return sum(1 for result in results if result.rolled_back)


def _investigation_text(report: TicketReport) -> str:
    return (
        f"investigation done: {count(len(report.findings), 'finding')} verified, "
        f"{len(report.rejected)} rejected, root cause {report.root_cause or 'not found'} "
        f"on {count(len(report.hosts), 'host')}"
    )


def _ticket_events(
    ticket_id: str, events: Sequence[Mapping[str, object]]
) -> tuple[Mapping[str, object], ...]:
    return tuple(event for event in events if event.get("ticket") in (None, ticket_id))


def _t(event: Mapping[str, object]) -> float:
    value = event.get("t", 0.0)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    return float(value)


def _affected(report: TicketReport) -> tuple[str, ...]:
    return report.hosts or report.ticket.hint_hosts


def _host_region(fleet: Fleet, name: str) -> str | None:
    try:
        return fleet.host(name).region
    except KeyError:
        return None


def _machines(fleet: Fleet, name: str) -> tuple[object, ...]:
    try:
        return fleet.host(name).machines
    except KeyError:
        return ()


def _healthy(fleet: Fleet, name: str) -> bool:
    try:
        return host_health(fleet, name) == ()
    except KeyError:
        return False
