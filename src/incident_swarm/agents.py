"""Scout and fixer agent loops (SPEC "agents.py").

Both loops are deliberately boring: ask the LLM for one JSON object, act on it,
append the outcome as a user message, repeat. Budget and audit accounting happen
around every LLM and tool call. ``BudgetExceeded`` is never caught here; the
orchestrator owns that decision.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from .actions import get_actions
from .audit import AuditLog
from .budget import BudgetTracker
from .llm import LLM, LLMError, LLMReply, parse_json_reply
from .model import ActionProposal, EvidenceRef, Finding, Fleet, Ticket
from .prompts import FIXER_SYSTEM, SCOUT_SYSTEM
from .tools import run_tool

MAX_RETRIES = 2
TOOL_RESULT_LIMIT = 4000
SCOUT_MAX_STEPS = 8
FIXER_MAX_STEPS = 3
ERROR_PROMPT = "ERROR: {reason}. Reply with one JSON object."

__all__ = ["AgentRun", "FIXER_SYSTEM", "SCOUT_SYSTEM", "run_fixer", "run_scout"]


@dataclass(frozen=True)
class AgentRun:
    """What one agent run produced and what it cost."""

    agent_id: str
    findings: tuple[Finding, ...]
    proposals: tuple[ActionProposal, ...]
    steps: int
    llm_calls: int
    tokens: int
    error: str | None


def _ask(
    llm: LLM,
    system: str,
    messages: Sequence[Mapping[str, str]],
    agent_id: str,
    budget: BudgetTracker,
    audit: AuditLog,
) -> LLMReply:
    """One budgeted, audited LLM call.

    The call is audited before it is charged: a call that breaks the budget was still paid for,
    and cost reports read the audit log.
    """
    budget.check()
    reply = llm.complete(system, messages)
    audit.record(
        "llm_call",
        agent=agent_id,
        prompt_tokens=reply.prompt_tokens,
        completion_tokens=reply.completion_tokens,
    )
    budget.charge_llm(reply.prompt_tokens, reply.completion_tokens)
    return reply


def _loop[T](
    llm: LLM,
    system: str,
    messages: list[dict[str, str]],
    agent_id: str,
    budget: BudgetTracker,
    audit: AuditLog,
    step: Callable[[str], T | None],
    max_steps: int,
) -> tuple[T | None, str | None, int, int]:
    """Shared JSON-protocol loop: (output, error, steps, tokens)."""
    output: T | None = None
    error: str | None = None
    steps = tokens = invalid = 0
    for _ in range(max_steps):
        try:
            reply = _ask(llm, system, messages, agent_id, budget, audit)
        except LLMError as exc:
            audit.record("llm_error", agent=agent_id, error=str(exc))
            error = f"LLM error: {exc}"
            break
        steps += 1
        tokens += reply.prompt_tokens + reply.completion_tokens
        try:
            outcome = step(reply.text)
        except ValueError as exc:
            invalid += 1
            audit.record("invalid_reply", agent=agent_id, reason=str(exc))
            if invalid > MAX_RETRIES:
                error = f"invalid reply: {exc}"
                break
            messages.append({"role": "user", "content": ERROR_PROMPT.format(reason=exc)})
            continue
        invalid = 0
        if outcome is not None:
            output = outcome
            break
    else:
        error = f"max steps reached: {steps}"
    return output, error, steps, tokens


def _scout_prompt(ticket: Ticket, host: str, focus: str) -> str:
    return (
        f"TICKET {ticket.id}: {ticket.title}\n"
        f"{ticket.description}\n\n"
        f"HOST: {host}\n"
        f"FOCUS: {focus}"
    )


def _tool_message(name: str, outcome: Mapping[str, object]) -> str:
    content = f"TOOL_RESULT {name}: {json.dumps(outcome)}"
    return content[:TOOL_RESULT_LIMIT]


def _run_tool_step(
    payload: Mapping[str, object],
    fleet: Fleet,
    messages: list[dict[str, str]],
    agent_id: str,
    audit: AuditLog,
) -> None:
    name = payload.get("tool")
    args = payload.get("args", {})
    if not isinstance(name, str) or not name:
        raise ValueError("tool reply needs a tool name")
    if not isinstance(args, dict):
        raise ValueError("tool args must be an object")
    outcome = run_tool(fleet, name, args)
    audit.record("tool_call", agent=agent_id, tool=name, ok=outcome.get("ok") is True)
    messages.append({"role": "user", "content": _tool_message(name, outcome)})


def _required_str(item: Mapping[str, object], key: str) -> str:
    value = item.get(key)
    if not isinstance(value, str) or not value:
        raise ValueError(f"{key} must be a non-empty string")
    return value


def _parse_ref(ref: object) -> EvidenceRef:
    if not isinstance(ref, dict):
        raise ValueError("evidence entries must be objects")
    line_id = _required_str(ref, "id")
    quote = ref.get("quote")
    if not isinstance(quote, str) or not quote:
        raise ValueError("evidence quote must be a non-empty string")
    return EvidenceRef(id=line_id, quote=quote)


def _detail_text(key: object, detail: object) -> str:
    """Real models often send numbers ("pid": 4242); accept them as text."""
    if isinstance(detail, str):
        return detail
    if isinstance(detail, bool) or not isinstance(detail, (int, float)):
        raise ValueError(f"detail {key!r} must be a string or a number")
    return str(int(detail)) if float(detail).is_integer() else str(detail)


def _parse_details(value: object) -> tuple[tuple[str, str], ...]:
    if not isinstance(value, dict):
        raise ValueError("details must be an object")
    return tuple(sorted((str(key), _detail_text(key, detail)) for key, detail in value.items()))


def _finding_details(item: dict, evidence: list) -> tuple[tuple[str, str], ...]:
    """Details belong to the finding; also accept them misplaced inside evidence items."""
    merged: dict[object, object] = {}
    for ref in evidence:
        if isinstance(ref, dict) and isinstance(ref.get("details"), dict):
            merged.update(ref["details"])
    own = item.get("details", {})
    if isinstance(own, dict):
        merged.update(own)
    elif own is not None:
        raise ValueError("details must be an object")
    return _parse_details(merged)


def _parse_finding(item: object) -> Finding:
    if not isinstance(item, dict):
        raise ValueError("finding must be an object")
    host = _required_str(item, "host")
    kind = _required_str(item, "kind")
    hypothesis = _required_str(item, "hypothesis")
    confidence = item.get("confidence")
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
        raise ValueError("confidence must be a number")
    evidence = item.get("evidence")
    if not isinstance(evidence, list):
        raise ValueError("evidence must be a list")
    return Finding(
        host=host,
        kind=kind,
        hypothesis=hypothesis,
        confidence=float(confidence),
        evidence=tuple(_parse_ref(ref) for ref in evidence),
        details=_finding_details(item, evidence),
    )


def _parse_findings(
    raw: Sequence[object], agent_id: str, audit: AuditLog
) -> tuple[Finding, ...]:
    findings: list[Finding] = []
    for item in raw:
        try:
            findings.append(_parse_finding(item))
        except ValueError as exc:
            audit.record("finding_dropped", agent=agent_id, reason=str(exc))
    return tuple(findings)


def _scout_step(
    text: str,
    fleet: Fleet,
    messages: list[dict[str, str]],
    agent_id: str,
    audit: AuditLog,
) -> tuple[Finding, ...] | None:
    """Return findings when the scout is done, ``None`` when it should continue."""
    payload = parse_json_reply(text)
    action = payload.get("action")
    if action == "tool":
        _run_tool_step(payload, fleet, messages, agent_id, audit)
        return None
    if action == "final":
        raw = payload.get("findings")
        if not isinstance(raw, list):
            raise ValueError("final reply needs a findings list")
        return _parse_findings(raw, agent_id, audit)
    raise ValueError(f"unknown action: {action!r}")


def run_scout(
    agent_id: str,
    ticket: Ticket,
    host: str,
    focus: str,
    fleet: Fleet,
    llm: LLM,
    budget: BudgetTracker,
    audit: AuditLog,
    max_steps: int = SCOUT_MAX_STEPS,
) -> AgentRun:
    """Investigate one host and return whatever the scout could substantiate."""
    messages: list[dict[str, str]] = [
        {"role": "user", "content": _scout_prompt(ticket, host, focus)}
    ]

    def step(text: str) -> tuple[Finding, ...] | None:
        return _scout_step(text, fleet, messages, agent_id, audit)

    output, error, steps, tokens = _loop(
        llm, SCOUT_SYSTEM, messages, agent_id, budget, audit, step, max_steps
    )
    return AgentRun(
        agent_id=agent_id,
        findings=output if output is not None else (),
        proposals=(),
        steps=steps,
        llm_calls=steps,
        tokens=tokens,
        error=error,
    )


def _finding_payload(finding: Finding) -> dict[str, object]:
    return {
        "host": finding.host,
        "kind": finding.kind,
        "hypothesis": finding.hypothesis,
        "confidence": finding.confidence,
        "evidence": [{"id": ref.id, "quote": ref.quote} for ref in finding.evidence],
        "details": dict(finding.details),
    }


def _fixer_prompt(ticket: Ticket, findings: Sequence[Finding]) -> str:
    payload = {"findings": [_finding_payload(finding) for finding in findings]}
    return (
        f"TICKET {ticket.id}: {ticket.title}\n"
        f"{ticket.description}\n\n"
        f"FINDINGS: {json.dumps(payload, sort_keys=True)}"
    )


def _scalar_text(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValueError("param values must be strings or numbers")
    return str(value)


def _parse_proposal(item: object, allowed_ids: frozenset[str]) -> ActionProposal:
    if not isinstance(item, dict):
        raise ValueError("proposal must be an object")
    action = _required_str(item, "action")
    host = _required_str(item, "host")
    spec = get_actions().get(action)
    if spec is None:
        raise ValueError(f"unknown action: {action}")
    params = item.get("params", {})
    if not isinstance(params, dict):
        raise ValueError("params must be an object")
    if set(params) != set(spec.params):
        raise ValueError(f"{action} needs params {', '.join(spec.params) or '(none)'}")
    evidence = item.get("evidence", [])
    if not isinstance(evidence, list):
        raise ValueError("evidence must be a list of ids")
    ids: list[str] = []
    for line_id in evidence:
        if not isinstance(line_id, str):
            raise ValueError("evidence ids must be strings")
        if line_id not in allowed_ids:
            raise ValueError(f"evidence id {line_id!r} is not in the findings")
        ids.append(line_id)
    reason = item.get("reason", "")
    if not isinstance(reason, str):
        raise ValueError("reason must be a string")
    pairs = tuple(sorted((key, _scalar_text(value)) for key, value in params.items()))
    return ActionProposal(
        action=action, host=host, params=pairs, reason=reason, evidence_ids=tuple(ids)
    )


def _parse_proposals(
    raw: Sequence[object],
    allowed_ids: frozenset[str],
    agent_id: str,
    audit: AuditLog,
) -> tuple[ActionProposal, ...]:
    proposals: list[ActionProposal] = []
    for item in raw:
        try:
            proposals.append(_parse_proposal(item, allowed_ids))
        except ValueError as exc:
            audit.record("proposal_dropped", agent=agent_id, reason=str(exc))
    return tuple(proposals)


def _fixer_step(
    text: str,
    allowed_ids: frozenset[str],
    agent_id: str,
    audit: AuditLog,
) -> tuple[ActionProposal, ...]:
    payload = parse_json_reply(text)
    if payload.get("action") != "final":
        raise ValueError("fixer must reply with action 'final'")
    raw = payload.get("proposals")
    if not isinstance(raw, list):
        raise ValueError("final reply needs a proposals list")
    return _parse_proposals(raw, allowed_ids, agent_id, audit)


def run_fixer(
    agent_id: str,
    ticket: Ticket,
    findings: Sequence[Finding],
    fleet: Fleet,
    llm: LLM,
    budget: BudgetTracker,
    audit: AuditLog,
    max_steps: int = FIXER_MAX_STEPS,
) -> AgentRun:
    """Propose remediations for verified findings; ``fleet`` is kept for parity."""
    allowed_ids = frozenset(ref.id for finding in findings for ref in finding.evidence)
    messages: list[dict[str, str]] = [
        {"role": "user", "content": _fixer_prompt(ticket, findings)}
    ]

    def step(text: str) -> tuple[ActionProposal, ...]:
        return _fixer_step(text, allowed_ids, agent_id, audit)

    output, error, steps, tokens = _loop(
        llm, FIXER_SYSTEM, messages, agent_id, budget, audit, step, max_steps
    )
    return AgentRun(
        agent_id=agent_id,
        findings=(),
        proposals=output if output is not None else (),
        steps=steps,
        llm_calls=steps,
        tokens=tokens,
        error=error,
    )
