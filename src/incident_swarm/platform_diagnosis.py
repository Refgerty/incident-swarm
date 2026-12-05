"""Detectors for the five platform faults (SPEC_PLATFORM.md, task T8).

Each rule needs one structural fact from a tool result and one real log line;
the line is cited through the shared evidence helpers, so a model and the
scripted brain describe the same symptom the same way.
"""

from __future__ import annotations

from collections.abc import Mapping

from .diagnosis_facts import (
    DISK_FULL_PCT,
    Facts,
    Match,
    Rule,
    as_number,
    as_string,
    evidence_ref,
    evidence_refs,
    find_disk,
    matching,
    object_rows,
    text_of,
)
from .fleet import AGENT_STALE_S, STATE_LAG_S, WG_STALE_S

IMAGE_CACHE_FULL_PCT = 50.0
NO_SPACE_MARKER = "no space left on device"
PENDING_MARKER = "stuck in pending"
HEARTBEAT_MARKER = "heartbeat overdue"
TIMEOUT_MARKER = "request timeout"
STATE_MARKER = "not found in local state"
LAG_MARKER = "behind the cluster"
HANDSHAKE_MARKER = "handshake failed"
IO_TIMEOUT_MARKER = "i/o timeout"
HARDWARE_MARKER = "[Hardware Error]"


def _over(payload: Mapping[str, object] | None, key: str, threshold: float) -> bool:
    if payload is None:
        return False
    number = as_number(payload.get(key))
    return number is not None and number > threshold


def _at_least(payload: Mapping[str, object] | None, key: str, threshold: float) -> bool:
    if payload is None:
        return False
    number = as_number(payload.get(key))
    return number is not None and number >= threshold


def _detect_image_cache(facts: Facts) -> Match | None:
    no_space = matching(facts.logs, "no space left")
    root = find_disk(facts.disks, "/")
    if not no_space or root is None:
        return None
    if (as_number(root.get("used_pct")) or 0.0) < DISK_FULL_PCT:
        return None
    if not _at_least(facts.storage, "image_cache_pct", IMAGE_CACHE_FULL_PCT):
        return None
    pending = matching(facts.logs, PENDING_MARKER)
    refs = evidence_refs(
        evidence_ref(no_space[0], NO_SPACE_MARKER),
        evidence_ref(pending[0], PENDING_MARKER) if pending else None,
    )
    return Match(refs) if refs else None


def _detect_host_agent(facts: Facts) -> Match | None:
    overdue = matching(facts.logs, HEARTBEAT_MARKER)
    if not overdue or not _over(facts.overview, "agent_heartbeat_s", AGENT_STALE_S):
        return None
    timeouts = matching(facts.logs, TIMEOUT_MARKER)
    refs = evidence_refs(
        evidence_ref(overdue[0], HEARTBEAT_MARKER),
        evidence_ref(timeouts[0], TIMEOUT_MARKER) if timeouts else None,
    )
    return Match(refs) if refs else None


def _detect_state_lag(facts: Facts) -> Match | None:
    missing = matching(facts.logs, STATE_MARKER)
    if not missing or not _over(facts.overview, "state_lag_s", STATE_LAG_S):
        return None
    behind = matching(facts.logs, LAG_MARKER)
    refs = evidence_refs(
        evidence_ref(missing[0], STATE_MARKER),
        evidence_ref(behind[0], LAG_MARKER) if behind else None,
    )
    return Match(refs) if refs else None


def _stale_peers(facts: Facts) -> tuple[tuple[str, float], ...]:
    stale: list[tuple[str, float]] = []
    for row in object_rows(facts.net, "wg_peers"):
        peer = as_string(row.get("peer"))
        age = as_number(row.get("last_handshake_s"))
        if peer is not None and age is not None and age > WG_STALE_S:
            stale.append((peer, age))
    return tuple(stale)


def _detect_wireguard(facts: Facts) -> Match | None:
    handshakes = matching(facts.logs, HANDSHAKE_MARKER)
    stale = _stale_peers(facts)
    if not handshakes or not stale:
        return None
    peer, _age = max(stale, key=lambda item: item[1])
    named = next((log for log in handshakes if peer in text_of(log)), handshakes[0])
    timeouts = matching(facts.logs, IO_TIMEOUT_MARKER)
    refs = evidence_refs(
        evidence_ref(named, HANDSHAKE_MARKER),
        evidence_ref(timeouts[0], IO_TIMEOUT_MARKER) if timeouts else None,
    )
    if not refs:
        return None
    return Match(refs, (("peer", peer),))


def _detect_hardware(facts: Facts) -> Match | None:
    errors = matching(facts.logs, HARDWARE_MARKER)
    if not errors or not _over(facts.overview, "hw_errors", 0.0):
        return None
    refs = evidence_refs(evidence_ref(errors[0], HARDWARE_MARKER))
    return Match(refs) if refs else None


PLATFORM_RULES: tuple[Rule, ...] = (
    Rule("image_cache_full", _detect_image_cache),
    Rule("host_agent_wedged", _detect_host_agent),
    Rule("state_lag", _detect_state_lag),
    Rule("wireguard_peer_stale", _detect_wireguard),
    Rule("host_hardware_fault", _detect_hardware),
)
