"""Mechanical verification of scout findings against log lines (SPEC "evidence.py")."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

from .faults import FAULT_KINDS
from .model import EvidenceRef, Finding, Fleet, Host, LogLine

MIN_QUOTE_LENGTH = 8
_UNKNOWN_KIND = "unknown"
_EVIDENCE_ID = re.compile(r"^(?P<host>[^/]+)/(?P<source>[^/#]+)#(?P<lineno>[0-9]+)$")


@dataclass(frozen=True)
class Rejection:
    """A finding that failed evidence verification, with the reason why."""

    finding: Finding
    reason: str


def check_finding(fleet: Fleet, finding: Finding) -> Finding | Rejection:
    """Return ``finding`` unchanged when every citation checks out, else a ``Rejection``."""
    try:
        host = fleet.host(finding.host)
    except KeyError:
        return Rejection(finding, f"unknown host: {finding.host!r}")
    if finding.kind not in FAULT_KINDS and finding.kind != _UNKNOWN_KIND:
        return Rejection(finding, f"unknown kind: {finding.kind!r}")
    if not finding.evidence:
        return Rejection(finding, "no evidence cited")
    for ref in finding.evidence:
        problem = _check_ref(host, ref)
        if problem is not None:
            return Rejection(finding, problem)
    return finding


def check_findings(
    fleet: Fleet, findings: Sequence[Finding]
) -> tuple[tuple[Finding, ...], tuple[Rejection, ...]]:
    """Split ``findings`` into accepted and rejected parts, keeping the input order in both."""
    accepted: list[Finding] = []
    rejected: list[Rejection] = []
    for finding in findings:
        outcome = check_finding(fleet, finding)
        if isinstance(outcome, Rejection):
            rejected.append(outcome)
        else:
            accepted.append(outcome)
    return tuple(accepted), tuple(rejected)


def _check_ref(host: Host, ref: EvidenceRef) -> str | None:
    match = _EVIDENCE_ID.fullmatch(ref.id)
    if match is None:
        return f"malformed evidence id: {ref.id!r}"
    if match["host"] != host.name:
        return f"evidence from another host: {ref.id!r} (finding host {host.name!r})"
    line = _find_line(host, match["source"], int(match["lineno"]))
    if line is None:
        return f"no such log line: {ref.id!r}"
    if len(ref.quote) < MIN_QUOTE_LENGTH:
        return (
            f"quote too short: {len(ref.quote)} characters "
            f"(minimum {MIN_QUOTE_LENGTH}): {ref.quote!r}"
        )
    if ref.quote not in line.text:
        return f"quote not found in {ref.id!r}: {ref.quote!r}"
    return None


def _find_line(host: Host, source: str, lineno: int) -> LogLine | None:
    for line in host.logs:
        if line.source == source and line.lineno == lineno:
            return line
    return None
