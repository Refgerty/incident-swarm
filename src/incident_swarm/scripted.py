"""Deterministic offline LLM brain used by tests and the benchmark (SPEC "ScriptedLLM").

The brain is stateless between calls: every reply is derived only from the
system role and the conversation messages, so a rerun with the same seed,
error rate and messages is identical. The diagnosis rules live in
scripted_diagnosis.py and are reached through :func:`diagnose`.
"""

from __future__ import annotations

import json
import random
import re
from collections.abc import Mapping, Sequence

from .faults import FAULT_ACTION, FAULT_KINDS
from .llm import LLMError, LLMReply, _prompt_text, estimate_tokens, parse_json_reply
from .scripted_diagnosis import Facts, Match, diagnose, gather, next_tool

SCOUT_ROLE = "scout"
FIXER_ROLE = "fixer"
FINDINGS_MARKER = "FINDINGS: "
CONFIDENCE = 0.9
MISTAKE_CONFIDENCE = 0.55
BROKEN_ID_OFFSET = 1000

_HOST_RE = re.compile(r"^HOST:\s*(\S+)\s*$", re.MULTILINE)

_HYPOTHESES = {
    "inode_exhaustion": "The data filesystem exhausted its inodes, so writes fail with no space left.",
    "deleted_open_file": "A process keeps a large deleted journal open, filling the root filesystem.",
    "mtu_mismatch": "The interface MTU is larger than the path MTU, so large downloads time out.",
    "crashed_service": "The app service was killed and the proxy has no healthy upstream.",
    "bad_config_deploy": "A bad configuration deploy broke the app's upstream pool.",
    "cert_expired": "The TLS certificate has expired.",
    "customer_volume_errors": "The customer volume reports ext4 filesystem errors.",
    "image_cache_full": "Cached machine images filled the root filesystem, so image pulls fail and machines stay pending.",
    "host_agent_wedged": "The host agent stopped sending heartbeats, so machine start and stop requests time out.",
    "state_lag": "The host's state replica lags behind the cluster, so the proxy cannot find recently deployed apps.",
    "wireguard_peer_stale": "A WireGuard peer stopped handshaking, so private network connections time out.",
    "host_hardware_fault": "The host reports hardware errors, so its machines must move to healthy hosts.",
}

_WRONG_KIND = {
    "inode_exhaustion": "deleted_open_file",
    "deleted_open_file": "inode_exhaustion",
    "mtu_mismatch": "crashed_service",
    "crashed_service": "bad_config_deploy",
    "bad_config_deploy": "crashed_service",
    "cert_expired": "bad_config_deploy",
    "customer_volume_errors": "inode_exhaustion",
    "image_cache_full": "deleted_open_file",
    "host_agent_wedged": "crashed_service",
    "state_lag": "bad_config_deploy",
    "wireguard_peer_stale": "mtu_mismatch",
    "host_hardware_fault": "customer_volume_errors",
}

_PARAM_SOURCES = {
    "grow_volume": ("mount", "mount"),
    "truncate_deleted_file": ("pid", "pid"),
    "set_mtu": ("path_mtu", "value"),
    "restart_service": ("service", "service"),
    "restore_customer_volume": ("volume", "volume"),
    "reset_wireguard_peer": ("peer", "peer"),
}


def _role(system: str) -> str:
    lines = system.splitlines()
    first_line = lines[0].strip() if lines else ""
    if first_line == "ROLE: scout":
        return SCOUT_ROLE
    if first_line == "ROLE: fixer":
        return FIXER_ROLE
    raise LLMError(f"unknown agent role: {first_line!r}")


def _host_from_messages(messages: Sequence[Mapping[str, str]]) -> str | None:
    for message in messages:
        content = message.get("content")
        if message.get("role") != "user" or not isinstance(content, str):
            continue
        match = _HOST_RE.search(content)
        if match:
            return match.group(1)
    return None


def _finding(host: str, kind: str, match: Match) -> dict[str, object]:
    return {
        "host": host,
        "kind": kind,
        "hypothesis": _HYPOTHESES.get(kind, kind),
        "confidence": CONFIDENCE,
        "evidence": [{"id": ref.id, "quote": ref.quote} for ref in match.evidence],
        "details": dict(match.details),
    }


def _should_mistake(seed: int, error_rate: float, host: str) -> bool:
    if error_rate <= 0.0:
        return False
    if error_rate >= 1.0:
        return True
    return random.Random(f"{seed}|{host}|{SCOUT_ROLE}|mistake").random() < error_rate


def _mistake_type(seed: int, kind: str) -> str:
    try:
        index = FAULT_KINDS.index(kind)
    except ValueError:
        index = 0
    return "bad_evidence" if (seed + index) % 2 == 0 else "wrong_kind"


def _broken_id(line_id: str) -> str:
    host, separator, rest = line_id.partition("/")
    source, hash_separator, lineno = rest.partition("#")
    if separator and hash_separator and lineno.isdigit():
        return f"{host}/{source}#{int(lineno) + BROKEN_ID_OFFSET}"
    return f"{line_id}-missing"


def _apply_mistake(finding: dict[str, object], seed: int) -> dict[str, object]:
    """Return a copy of ``finding`` with exactly one seeded mistake applied."""
    kind = str(finding["kind"])
    if _mistake_type(seed, kind) == "wrong_kind":
        wrong = _WRONG_KIND.get(kind)
        if wrong is not None:
            broken = dict(finding)
            broken["kind"] = wrong
            broken["confidence"] = MISTAKE_CONFIDENCE
            return broken
    broken = dict(finding)
    evidence = [dict(ref) for ref in finding["evidence"]]  # type: ignore[union-attr]
    if evidence:
        evidence[0]["id"] = _broken_id(str(evidence[0].get("id", "")))
    broken["evidence"] = evidence
    return broken


def _fixer_findings(
    messages: Sequence[Mapping[str, str]],
) -> tuple[Mapping[str, object], ...]:
    for message in messages:
        content = message.get("content")
        if message.get("role") != "user" or not isinstance(content, str):
            continue
        marker = content.find(FINDINGS_MARKER)
        if marker == -1:
            continue
        try:
            payload = parse_json_reply(content[marker + len(FINDINGS_MARKER):])
        except ValueError:
            return ()
        findings = payload.get("findings")
        if not isinstance(findings, list):
            return ()
        return tuple(item for item in findings if isinstance(item, dict))
    return ()


def _scalar(value: object) -> bool:
    return isinstance(value, (str, int, float)) and not isinstance(value, bool)


def _proposal_params(
    action: str, details: Mapping[str, object]
) -> dict[str, str] | None:
    source = _PARAM_SOURCES.get(action)
    if source is None:
        return {}
    detail_key, param_key = source
    value = details.get(detail_key)
    if action == "set_mtu" and not _scalar(value):
        value = details.get("value")
    if not _scalar(value):
        return None
    return {param_key: str(value)}


def _evidence_ids(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [
        ref["id"] for ref in value
        if isinstance(ref, dict) and isinstance(ref.get("id"), str)
    ]


def _proposal_for(finding: Mapping[str, object]) -> dict[str, object] | None:
    kind = finding.get("kind")
    host = finding.get("host")
    if not isinstance(kind, str) or not isinstance(host, str):
        return None
    action = FAULT_ACTION.get(kind)
    if action is None:
        return None
    details = finding.get("details")
    params = _proposal_params(action, details if isinstance(details, dict) else {})
    if params is None:
        return None
    return {
        "action": action,
        "host": host,
        "params": params,
        "reason": f"Fix {kind} on {host}",
        "evidence": _evidence_ids(finding.get("evidence")),
    }


class ScriptedLLM:
    """Deterministic offline brain for the scout and fixer agents."""

    def __init__(self, seed: int = 0, error_rate: float = 0.0) -> None:
        if not 0.0 <= error_rate <= 1.0:
            raise ValueError("error_rate must be between 0.0 and 1.0")
        self.seed = seed
        self.error_rate = error_rate

    def complete(self, system: str, messages: Sequence[Mapping[str, str]]) -> LLMReply:
        role = _role(system)
        if role == SCOUT_ROLE:
            text = self._scout_reply(messages)
        else:
            text = self._fixer_reply(messages)
        return LLMReply(
            text=text,
            prompt_tokens=estimate_tokens(_prompt_text(system, messages)),
            completion_tokens=estimate_tokens(text),
        )

    def _scout_reply(self, messages: Sequence[Mapping[str, str]]) -> str:
        host = _host_from_messages(messages)
        facts = gather(messages)
        if host is None:
            return json.dumps({"action": "final", "findings": []})
        tool = next_tool(facts)
        if tool is not None:
            return json.dumps({"action": "tool", "tool": tool, "args": {"host": host}})
        return json.dumps({"action": "final", "findings": self._findings(host, facts)})

    def _findings(self, host: str, facts: Facts) -> list[dict[str, object]]:
        diagnosis = diagnose(facts)
        if diagnosis is None:
            return []
        kind, match = diagnosis
        finding = _finding(host, kind, match)
        if _should_mistake(self.seed, self.error_rate, host):
            finding = _apply_mistake(finding, self.seed)
        return [finding]

    def _fixer_reply(self, messages: Sequence[Mapping[str, str]]) -> str:
        proposals = [
            proposal
            for finding in _fixer_findings(messages)
            if (proposal := _proposal_for(finding)) is not None
        ]
        return json.dumps({"action": "final", "proposals": proposals})
