"""Tests for incident_swarm.model (SPEC "model.py")."""

from __future__ import annotations

import dataclasses

import pytest

from incident_swarm.model import (
    ActionResult,
    ActionProposal,
    Disk,
    EvidenceRef,
    Finding,
    Fleet,
    GroundTruth,
    Host,
    LogLine,
    Process,
    Ticket,
)


def make_host(name: str = "host-007", **overrides: object) -> Host:
    defaults: dict[str, object] = {
        "name": name,
        "region": "fra",
        "role": "worker",
        "disks": (Disk("/", 100, 30, 1000, 100),),
        "processes": (Process(4242, "app"),),
        "services": (("app", "running"),),
        "mtu": 1500,
        "path_mtu": 1500,
        "config_version": "v41",
        "previous_config_version": "v40",
        "cert_days_left": 90,
        "logs": (LogLine(name, "app", 1, "2026-12-02T21:14:05Z", "hello world"),),
    }
    defaults.update(overrides)
    return Host(**defaults)  # type: ignore[arg-type]


def test_evidence_id_format() -> None:
    line = LogLine(host="host-007", source="app", lineno=12, ts="2026-12-02T21:14:05Z", text="boom")
    assert line.evidence_id == "host-007/app#12"


def test_fleet_host_lookup_and_names() -> None:
    first = make_host("host-001")
    second = make_host("host-002")
    fleet = Fleet(hosts=(first, second))

    assert fleet.host("host-001") is first
    assert fleet.host("host-002") is second
    assert fleet.names() == ("host-001", "host-002")
    with pytest.raises(KeyError):
        fleet.host("host-003")


def test_with_host_returns_new_fleet_and_keeps_original() -> None:
    first = make_host("host-001")
    second = make_host("host-002")
    fleet = Fleet(hosts=(first, second), bad_config_versions=frozenset({"v9"}))
    updated = make_host("host-001", region="ams")

    new_fleet = fleet.with_host(updated)

    assert new_fleet is not fleet
    assert new_fleet.host("host-001") is updated
    assert new_fleet.host("host-002") is second
    assert new_fleet.bad_config_versions == frozenset({"v9"})
    assert fleet.host("host-001") is first
    assert fleet.bad_config_versions == frozenset({"v9"})
    with pytest.raises(KeyError):
        fleet.with_host(make_host("host-999"))


def test_dataclasses_are_frozen() -> None:
    host = make_host()
    with pytest.raises(dataclasses.FrozenInstanceError):
        host.region = "ams"  # type: ignore[misc]
    fleet = Fleet(hosts=(host,))
    with pytest.raises(dataclasses.FrozenInstanceError):
        fleet.hosts = ()  # type: ignore[misc]


def test_finding_detail_and_action_param() -> None:
    finding = Finding(
        host="host-001",
        kind="inode_exhaustion",
        hypothesis="the cache partition is out of inodes",
        confidence=0.8,
        evidence=(EvidenceRef(id="host-001/app#3", quote="no space left on device"),),
        details=(("mount", "/data"),),
    )
    assert finding.detail("mount") == "/data"
    assert finding.detail("missing") is None
    assert finding.detail("missing", "fallback") == "fallback"

    proposal = ActionProposal(action="grow_volume", host="host-001", params=(("mount", "/data"),))
    assert proposal.param("mount") == "/data"
    assert proposal.param("missing") is None
    assert proposal.param("missing", "x") == "x"


def test_ground_truth_ticket_and_action_result() -> None:
    truth = GroundTruth(kind="cert_expired", hosts=("host-1",), action="renew_cert")
    assert truth.action == "renew_cert"
    assert truth.hosts == ("host-1",)

    ticket = Ticket(id="T-1", title="t", description="d")
    assert ticket.hint_hosts == ()
    assert ticket.region is None

    proposal = ActionProposal(action="renew_cert", host="host-1")
    result = ActionResult(
        proposal=proposal,
        level="auto",
        approved=None,
        executed=True,
        verified=True,
        rolled_back=False,
        reason="ok",
    )
    assert result.proposal is proposal
    assert result.approved is None
