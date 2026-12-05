"""Tests for one swarm per alert storm: grouping, storm handling and the CLI (task T10)."""

from __future__ import annotations

import random
from dataclasses import replace

import pytest

from incident_swarm.audit import AuditLog
from incident_swarm.bench import NOW
from incident_swarm.budget import BudgetConfig
from incident_swarm.cli import main
from incident_swarm.faults import FAULT_ACTION, inject, make_ticket
from incident_swarm.fleet import REGIONS, build_fleet, host_health, set_wg_peer
from incident_swarm.llm import ScriptedLLM
from incident_swarm.model import Fleet, GroundTruth, Ticket
from incident_swarm.orchestrator import SwarmConfig
from incident_swarm.policy import AlwaysApprove, ladder_for
from incident_swarm.storm import (
    GROUPED,
    AlertGroup,
    alert_signature,
    group_alerts,
    handle_storm,
    storm_scenario,
)

NO_STOP = BudgetConfig(stop_file=None)
CONFIG = SwarmConfig(budget=NO_STOP)
RESOLVED = ("resolved_auto", "resolved_with_approval")


def _factory() -> object:
    llm = ScriptedLLM(seed=7)
    return lambda agent_id: llm


def _workers(base: Fleet, region: str) -> tuple[str, ...]:
    return tuple(h.name for h in base.hosts if h.region == region and h.role == "worker")


def _alerts(
    fleet: Fleet, kind: str, hosts: tuple[str, ...], seed: int
) -> tuple[Ticket, ...]:
    return tuple(
        make_ticket(
            f"X-{index:03d}",
            GroundTruth(kind, (host,), FAULT_ACTION[kind]),
            fleet,
            random.Random(f"{seed}|{host}"),
        )
        for index, host in enumerate(hosts, start=1)
    )


def _mixed_fleet() -> tuple[tuple[str, ...], tuple[str, ...], Fleet, tuple[Ticket, ...]]:
    """Ten state_lag alerts in fra and five image_cache_full alerts in ams, interleaved."""
    base = build_fleet(200, 7)
    fra = _workers(base, "fra")[:10]
    ams = _workers(base, "ams")[:5]
    fleet, _ = inject(base, "state_lag", fra, random.Random(1), NOW)
    fleet, _ = inject(fleet, "image_cache_full", ams, random.Random(2), NOW)
    state_alerts = _alerts(fleet, "state_lag", fra, 3)
    image_alerts = _alerts(fleet, "image_cache_full", ams, 4)
    tickets = tuple(item for pair in zip(state_alerts, image_alerts) for item in pair)
    tickets += state_alerts[5:]
    return fra, ams, fleet, tickets


def _storm(fleet: Fleet, tickets: tuple[Ticket, ...], *, group: bool = True) -> tuple:
    return handle_storm(
        tickets,
        fleet,
        _factory(),  # type: ignore[arg-type]
        ladder_for("first"),
        AlwaysApprove(),
        CONFIG,
        AuditLog(),
        group=group,
    )


def test_grouped_status_constant() -> None:
    assert GROUPED == "grouped"


def test_one_storm_is_one_group() -> None:
    fleet, tickets = storm_scenario(400, "state_lag", 20, 7)
    expected = _workers(build_fleet(400, 7), REGIONS[0])[:20]

    groups = group_alerts(tickets, fleet)

    assert len(groups) == 1
    group = groups[0]
    assert group.signature == "fra|state_lag"
    assert isinstance(group, AlertGroup)
    assert group.parent.id == "A-001"
    assert group.parent.hint_hosts == expected
    assert group.parent.title == tickets[0].title + " (+19 grouped alerts)"
    assert group.parent.description == tickets[0].description
    assert tuple(child.id for child in group.children) == tuple(t.id for t in tickets[1:])
    assert all(alert_signature(ticket, fleet) == "fra|state_lag" for ticket in tickets)


def test_scenario_picks_the_regions_first_worker_hosts() -> None:
    fleet, tickets = storm_scenario(100, "state_lag", 3, 7, region="ams")
    expected = _workers(build_fleet(100, 7), "ams")[:3]

    assert tuple(ticket.hint_hosts[0] for ticket in tickets) == expected
    assert all(host_health(fleet, host) == ("state_lag",) for host in expected)


def test_scenario_names_the_region_and_both_counts_when_too_small() -> None:
    with pytest.raises(ValueError) as excinfo:
        storm_scenario(50, "state_lag", 7, 7, region="nrt")

    message = str(excinfo.value)
    assert "nrt" in message and "7" in message and "6" in message


def test_kinds_and_regions_keep_groups_apart() -> None:
    _fra, _ams, fleet, tickets = _mixed_fleet()

    groups = group_alerts(tickets, fleet)

    assert [group.signature for group in groups] == ["fra|state_lag", "ams|disk_full:/"]
    assert [len(group.children) for group in groups] == [9, 4]
    assert groups[0].parent.id == tickets[0].id
    assert groups[1].parent.id == tickets[1].id


def test_the_same_kind_in_two_regions_is_two_groups() -> None:
    base = build_fleet(200, 7)
    fra = _workers(base, "fra")[:3]
    ams = _workers(base, "ams")[:3]
    fleet, _ = inject(base, "state_lag", fra + ams, random.Random(1), NOW)
    tickets = _alerts(fleet, "state_lag", fra + ams, 5)

    groups = group_alerts(tickets, fleet)

    assert [group.signature for group in groups] == ["fra|state_lag", "ams|state_lag"]


def test_wireguard_alerts_with_different_stale_peers_are_different_groups() -> None:
    base = build_fleet(100, 7)
    first, second, third = _workers(base, "fra")[:3]
    fleet = base.with_host(set_wg_peer(base.host(first), "gw-fra-1", 900))
    fleet = fleet.with_host(set_wg_peer(fleet.host(second), "gw-fra-1", 900))
    fleet = fleet.with_host(set_wg_peer(fleet.host(third), "gw-fra-2", 900))
    tickets = _alerts(fleet, "wireguard_peer_stale", (first, second, third), 6)

    groups = group_alerts(tickets, fleet)

    assert len(groups) == 2
    assert groups[0].signature == "fra|wg_peer_stale:gw-fra-1"
    assert groups[0].parent.hint_hosts == (first, second)
    assert groups[1].signature == "fra|wg_peer_stale:gw-fra-2"


def test_healthy_or_unknown_hosts_are_never_grouped() -> None:
    fleet = build_fleet(50, 7)
    healthy = _workers(fleet, "fra")[0]
    healthy_alert = Ticket("H-001", "Degraded host", "symptoms", hint_hosts=(healthy,))
    unknown_alert = Ticket("H-002", "Degraded host", "symptoms", hint_hosts=("host-999",))

    groups = group_alerts((healthy_alert, unknown_alert), fleet)

    assert len(groups) == 2
    assert all(group.signature is None and group.children == () for group in groups)
    assert groups[0].parent == healthy_alert
    assert groups[1].parent == unknown_alert
    assert alert_signature(healthy_alert, fleet) is None
    assert alert_signature(unknown_alert, fleet) is None


def test_signature_counts_every_existing_hint_host() -> None:
    base = build_fleet(100, 7)
    fra = _workers(base, "fra")[0]
    ams = _workers(base, "ams")[0]
    fleet, _ = inject(base, "state_lag", (ams,), random.Random(1), NOW)
    ticket = Ticket("H-001", "Degraded host", "symptoms", hint_hosts=("host-999", fra, ams))

    assert alert_signature(ticket, fleet) == "ams,fra|state_lag"


def test_grouped_storm_resolves_with_one_swarm() -> None:
    fleet, tickets = storm_scenario(400, "state_lag", 30, 7)
    hosts = tuple(ticket.hint_hosts[0] for ticket in tickets)
    audit = AuditLog()

    after, outcomes, summary, _ladder = handle_storm(
        tickets,
        fleet,
        _factory(),  # type: ignore[arg-type]
        ladder_for("first"),
        AlwaysApprove(),
        CONFIG,
        audit,
    )

    assert summary.alerts == 30
    assert summary.swarms == 1
    assert summary.hosts == 30 and summary.healthy_after == 30
    assert all(host_health(after, host) == () for host in hosts)
    assert outcomes[0].group.parent.id == "A-001"
    assert outcomes[0].report.status == "resolved_auto"
    events = [event for event in audit.events() if event["event"] == "alert_grouped"]
    assert len(events) == 29
    assert all(event["parent"] == "A-001" for event in events)
    assert all(event["signature"] == "fra|state_lag" for event in events)
    assert {event["ticket"] for event in events} == {ticket.id for ticket in tickets[1:]}
    assert summary.executed == 30
    assert summary.rolled_back == 0
    assert summary.for_people == 0
    assert summary.agents == outcomes[0].report.agents


def test_one_swarm_per_alert_costs_more() -> None:
    fleet, tickets = storm_scenario(400, "state_lag", 30, 7)
    hosts = tuple(ticket.hint_hosts[0] for ticket in tickets)

    _grouped_after, _grouped_outcomes, grouped, _ = _storm(fleet, tickets)
    after, outcomes, ungrouped, _ = _storm(fleet, tickets, group=False)

    assert ungrouped.swarms == 30
    assert all(host_health(after, host) == () for host in hosts)
    assert all(outcome.group.signature is None for outcome in outcomes)
    assert all(outcome.group.children == () for outcome in outcomes)
    assert ungrouped.agents > grouped.agents
    assert ungrouped.llm_calls > grouped.llm_calls


def test_earned_autonomy_pages_a_person_once_per_swarm() -> None:
    fleet, tickets = storm_scenario(400, "state_lag", 30, 7)

    _, _, grouped, _ = handle_storm(
        tickets,
        fleet,
        _factory(),  # type: ignore[arg-type]
        ladder_for("earned"),
        AlwaysApprove(),
        CONFIG,
        AuditLog(),
    )
    _, _, ungrouped, _ = handle_storm(
        tickets,
        fleet,
        _factory(),  # type: ignore[arg-type]
        ladder_for("earned"),
        AlwaysApprove(),
        CONFIG,
        AuditLog(),
        group=False,
    )

    # One swarm asks once; thirty swarms earn AUTO after the third clean approval.
    assert grouped.human_decisions == 1
    assert ungrouped.human_decisions > grouped.human_decisions


def test_mixed_storm_fixes_both_groups() -> None:
    fra, ams, fleet, tickets = _mixed_fleet()

    after, outcomes, summary, _ = _storm(fleet, tickets)

    assert summary.swarms == 2
    assert all(outcome.report.status in RESOLVED for outcome in outcomes)
    assert all(host_health(after, host) == () for host in fra + ams)
    assert summary.hosts == 15 and summary.healthy_after == 15


def test_handling_a_storm_is_pure_and_deterministic() -> None:
    fleet, tickets = storm_scenario(200, "state_lag", 8, 7)

    groups_a = group_alerts(tickets, fleet)
    groups_b = group_alerts(tickets, fleet)
    assert groups_a == groups_b
    assert fleet == storm_scenario(200, "state_lag", 8, 7)[0]
    assert tickets == storm_scenario(200, "state_lag", 8, 7)[1]

    after_a, outcomes_a, summary_a, ladder_a = _storm(fleet, tickets)
    after_b, outcomes_b, summary_b, ladder_b = _storm(fleet, tickets)

    assert after_a == after_b
    assert ladder_a == ladder_b
    assert [outcome.report.status for outcome in outcomes_a] == [
        outcome.report.status for outcome in outcomes_b
    ]
    assert summary_a == replace(summary_b, seconds=summary_a.seconds)


def test_cli_storm_prints_both_columns(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(
        ["storm", "--kind", "state_lag", "--alerts", "12", "--hosts", "200", "--autonomy", "first"]
    )

    out = capsys.readouterr().out
    assert code == 0
    assert "| | grouped | one swarm per alert |" in out
    assert "| alerts | 12 | 12 |" in out
    assert "| swarms | 1 | 12 |" in out
    assert "| hosts healthy after | 12/12 | 12/12 |" in out
    assert "- A-001: resolved_auto, 11 alerts grouped" in out
