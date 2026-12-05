"""Platform fault detection from tool facts (SPEC_PLATFORM.md section 6, task T8).

Every detector is exercised through the same ``Facts`` the scripted scout rebuilds
from its TOOL_RESULT messages, so the tests cover ``gather`` and the new
``storage`` field as well as the five rules in ``platform_diagnosis``.
"""

from __future__ import annotations

import json
import random

import pytest

from incident_swarm.faults import FAULT_KINDS, inject
from incident_swarm.fleet import append_logs, build_fleet, set_wg_peer
from incident_swarm.platform_diagnosis import PLATFORM_RULES
from incident_swarm.scripted_diagnosis import diagnose, gather
from incident_swarm.tools import run_tool

NOW = "2026-12-02T21:14:05Z"
HOST = "host-003"
PLATFORM_KINDS = tuple(rule.kind for rule in PLATFORM_RULES)
DETECTORS = {rule.kind: rule.detect for rule in PLATFORM_RULES}
TOOL_ORDER = (
    "host_overview",
    "disk_usage",
    "read_logs",
    "open_deleted_files",
    "net_info",
    "recent_deploys",
)


def _facts(fleet, host: str = HOST):
    messages = []
    for name in TOOL_ORDER:
        outcome = run_tool(fleet, name, {"host": host})
        assert outcome["ok"] is True
        messages.append(
            {"role": "user", "content": f"TOOL_RESULT {name}: {json.dumps(outcome)}"}
        )
    return gather(messages)


def _injected(kind: str):
    base = build_fleet(40, seed=7)
    fleet, _truth = inject(base, kind, (HOST,), random.Random(1), NOW)
    return fleet


def test_platform_rules_are_in_the_specified_order() -> None:
    assert PLATFORM_KINDS == (
        "image_cache_full",
        "host_agent_wedged",
        "state_lag",
        "wireguard_peer_stale",
        "host_hardware_fault",
    )


def test_gather_keeps_the_whole_disk_usage_result() -> None:
    facts = _facts(build_fleet(40, seed=7))

    assert facts.storage is not None
    assert "image_cache_pct" in facts.storage
    assert facts.overview is not None and facts.net is not None


@pytest.mark.parametrize("kind", PLATFORM_KINDS)
def test_each_detector_matches_its_injected_fault(kind: str) -> None:
    match = DETECTORS[kind](_facts(_injected(kind)))

    assert match is not None
    assert match.evidence
    if kind == "wireguard_peer_stale":
        region = build_fleet(40, seed=7).host(HOST).region
        assert match.details == (("peer", f"gw-{region}-1"),)
    else:
        assert match.details == ()


@pytest.mark.parametrize("detector_kind", PLATFORM_KINDS)
def test_detectors_stay_quiet_on_a_healthy_host_and_on_other_faults(
    detector_kind: str,
) -> None:
    detect = DETECTORS[detector_kind]

    assert detect(_facts(build_fleet(40, seed=7))) is None
    for kind in FAULT_KINDS:
        if kind == detector_kind:
            continue
        assert detect(_facts(_injected(kind))) is None, kind


@pytest.mark.parametrize("kind", FAULT_KINDS)
def test_diagnose_returns_the_injected_kind(kind: str) -> None:
    diagnosis = diagnose(_facts(_injected(kind)))

    assert diagnosis is not None
    assert diagnosis[0] == kind


def test_wireguard_detector_picks_the_stalest_peer() -> None:
    base = build_fleet(40, seed=7)
    host = base.host(HOST)
    first = f"gw-{host.region}-1"
    second = f"gw-{host.region}-2"
    host = set_wg_peer(host, first, 400)
    host = set_wg_peer(host, second, 1200)
    host = append_logs(
        host,
        (
            ("wireguard", NOW, f"peer {first}: handshake failed, last handshake 400s ago"),
            ("wireguard", NOW, f"peer {second}: handshake failed, last handshake 1200s ago"),
            ("app", NOW, "dial tcp [fdaa:0:1::2]:5432: i/o timeout"),
        ),
    )
    fleet = base.with_host(host)

    match = DETECTORS["wireguard_peer_stale"](_facts(fleet))

    assert match is not None
    assert match.details == (("peer", second),)
    assert [ref.quote for ref in match.evidence] == ["handshake failed", "i/o timeout"]
    assert match.evidence[0].id == host.logs[-2].evidence_id


@pytest.mark.parametrize("kind", FAULT_KINDS)
def test_every_quote_is_a_substring_of_the_cited_line(kind: str) -> None:
    fleet = _injected(kind)
    diagnosis = diagnose(_facts(fleet))
    assert diagnosis is not None
    _kind, match = diagnosis

    lines = {line.evidence_id: line for line in fleet.host(HOST).logs}
    for ref in match.evidence:
        assert ref.id in lines
        assert ref.quote in lines[ref.id].text
