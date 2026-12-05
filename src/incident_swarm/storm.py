"""One swarm per alert storm: fold per-host alerts into groups, then run one swarm per group
(task T10).

When one fault hits many hosts, monitoring fires one alert per host. ``group_alerts`` folds the
alerts that share a signature -- the regions and health problems the monitoring system sees --
into one ticket per group; ``handle_storm`` runs one ``handle_ticket`` swarm per group, so the
swarm scouts every host once, rolls the fix out behind one canary and pages people once.
"""

from __future__ import annotations

import random
import time
from collections.abc import Sequence
from dataclasses import dataclass

from .audit import AuditLog
from .bench import NOW
from .faults import FAULT_ACTION, inject, make_ticket
from .fleet import REGIONS, build_fleet, host_health
from .model import Fleet, GroundTruth, Ticket
from .orchestrator import (
    RESOLVED_AUTO,
    RESOLVED_WITH_APPROVAL,
    TicketReport,
    handle_ticket,
)
from .policy import Approver, Ladder
from .swarm_base import LLMFactory, SwarmConfig

GROUPED = "grouped"  # status of an alert folded into another ticket
_RESOLVED = (RESOLVED_AUTO, RESOLVED_WITH_APPROVAL)


@dataclass(frozen=True)
class AlertGroup:
    """One swarm's worth of alerts: the ticket the swarm handles and the alerts folded into it."""

    signature: str | None  # None: the alert is handled alone
    parent: Ticket  # the ticket the swarm handles
    children: tuple[Ticket, ...]  # the other alerts of the group, in arrival order


@dataclass(frozen=True)
class StormOutcome:
    """What one group of the storm produced."""

    group: AlertGroup
    report: TicketReport


@dataclass(frozen=True)
class StormSummary:
    """The whole storm, aggregated across every swarm it started."""

    alerts: int
    swarms: int
    agents: int
    llm_calls: int
    tokens: int
    executed: int  # action results with executed == True
    rolled_back: int  # action results with rolled_back == True
    hosts: int  # distinct hint hosts of all alerts
    healthy_after: int  # of those, hosts with host_health(after, name) == ()
    human_decisions: int  # "approval" events of this call whose `approved` is not None
    for_people: int  # swarms whose status is not resolved_auto or resolved_with_approval
    seconds: float  # wall time of the whole call (time.monotonic())


def alert_signature(ticket: Ticket, fleet: Fleet) -> str | None:
    """The signature monitoring sees for an alert, or ``None`` when it cannot be grouped.

    The signature is ``"{regions}|{problems}"`` over the ticket's hint hosts that exist in the
    fleet; it is ``None`` when no hint host exists or when every hint host is healthy.
    """
    known = frozenset(fleet.names())
    hosts = tuple(name for name in ticket.hint_hosts if name in known)
    if not hosts:
        return None
    problems = sorted({problem for host in hosts for problem in host_health(fleet, host)})
    if not problems:
        return None
    regions = sorted({fleet.host(host).region for host in hosts})
    return f"{','.join(regions)}|{','.join(problems)}"


def group_alerts(tickets: Sequence[Ticket], fleet: Fleet) -> tuple[AlertGroup, ...]:
    """Fold alerts with the same signature into one group, in the order of their first alert."""
    buckets: list[tuple[str | None, list[Ticket]]] = []
    for ticket in tickets:
        signature = alert_signature(ticket, fleet)
        if signature is None:
            buckets.append((None, [ticket]))
            continue
        for existing, members in buckets:
            if existing == signature:
                members.append(ticket)
                break
        else:
            buckets.append((signature, [ticket]))
    return tuple(_group(signature, members) for signature, members in buckets)


def _group(signature: str | None, members: Sequence[Ticket]) -> AlertGroup:
    """The group of one signature; a group with children gets a new parent built from its first."""
    first = members[0]
    if len(members) == 1:
        return AlertGroup(signature, first, ())
    return AlertGroup(signature, _parent(signature, members), tuple(members[1:]))


def _parent(signature: str | None, members: Sequence[Ticket]) -> Ticket:
    """The ticket one swarm handles for a whole group: every hint host, one shared region."""
    first = members[0]
    hint_hosts = tuple(dict.fromkeys(host for ticket in members for host in ticket.hint_hosts))
    regions = (signature or "").split("|", 1)[0].split(",")
    region = regions[0] if len(regions) == 1 else first.region
    title = f"{first.title} (+{len(members) - 1} grouped alerts)"
    return Ticket(
        id=first.id,
        title=title,
        description=first.description,
        hint_hosts=hint_hosts,
        region=region,
    )


def handle_storm(
    tickets: Sequence[Ticket],
    fleet: Fleet,
    llm_factory: LLMFactory,
    ladder: Ladder,
    approver: Approver,
    config: SwarmConfig,
    audit: AuditLog,
    *,
    group: bool = True,
) -> tuple[Fleet, tuple[StormOutcome, ...], StormSummary, Ladder]:
    """Run one swarm per alert group; return the fleet, the outcomes, the summary and the ladder.

    The fleet and the ladder carry forward from one group to the next. Grouping is skipped with
    ``group=False``, which makes every alert its own swarm (the behavior grouping replaces).
    """
    started = time.monotonic()
    first_event = len(audit.events())
    groups = (
        group_alerts(tickets, fleet)
        if group
        else tuple(AlertGroup(None, ticket, ()) for ticket in tickets)
    )
    outcomes: list[StormOutcome] = []
    current = fleet
    for item in groups:
        current, report, ladder = handle_ticket(
            item.parent, current, llm_factory, ladder, approver, config, audit
        )
        for child in item.children:
            audit.record(
                "alert_grouped",
                ticket=child.id,
                parent=item.parent.id,
                signature=item.signature,
            )
        outcomes.append(StormOutcome(item, report))
    summary = _summarize(
        tickets, tuple(outcomes), current, audit, first_event, time.monotonic() - started
    )
    return current, tuple(outcomes), summary, ladder


def _summarize(
    tickets: Sequence[Ticket],
    outcomes: tuple[StormOutcome, ...],
    fleet: Fleet,
    audit: AuditLog,
    first_event: int,
    seconds: float,
) -> StormSummary:
    """Aggregate the storm; ``human_decisions`` counts only events appended during this call."""
    results = tuple(result for outcome in outcomes for result in outcome.report.results)
    hosts = tuple(dict.fromkeys(host for ticket in tickets for host in ticket.hint_hosts))
    known = frozenset(fleet.names())
    decisions = [
        event for event in audit.events()[first_event:] if event["event"] == "approval"
    ]
    return StormSummary(
        alerts=len(tickets),
        swarms=len(outcomes),
        agents=sum(outcome.report.agents for outcome in outcomes),
        llm_calls=sum(outcome.report.llm_calls for outcome in outcomes),
        tokens=sum(outcome.report.tokens for outcome in outcomes),
        executed=sum(1 for result in results if result.executed),
        rolled_back=sum(1 for result in results if result.rolled_back),
        hosts=len(hosts),
        healthy_after=sum(
            1 for host in hosts if host in known and host_health(fleet, host) == ()
        ),
        human_decisions=sum(1 for event in decisions if event.get("approved") is not None),
        for_people=sum(1 for outcome in outcomes if outcome.report.status not in _RESOLVED),
        seconds=seconds,
    )


def storm_scenario(
    hosts: int, kind: str, alerts: int, seed: int, region: str | None = None
) -> tuple[Fleet, tuple[Ticket, ...]]:
    """A fleet with ``kind`` injected into ``alerts`` worker hosts of one region, and one alert each."""
    target = REGIONS[0] if region is None else region
    fleet = build_fleet(hosts, seed)
    pool = tuple(
        host.name for host in fleet.hosts if host.region == target and host.role == "worker"
    )
    if len(pool) < alerts:
        raise ValueError(
            f"region {target!r} has {len(pool)} worker hosts; cannot make {alerts} alerts"
        )
    affected = pool[:alerts]
    fleet, _truth = inject(fleet, kind, affected, random.Random(seed), NOW)
    tickets = tuple(
        make_ticket(
            f"A-{index:03d}",
            GroundTruth(kind, (host,), FAULT_ACTION[kind]),
            fleet,
            random.Random(f"{seed}|{host}"),
        )
        for index, host in enumerate(affected, start=1)
    )
    return fleet, tickets


def render_storm_table(grouped: StormSummary, ungrouped: StormSummary) -> str:
    """Markdown table comparing the grouped run with the one-swarm-per-alert run."""
    rows = (
        ("alerts", grouped.alerts, ungrouped.alerts),
        ("swarms", grouped.swarms, ungrouped.swarms),
        ("agents", grouped.agents, ungrouped.agents),
        ("model calls", grouped.llm_calls, ungrouped.llm_calls),
        ("tokens", grouped.tokens, ungrouped.tokens),
        ("actions executed", grouped.executed, ungrouped.executed),
        ("rolled back", grouped.rolled_back, ungrouped.rolled_back),
        (
            "hosts healthy after",
            f"{grouped.healthy_after}/{grouped.hosts}",
            f"{ungrouped.healthy_after}/{ungrouped.hosts}",
        ),
        ("human decisions", grouped.human_decisions, ungrouped.human_decisions),
        ("tickets for people", grouped.for_people, ungrouped.for_people),
        ("seconds", f"{grouped.seconds:.2f}", f"{ungrouped.seconds:.2f}"),
    )
    lines = (
        "| | grouped | one swarm per alert |",
        "|---|---|---|",
        *(f"| {name} | {left} | {right} |" for name, left, right in rows),
    )
    return "\n".join(lines) + "\n"


def group_lines(outcomes: Sequence[StormOutcome]) -> tuple[str, ...]:
    """One line per swarm of the grouped run: parent id, status, how many alerts it folded in."""
    return tuple(
        f"- {outcome.group.parent.id}: {outcome.report.status}, "
        f"{len(outcome.group.children)} alerts grouped"
        for outcome in outcomes
    )
