"""Wait for alerts in Grafana, run one ticket at a time, write each outcome back.

An alert is handled once while it stays active: what the swarm could not fix belongs to a person, not to
a second run. Alerts that fired while a ticket ran belong to that ticket, because it ends with a look at
every machine. An alert that went away and fires again is a new one. ``max_tickets`` ends the watch, so
an alert that comes and goes all night cannot spend the whole model budget.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

from .chaos import alert_text
from .flyapi import FlyAPI, FlyError
from .grafana import Alert, Grafana, outcome_text, ticket_text
from .lab import LabState
from .swarm import LiveReport

Handle = Callable[[str, LabState, int], tuple[LiveReport, str]]  # (ticket, lab, number) -> report, its name
Say = Callable[[str], None]


@dataclass(frozen=True)
class WatchConfig:
    every_s: float = 15.0
    max_tickets: int = 5
    once: bool = False  # one look; a Grafana that does not answer is then an error


def watch(grafana: Grafana, api: FlyAPI, lab_of: Callable[[], LabState], handle: Handle, config: WatchConfig,
          say: Say = print, pause: Callable[[float], None] = time.sleep) -> None:
    handled: frozenset[str] = frozenset()
    tickets = 0
    while True:
        lab = lab_of()
        active = _look(grafana, lab, config, say)
        new = tuple(alert for alert in active if alert.key not in handled)
        if new and tickets == config.max_tickets:
            say(f"limit of {tickets} tickets reached: the watch ends, a person takes over")
            return
        if new:
            tickets += 1
            _ticket(grafana, api, lab, new, handle, tickets, say)
            ended = time.time()
            after = _look(grafana, lab, config, say)
            handled |= {alert.key for alert in active}  # whatever its start says: Grafana's clock may be ahead
            handled |= {alert.key for alert in after if alert.since <= ended}
        if config.once:
            return
        pause(config.every_s)


def _look(grafana: Grafana, lab: LabState, config: WatchConfig, say: Say) -> tuple[Alert, ...]:
    """The alerts of now. A Grafana that does not answer is reported, and asked again at the next look."""
    try:
        return grafana.alerts(lab)
    except FlyError as exc:
        if config.once:
            raise
        say(f"no answer from Grafana: {exc}")
        return ()


def _ticket(grafana: Grafana, api: FlyAPI, lab: LabState, alerts: tuple[Alert, ...], handle: Handle, number: int,
            say: Say) -> None:
    started = time.time()
    report, name = handle(ticket_text(alert_text(api, lab), alerts), lab, number)
    text = outcome_text(report, lab, name)
    say(text)
    try:
        grafana.annotate(started, time.time(), report.status, text)
    except FlyError as exc:  # the report is on disk; the ticket must not run again for this
        say(f"not written to Grafana: {exc}")
