"""Grafana at both ends of a ticket: its active alerts start one, and the outcome goes back as an annotation.

The words of an alert never reach an agent. Labels and annotations can repeat a log line (a Loki rule
grouped by path, a summary with ``{{ $labels.msg }}``), and a log line can be written by an attacker. So
code reads two things from an alert: which machines of the lab it names, and since when it fires.
The annotation is written from typed fields for the same reason: no log text, no model's prose.

Nothing here listens for calls from outside. The alerts are asked for, so there is no endpoint to
protect, and silencing an alert in Grafana keeps the swarm away from it.
"""

from __future__ import annotations

import os
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from .flyapi import FlyError
from .httpjson import base_url, call
from .lab import LabState
from .observe import epoch
from .swarm import AWAITING, RESOLVED, LiveReport

ALERTS = "/api/alertmanager/grafana/api/v2/alerts?active=true&silenced=false&inhibited=false"
TAG = "incident-swarm"
IDS_NAMED = 10


@dataclass(frozen=True)
class Alert:
    key: str  # one firing of one rule: the same rule firing again later is another alert
    since: float  # epoch seconds
    machines: tuple[str, ...]


@dataclass(frozen=True)
class Grafana:
    url: str
    auth: str = field(default="", repr=False)  # the Authorization header; "" sends none

    def __post_init__(self) -> None:
        object.__setattr__(self, "url", base_url(self.url))

    def alerts(self, lab: LabState) -> tuple[Alert, ...]:
        """The active alerts that name a machine of ``lab``."""
        return alerts_on(call("GET", self.url + ALERTS, auth=self.auth), lab)

    def annotate(self, start: float, end: float, status: str, text: str) -> None:
        """Mark the time from ``start`` to ``end`` (epoch seconds) on every graph that shows the tag."""
        call("POST", f"{self.url}/api/annotations", auth=self.auth, body={
            "time": int(start * 1000), "timeEnd": int(end * 1000), "tags": [TAG, status], "text": text})


def from_environment(url: str) -> Grafana:
    token = os.environ.get("GRAFANA_TOKEN", "")
    return Grafana(url, f"Bearer {token}" if token else "")


def alerts_on(answer: object, lab: LabState) -> tuple[Alert, ...]:
    """The alerts of ``answer`` that are active, not silenced, not inhibited and name a machine of
    ``lab`` by its id or name, under any label. Only the lab's own ids are kept from them."""
    if not isinstance(answer, list):
        raise FlyError("Grafana's answer is not a list of alerts")
    known = {**{m.name: m.id for m in lab.machines}, **{m.id: m.id for m in lab.machines}}
    found = []
    for item in answer:
        fields = item if isinstance(item, Mapping) else {}
        machines = tuple(sorted({known[v] for v in _mapping(fields.get("labels")).values() if v in known}))
        if machines and _active(_mapping(fields.get("status"))):
            starts = str(fields.get("startsAt", ""))
            found.append(Alert(f"{fields.get('fingerprint', '')}@{starts}", epoch(starts), machines))
    return tuple(found)


def ticket_text(text: str, alerts: Sequence[Alert]) -> str:
    """``text`` (what code sees of the machines) and what Grafana adds: how many alerts, since when, on which machines."""
    ids = sorted({machine for alert in alerts for machine in alert.machines})
    since = datetime.fromtimestamp(min(alert.since for alert in alerts), UTC).strftime("%H:%M:%SZ")
    more = f" and {len(ids) - IDS_NAMED} more" if len(ids) > IDS_NAMED else ""
    return (f"{text} Grafana has {_count(len(alerts), 'active alert')} about {_count(len(ids), 'machine')} "
            f"since {since}: {', '.join(ids[:IDS_NAMED])}{more}.")


def outcome_text(report: LiveReport, lab: LabState, name: str) -> str:
    """The outcome for the people who look at the graph."""
    group = {m.id: m.group for m in lab.machines}
    causes = Counter(f"{f.kind} on {group.get(f.machine, '?')}" for f in report.findings if f.verdict == "faulty")
    ran = Counter(r.action.action for r in report.results if r.executed)
    asked = Counter(r.action.action for r in report.results if not r.executed)
    undone = sum(1 for r in report.results if r.undone)
    return "\n".join([
        f"{TAG}: {report.status}. Machines failing before: {len(report.sick_before)}, after: {len(report.sick_after)}.",
        *([f"Cause: {', '.join(cause for cause, _ in causes.most_common(3))}."] if causes else []),
        *([f"Done: {_listed(ran)}" + (f"; undone: {undone}." if undone else ".")] if ran else []),
        *([f"Proposed, waits for a person: {_listed(asked)}."] if report.status == AWAITING and asked else []),
        *(["A person has to look."] if report.status not in (RESOLVED, AWAITING) and report.sick_after else []),
        *([f"Prompt injections found in the logs: {len(report.security)}."] if report.security else []),
        f"Report: {name}"])


def _active(status: Mapping[str, object]) -> bool:
    return status.get("state") == "active" and not status.get("silencedBy") and not status.get("inhibitedBy")


def _mapping(value: object) -> Mapping[str, object]:
    return value if isinstance(value, Mapping) else {}


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def _listed(actions: Counter[str]) -> str:
    return ", ".join(f"{action} x{times}" for action, times in actions.most_common())
