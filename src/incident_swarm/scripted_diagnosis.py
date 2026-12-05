"""Data-driven diagnosis rules for :class:`incident_swarm.scripted.ScriptedLLM`.

Kept in its own module so every file stays under the SPEC's 400-line limit.
The rules are a table of small detectors, not an if/elif chain: each detector
reads the facts rebuilt from the conversation and returns evidence plus the
details the fixer needs, or ``None``. The platform fault rules live in
``platform_diagnosis.py`` and are appended after the core seven.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from .diagnosis_facts import (
    DISK_FULL_PCT,
    INODES_FULL_PCT,
    Facts,
    Match,
    Rule,
    as_number,
    as_string,
    evidence_ref,
    evidence_refs,
    find_disk,
    gather,
    matching,
    source_of,
    text_of,
)
from .platform_diagnosis import PLATFORM_RULES

__all__ = ["Facts", "Match", "Rule", "diagnose", "gather", "next_tool"]

PLAYBOOK: tuple[str, ...] = ("host_overview", "disk_usage", "read_logs")
APP_ERROR_MARKERS = ("error", "failed")
NET_MARKERS = ("upstream timeout", "handshake failed", "i/o timeout")

_VOLUME_RE = re.compile(r"holds volume (\S+) mounted at")
_KILLED_RE = re.compile(r"Killed process \d+ \(([^)]+)\)")


def _detect_inode(facts: Facts) -> Match | None:
    no_space = matching(facts.logs, "no space left")
    full = next(
        (
            disk
            for disk in facts.disks
            if (as_number(disk.get("inodes_pct")) or 0.0) >= INODES_FULL_PCT
        ),
        None,
    )
    if not no_space or full is None:
        return None
    mount = as_string(full.get("mount"))
    ref = evidence_ref(no_space[0], "no space left on device")
    if mount is None or ref is None:
        return None
    return Match(evidence_refs(ref), (("mount", mount),))


def _detect_deleted(facts: Facts) -> Match | None:
    no_space = matching(facts.logs, "no space left")
    root = find_disk(facts.disks, "/")
    if not no_space or root is None or not facts.deleted:
        return None
    if (as_number(root.get("used_pct")) or 0.0) < DISK_FULL_PCT:
        return None
    pid = facts.deleted[0].get("pid")
    if isinstance(pid, bool) or not isinstance(pid, int):
        return None
    journal = matching(facts.logs, "disk usage of /")
    refs = evidence_refs(
        evidence_ref(no_space[0], "no space left on device"),
        evidence_ref(journal[0], "disk usage of /") if journal else None,
    )
    if not refs:
        return None
    return Match(refs, (("pid", str(pid)),))


def _detect_mtu(facts: Facts) -> Match | None:
    timeouts = matching(facts.logs, "upstream timeout")
    if not timeouts or facts.net is None:
        return None
    mtu = as_number(facts.net.get("mtu"))
    path_mtu = as_number(facts.net.get("path_mtu"))
    if mtu is None or path_mtu is None or mtu <= path_mtu:
        return None
    ref = evidence_ref(timeouts[0], "upstream timeout")
    if ref is None:
        return None
    return Match(evidence_refs(ref), (("path_mtu", str(int(path_mtu))),))


def _exited_service(overview: Mapping[str, object] | None) -> str | None:
    if overview is None:
        return None
    services = overview.get("services")
    if not isinstance(services, dict):
        return None
    for name, status in services.items():
        if isinstance(name, str) and status != "running":
            return name
    return None


def _detect_crashed(facts: Facts) -> Match | None:
    killed = matching(facts.logs, "killed process")
    exited_lines = matching(facts.logs, "main process exited")
    if not killed and not exited_lines:
        return None
    service = _exited_service(facts.overview)
    if service is None and killed:
        match = _KILLED_RE.search(text_of(killed[0]))
        service = match.group(1) if match else None
    refs = evidence_refs(
        evidence_ref(killed[0], "Out of memory: Killed process") if killed else None,
        evidence_ref(exited_lines[0], "Main process exited") if exited_lines else None,
    )
    if service is None or not refs:
        return None
    return Match(refs, (("service", service),))


def _is_app_error(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in APP_ERROR_MARKERS)


def _detect_bad_config(facts: Facts) -> Match | None:
    deploys = [log for log in facts.logs if source_of(log) == "deploy"]
    app_errors = [
        log for log in facts.logs if source_of(log) == "app" and _is_app_error(text_of(log))
    ]
    if not deploys or not app_errors:
        return None
    if facts.logs.index(deploys[0]) > facts.logs.index(app_errors[0]):
        return None
    refs = evidence_refs(evidence_ref(deploys[0]), evidence_ref(app_errors[0], "config error"))
    if not refs:
        return None
    return Match(refs)


def _detect_cert(facts: Facts) -> Match | None:
    matches = matching(facts.logs, "certificate has expired")
    if not matches:
        return None
    ref = evidence_ref(matches[0], "certificate has expired")
    return Match(evidence_refs(ref)) if ref is not None else None


def _volume_from_disks(disks: Sequence[Mapping[str, object]]) -> str | None:
    for disk in disks:
        volume = as_string(disk.get("volume"))
        errors = disk.get("errors")
        if volume and isinstance(errors, int) and not isinstance(errors, bool) and errors > 0:
            return volume
    return None


def _volume_from_logs(logs: Sequence[Mapping[str, object]]) -> str | None:
    for log in logs:
        match = _VOLUME_RE.search(text_of(log))
        if match:
            return match.group(1)
    return None


def _detect_volume(facts: Facts) -> Match | None:
    errors = matching(facts.logs, "ext4-fs error")
    if not errors:
        return None
    volume = _volume_from_disks(facts.disks) or _volume_from_logs(facts.logs)
    if volume is None:
        return None
    volume_lines = matching(facts.logs, f"holds volume {volume}")
    refs = evidence_refs(
        evidence_ref(errors[0], "EXT4-fs error"),
        evidence_ref(volume_lines[0]) if volume_lines else None,
    )
    if not refs:
        return None
    return Match(refs, (("volume", volume),))


_CORE_RULES: tuple[Rule, ...] = (
    Rule("inode_exhaustion", _detect_inode),
    Rule("deleted_open_file", _detect_deleted),
    Rule("mtu_mismatch", _detect_mtu),
    Rule("crashed_service", _detect_crashed),
    Rule("bad_config_deploy", _detect_bad_config),
    Rule("cert_expired", _detect_cert),
    Rule("customer_volume_errors", _detect_volume),
)

_RULES: tuple[Rule, ...] = _CORE_RULES + PLATFORM_RULES


def diagnose(facts: Facts) -> tuple[str, Match] | None:
    """Return the first rule that matches, or ``None`` for a healthy host."""
    for rule in _RULES:
        match = rule.detect(facts)
        if match is not None:
            return rule.kind, match
    return None


def _extra_tools(facts: Facts) -> tuple[str, ...]:
    extras: list[str] = []
    if any(matching(facts.logs, marker) for marker in NET_MARKERS):
        extras.append("net_info")
    root = find_disk(facts.disks, "/")
    if root is not None and (as_number(root.get("used_pct")) or 0.0) >= DISK_FULL_PCT:
        extras.append("open_deleted_files")
    if any(source_of(log) == "deploy" for log in facts.logs):
        extras.append("recent_deploys")
    return tuple(extras)


def next_tool(facts: Facts) -> str | None:
    """Next playbook tool the scout has not called yet, or ``None`` when done."""
    for name in PLAYBOOK + _extra_tools(facts):
        if name not in facts.called:
            return name
    return None
