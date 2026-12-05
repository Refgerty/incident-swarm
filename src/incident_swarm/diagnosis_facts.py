"""Facts, matches, rules and the small helpers shared by every diagnosis rule.

Extracted from ``scripted_diagnosis.py`` so ``platform_diagnosis.py`` can import
them without importing ``scripted_diagnosis.py`` back (task T8).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from .model import EvidenceRef

TOOL_RESULT_PREFIX = "TOOL_RESULT "
INODES_FULL_PCT = 99.0
DISK_FULL_PCT = 95.0
MIN_QUOTE_LENGTH = 8


@dataclass(frozen=True)
class Facts:
    """Everything the scout has learned from its tool results so far."""

    called: frozenset[str]
    overview: Mapping[str, object] | None
    disks: tuple[Mapping[str, object], ...]
    logs: tuple[Mapping[str, object], ...]
    deleted: tuple[Mapping[str, object], ...]
    net: Mapping[str, object] | None
    storage: Mapping[str, object] | None


@dataclass(frozen=True)
class Match:
    """One diagnosis: the evidence to cite and details for the fixer."""

    evidence: tuple[EvidenceRef, ...]
    details: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Rule:
    """One row of the diagnosis table."""

    kind: str
    detect: Callable[[Facts], Match | None]


def load_object(text: str) -> Mapping[str, object] | None:
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def object_rows(
    payload: Mapping[str, object] | None, key: str
) -> tuple[Mapping[str, object], ...]:
    if payload is None:
        return ()
    rows = payload.get(key)
    if not isinstance(rows, list):
        return ()
    return tuple(row for row in rows if isinstance(row, dict))


def gather(messages: Sequence[Mapping[str, str]]) -> Facts:
    """Rebuild the scout's knowledge from the TOOL_RESULT messages."""
    called: set[str] = set()
    results: dict[str, Mapping[str, object]] = {}
    for message in messages:
        content = message.get("content")
        if message.get("role") != "user" or not isinstance(content, str):
            continue
        if not content.startswith(TOOL_RESULT_PREFIX):
            continue
        name, _separator, payload = content[len(TOOL_RESULT_PREFIX):].partition(": ")
        if not name:
            continue
        called.add(name)
        parsed = load_object(payload)
        if parsed is None or parsed.get("ok") is not True:
            continue
        result = parsed.get("result")
        if isinstance(result, dict):
            results[name] = result
    return Facts(
        called=frozenset(called),
        overview=results.get("host_overview"),
        disks=object_rows(results.get("disk_usage"), "disks"),
        logs=object_rows(results.get("read_logs"), "lines"),
        deleted=object_rows(results.get("open_deleted_files"), "files"),
        net=results.get("net_info"),
        storage=results.get("disk_usage"),
    )


def text_of(row: Mapping[str, object]) -> str:
    value = row.get("text")
    return value if isinstance(value, str) else ""


def source_of(row: Mapping[str, object]) -> str:
    value = row.get("source")
    return value if isinstance(value, str) else ""


def as_string(value: object) -> str | None:
    return value if isinstance(value, str) else None


def as_number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def matching(
    logs: Sequence[Mapping[str, object]], marker: str
) -> tuple[Mapping[str, object], ...]:
    needle = marker.lower()
    return tuple(log for log in logs if needle in text_of(log).lower())


def find_disk(
    disks: Sequence[Mapping[str, object]], mount: str
) -> Mapping[str, object] | None:
    return next((disk for disk in disks if disk.get("mount") == mount), None)


def evidence_ref(
    log: Mapping[str, object], marker: str | None = None
) -> EvidenceRef | None:
    line_id = as_string(log.get("id"))
    text = text_of(log)
    if line_id is None or not text:
        return None
    quote = marker if marker and marker in text else text
    if len(quote) < MIN_QUOTE_LENGTH:
        return None
    return EvidenceRef(id=line_id, quote=quote)


def evidence_refs(*candidates: EvidenceRef | None) -> tuple[EvidenceRef, ...]:
    return tuple(ref for ref in candidates if ref is not None)
