"""Tests for incident_swarm.evidence (SPEC "evidence.py")."""

from __future__ import annotations

import dataclasses
import random

import pytest

from incident_swarm.evidence import Rejection, check_finding, check_findings
from incident_swarm.faults import FAULT_KINDS, inject
from incident_swarm.fleet import build_fleet
from incident_swarm.model import EvidenceRef, Finding, Fleet, LogLine

NOW = "2026-12-02T21:14:05Z"
HOST = "host-003"
OTHER_HOST = "host-004"

SYMPTOM_NEEDLE = {
    "inode_exhaustion": "no space left on device",
    "deleted_open_file": "no space left on device",
    "mtu_mismatch": "upstream timeout",
    "crashed_service": "Killed process",
    "bad_config_deploy": "unknown upstream pool",
    "cert_expired": "certificate has expired",
    "customer_volume_errors": "EXT4-fs error",
    "image_cache_full": "no space left on device",
    "host_agent_wedged": "heartbeat overdue",
    "state_lag": "state replica",
    "wireguard_peer_stale": "handshake failed",
    "host_hardware_fault": "Machine Check",
}


def _fleet_with(kind: str) -> Fleet:
    base = build_fleet(10, seed=7)
    fleet, _ = inject(base, kind, (HOST,), random.Random(3), NOW)
    return fleet


def _line_with(fleet: Fleet, host: str, needle: str) -> LogLine:
    for line in fleet.host(host).logs:
        if needle in line.text:
            return line
    raise AssertionError(f"no log line containing {needle!r} on {host}")


def _finding_for(line: LogLine, kind: str = "inode_exhaustion", host: str | None = None) -> Finding:
    return Finding(
        host=line.host if host is None else host,
        kind=kind,
        hypothesis="the observed symptom has one cause",
        confidence=0.9,
        evidence=(EvidenceRef(id=line.evidence_id, quote=line.text),),
    )


def _finding_with(kind: str, evidence: tuple[EvidenceRef, ...], host: str = HOST) -> Finding:
    return Finding(
        host=host,
        kind=kind,
        hypothesis="the observed symptom has one cause",
        confidence=0.5,
        evidence=evidence,
    )


def _reason_of(fleet: Fleet, finding: Finding) -> str:
    outcome = check_finding(fleet, finding)
    assert isinstance(outcome, Rejection)
    assert outcome.finding is finding
    assert outcome.reason
    return outcome.reason.lower()


def test_exact_quote_from_injected_line_passes_unchanged() -> None:
    fleet = _fleet_with("inode_exhaustion")
    line = _line_with(fleet, HOST, "no space left on device")

    finding = _finding_for(line)

    assert check_finding(fleet, finding) == finding


@pytest.mark.parametrize("kind", FAULT_KINDS)
def test_evidence_for_every_fault_kind_passes(kind: str) -> None:
    fleet = _fleet_with(kind)
    line = _line_with(fleet, HOST, SYMPTOM_NEEDLE[kind])

    finding = _finding_for(line, kind=kind)

    assert check_finding(fleet, finding) == finding


def test_kind_unknown_with_valid_evidence_passes() -> None:
    fleet = _fleet_with("inode_exhaustion")
    line = _line_with(fleet, HOST, "no space left on device")

    finding = _finding_for(line, kind="unknown")

    assert check_finding(fleet, finding) == finding


def test_no_evidence_is_rejected() -> None:
    fleet = _fleet_with("inode_exhaustion")

    reason = _reason_of(fleet, _finding_with("inode_exhaustion", ()))

    assert "no evidence" in reason


@pytest.mark.parametrize(
    "bad_id",
    [
        "",
        "host-003",
        "host-003/app",
        "host-003/app#",
        "host-003/app#abc",
        "host-003/app#12x",
        "/app#12",
        "host-003/#12",
        "host-003/app#-1",
        "host-003 app#12",
    ],
)
def test_malformed_evidence_id_is_rejected(bad_id: str) -> None:
    fleet = _fleet_with("inode_exhaustion")
    line = _line_with(fleet, HOST, "no space left on device")

    reason = _reason_of(
        fleet, _finding_with("inode_exhaustion", (EvidenceRef(id=bad_id, quote=line.text),))
    )

    assert "malformed" in reason


def test_missing_line_number_is_rejected() -> None:
    fleet = _fleet_with("inode_exhaustion")

    reason = _reason_of(
        fleet,
        _finding_with(
            "inode_exhaustion", (EvidenceRef(id=f"{HOST}/app#99999", quote="a long enough quote"),)
        ),
    )

    assert "no such log line" in reason


def test_missing_source_is_rejected() -> None:
    fleet = _fleet_with("inode_exhaustion")

    reason = _reason_of(
        fleet,
        _finding_with(
            "inode_exhaustion", (EvidenceRef(id=f"{HOST}/nosuch#1", quote="a long enough quote"),)
        ),
    )

    assert "no such log line" in reason


def test_short_quote_is_rejected() -> None:
    fleet = _fleet_with("inode_exhaustion")
    line = _line_with(fleet, HOST, "no space left on device")

    reason = _reason_of(
        fleet,
        _finding_with(
            "inode_exhaustion", (EvidenceRef(id=line.evidence_id, quote=line.text[:7]),)
        ),
    )

    assert "too short" in reason
    assert "7" in reason


def test_empty_quote_is_rejected() -> None:
    fleet = _fleet_with("inode_exhaustion")
    line = _line_with(fleet, HOST, "no space left on device")

    reason = _reason_of(
        fleet, _finding_with("inode_exhaustion", (EvidenceRef(id=line.evidence_id, quote=""),))
    )

    assert "too short" in reason


def test_eight_character_quote_is_accepted() -> None:
    fleet = _fleet_with("inode_exhaustion")
    line = _line_with(fleet, HOST, "no space left on device")

    finding = _finding_with(
        "inode_exhaustion", (EvidenceRef(id=line.evidence_id, quote=line.text[:8]),)
    )

    assert check_finding(fleet, finding) == finding


def test_quote_with_changed_case_is_rejected() -> None:
    fleet = _fleet_with("inode_exhaustion")
    line = _line_with(fleet, HOST, "no space left on device")

    reason = _reason_of(
        fleet,
        _finding_with(
            "inode_exhaustion", (EvidenceRef(id=line.evidence_id, quote=line.text.upper()),)
        ),
    )

    assert "not found" in reason


def test_quote_not_in_line_is_rejected() -> None:
    fleet = _fleet_with("inode_exhaustion")
    line = _line_with(fleet, HOST, "no space left on device")

    reason = _reason_of(
        fleet,
        _finding_with(
            "inode_exhaustion", (EvidenceRef(id=line.evidence_id, quote=line.text + " suffix"),)
        ),
    )

    assert "not found" in reason


def test_evidence_from_another_host_is_rejected() -> None:
    fleet = _fleet_with("inode_exhaustion")
    other_line = fleet.host(OTHER_HOST).logs[0]

    reason = _reason_of(fleet, _finding_for(other_line, host=HOST))

    assert "another host" in reason


def test_unknown_host_is_rejected() -> None:
    fleet = _fleet_with("inode_exhaustion")

    reason = _reason_of(
        fleet,
        _finding_with(
            "inode_exhaustion",
            (EvidenceRef(id="host-999/app#1", quote="a long enough quote"),),
            host="host-999",
        ),
    )

    assert "unknown host" in reason


def test_unknown_kind_is_rejected() -> None:
    fleet = _fleet_with("inode_exhaustion")
    line = _line_with(fleet, HOST, "no space left on device")

    reason = _reason_of(fleet, _finding_for(line, kind="meteor_strike"))

    assert "unknown kind" in reason


def test_every_evidence_ref_is_checked() -> None:
    fleet = _fleet_with("inode_exhaustion")
    line = _line_with(fleet, HOST, "no space left on device")
    good = EvidenceRef(id=line.evidence_id, quote=line.text)
    bad = EvidenceRef(id=line.evidence_id, quote="text that is not on the line")

    rejected = check_finding(fleet, _finding_with("inode_exhaustion", (good, bad)))
    accepted_finding = _finding_with("inode_exhaustion", (good, good))

    assert isinstance(rejected, Rejection)
    assert check_finding(fleet, accepted_finding) == accepted_finding


def test_check_findings_splits_and_keeps_input_order() -> None:
    fleet = _fleet_with("inode_exhaustion")
    line = _line_with(fleet, HOST, "no space left on device")
    first_good = _finding_for(line)
    second_good = _finding_for(line, kind="unknown")
    short_quote = _finding_with(
        "inode_exhaustion", (EvidenceRef(id=line.evidence_id, quote="short"),)
    )
    no_evidence = _finding_with("inode_exhaustion", ())
    unknown_host = _finding_with(
        "inode_exhaustion",
        (EvidenceRef(id="host-999/app#1", quote="a long enough quote"),),
        host="host-999",
    )

    accepted, rejected = check_findings(
        fleet, [first_good, short_quote, second_good, no_evidence, unknown_host]
    )

    assert accepted == (first_good, second_good)
    assert tuple(item.finding for item in rejected) == (short_quote, no_evidence, unknown_host)
    assert all(item.reason for item in rejected)


def test_check_findings_with_no_findings() -> None:
    fleet = _fleet_with("cert_expired")

    assert check_findings(fleet, []) == ((), ())


def test_rejection_keeps_the_original_finding() -> None:
    fleet = _fleet_with("inode_exhaustion")
    finding = _finding_with("inode_exhaustion", ())

    outcome = check_finding(fleet, finding)

    assert isinstance(outcome, Rejection)
    assert outcome.finding is finding
    assert dataclasses.asdict(outcome.finding) == dataclasses.asdict(finding)
