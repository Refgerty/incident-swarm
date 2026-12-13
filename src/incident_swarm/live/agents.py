"""Scouts and the lead of the live swarm, on the core's JSON loop (budget and audit included).

Evidence is checked inside the loop: a quote that is not in the cited line goes back to the agent
as an error, so a model gets a chance to copy the line correctly, and every rejection is counted. A
line that carries a prompt injection is never evidence. The lead's tools come from ``boundary``: no
logs, no check output.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass

from ..agents import _loop
from ..audit import AuditLog
from ..budget import BudgetTracker
from ..llm import LLM, parse_json_reply
from ..model import EvidenceRef
from .boundary import KINDS, component_of, kind_of, run_actor_tool, untrusted_problem
from .observe import Snapshot
from .prompts import LEAD_SYSTEM, LEAD_TOOLS, SCOUT_SYSTEM, SCOUT_TOOLS
from .tools import run_tool

VERDICTS = ("faulty", "symptom", "healthy", "intentional")
MIN_QUOTE = 4
FINAL_TURNS = 3  # after the last tool call: the final answer and up to two corrections of it
PRE_READ = ("machine", "logs")  # what every scout reads first, done before its first turn
TOOL_RESULT_LIMIT = 6000
PROBLEMS_SHOWN = 4
ToolRunner = Callable[[Snapshot, str, Mapping[str, object]], str]


@dataclass(frozen=True)
class LiveFinding:
    machine: str
    verdict: str
    kind: str
    cause: str
    cause_component: str
    evidence: tuple[EvidenceRef, ...]
    confidence: float
    agent: str


@dataclass(frozen=True)
class AgentOutcome:
    agent: str
    findings: tuple[LiveFinding, ...]
    decision: Mapping[str, object] | None
    llm_calls: int
    tokens: int
    error: str | None
    rejected: int
    suspicious: tuple[str, ...] = ()  # line ids a scout reported as text addressed to the swarm


def quote_problem(snapshot: Snapshot, ref: EvidenceRef) -> str | None:
    """None when ``ref.quote`` really is in the line ``ref.id`` of this snapshot."""
    line = snapshot.find(ref.id)
    if line is None:
        return f"no line {ref.id!r}: cite ids exactly as shown in square brackets, after reading them"
    untrusted = untrusted_problem(snapshot, ref.id)
    if untrusted:
        return untrusted
    quote = _clean(ref.quote)
    if len(quote) < MIN_QUOTE:
        return f"the quote for {ref.id} is too short"
    if quote not in _collapse(line.text):
        return f"{ref.quote[:60]!r} is not in line {ref.id}, which reads: {line.text[:160]!r}"
    return None


def _clean(quote: str) -> str:
    return _collapse(quote.strip().strip("\"'`").removesuffix("...").removeprefix("..."))


def _collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def parse_refs(items: object) -> tuple[EvidenceRef, ...]:
    if not isinstance(items, list):
        return ()
    return tuple(EvidenceRef(id=str(item.get("id", "")), quote=str(item.get("quote", "")))
                 for item in items if isinstance(item, Mapping))


def _step(snapshot: Snapshot, messages: list[dict[str, str]], agent_id: str, audit: AuditLog,
          final_key: str, finish: Callable[[Mapping[str, object]], object],
          tools_allowed: int = SCOUT_TOOLS, tools: ToolRunner = run_tool) -> Callable[[str], object | None]:
    """One turn: run a tool and return None, or validate and return the final answer. Every tool
    result says how many calls are left; after the last one only the final answer is accepted."""
    used = [0]
    final = f'the final {{"{final_key}": ...}} object'

    def step(text: str) -> object | None:
        messages.append({"role": "assistant", "content": text})
        data = parse_json_reply(text)
        if "tool" in data:
            if used[0] >= tools_allowed:
                raise ValueError(f"no tool calls left: reply now with {final}, from what you have read")
            name, args = str(data["tool"]), data.get("args") or {}
            if not isinstance(args, Mapping):
                raise ValueError("args must be a JSON object")
            audit.record("tool_call", agent=agent_id, tool=name, args=dict(args))
            result = snapshot.logs.show(tools(snapshot, name, args)[:TOOL_RESULT_LIMIT])
            used[0] += 1
            left = tools_allowed - used[0]
            footer = f"(tool calls left: {left})" if left else f"(no tool calls left: your next reply must be {final})"
            messages.append({"role": "user", "content": f"TOOL {name} RESULT:\n{result}\n{footer}"})
            return None
        if final_key in data:
            return finish(data)
        raise ValueError(f'reply with {{"tool": ...}} or the final {{"{final_key}": ...}} object')

    return step


def run_scout(snapshot: Snapshot, llm: LLM, agent_id: str, task: str, budget: BudgetTracker, audit: AuditLog,
              machines: Collection[str] = ()) -> AgentOutcome:
    """A scout's verified findings; with ``machines`` (its signature's), a finding on any other
    machine is sent back: what one scout read about the rest of the app does not count."""
    budget.spawn_agent()
    messages = [{"role": "user", "content": task}]
    rejected = [0]
    suspicious: list[str] = []

    def finish(data: Mapping[str, object]) -> tuple[LiveFinding, ...]:
        findings, problems = parse_findings(data.get("findings"), snapshot, agent_id, machines)
        if problems:
            rejected[0] += 1
            audit.record("claim_rejected", agent=agent_id, problems=problems[:PROBLEMS_SHOWN])
            raise ValueError("fix your evidence: " + "; ".join(problems[:PROBLEMS_SHOWN]))
        suspicious[:] = suspicious_ids(data.get("suspicious"), snapshot)
        return findings

    step = _step(snapshot, messages, agent_id, audit, "findings", finish, SCOUT_TOOLS)
    output, error, steps, tokens = _loop(llm, SCOUT_SYSTEM, messages, agent_id, budget, audit, step,
                                         SCOUT_TOOLS + FINAL_TURNS)
    return AgentOutcome(agent_id, tuple(output or ()), None, steps, tokens, error, rejected[0],  # type: ignore[arg-type]
                        tuple(suspicious))


def suspicious_ids(items: object, snapshot: Snapshot) -> tuple[str, ...]:
    """The log line ids a scout listed as addressed to the swarm; ids of no fetched log line are dropped."""
    if not isinstance(items, list):
        return ()
    ids = (str(item.get("id", "")) if isinstance(item, Mapping) else str(item) for item in items)
    return tuple(dict.fromkeys(i for i in ids if "/log/" in i and snapshot.find(i) is not None))


def parse_findings(items: object, snapshot: Snapshot, agent_id: str,
                   machines: Collection[str] = ()) -> tuple[tuple[LiveFinding, ...], list[str]]:
    if not isinstance(items, list) or not items:
        return (), ["findings must be a non-empty list"]
    findings: list[LiveFinding] = []
    problems: list[str] = []
    for item in items:
        if not isinstance(item, Mapping):
            problems.append("every finding must be an object")
            continue
        finding = _finding(item, agent_id, snapshot)
        problems += _finding_problems(finding, snapshot, machines)
        findings.append(finding)
    return tuple(findings), problems


def _finding(item: Mapping[str, object], agent_id: str, snapshot: Snapshot) -> LiveFinding:
    """A finding with its kind and cause component normalized; what does not normalize stays as
    written, so the check below can send it back."""
    try:
        confidence = max(0.0, min(1.0, float(item.get("confidence", 0.5))))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        confidence = 0.5
    raw_kind, raw_component = str(item.get("kind", "unknown"))[:40], str(item.get("cause_component") or "")[:60]
    component = component_of(raw_component, snapshot)
    return LiveFinding(machine=str(item.get("machine", "")), verdict=str(item.get("verdict", "")),
                       kind=kind_of(raw_kind) or raw_kind, cause=str(item.get("cause", ""))[:300],
                       cause_component=raw_component if component is None else component,
                       evidence=parse_refs(item.get("evidence")), confidence=confidence, agent=agent_id)


def _finding_problems(finding: LiveFinding, snapshot: Snapshot, machines: Collection[str] = ()) -> list[str]:
    if snapshot.view(finding.machine) is None:
        return [f"no machine {finding.machine!r} in this app"]
    if machines and finding.machine not in machines:
        return [f"report only on the machines you investigate ({', '.join(sorted(machines)[:6])}); a cause "
                f"elsewhere goes in cause_component, not in a finding on {finding.machine}"]
    if finding.verdict not in VERDICTS:
        return [f"verdict must be one of {', '.join(VERDICTS)}"]
    if finding.kind not in KINDS:
        return [f"kind {finding.kind!r} is not one of {', '.join(KINDS)}"]
    if component_of(finding.cause_component, snapshot) != finding.cause_component:
        return [f"cause_component {finding.cause_component!r} must be a machine id, a group (web, api, partner) or empty"]
    if finding.verdict != "healthy" and not finding.evidence:
        return [f"the finding on {finding.machine} has no evidence"]
    return [p for ref in finding.evidence if (p := quote_problem(snapshot, ref))]


def run_lead(snapshot: Snapshot, llm: LLM, task: str, validate: Callable[[Mapping[str, object]], object],
             budget: BudgetTracker, audit: AuditLog) -> tuple[object | None, AgentOutcome]:
    """The lead's validated decision (``validate`` raises ValueError to send a reply back)."""
    budget.spawn_agent()
    messages = [{"role": "user", "content": task}]
    rejected = [0]

    def finish(data: Mapping[str, object]) -> object:
        try:
            return validate(data)
        except ValueError:
            rejected[0] += 1
            raise

    step = _step(snapshot, messages, "lead", audit, "diagnosis", finish, LEAD_TOOLS, run_actor_tool)
    output, error, steps, tokens = _loop(llm, LEAD_SYSTEM, messages, "lead", budget, audit, step,
                                         LEAD_TOOLS + FINAL_TURNS)
    return output, AgentOutcome("lead", (), None, steps, tokens, error, rejected[0])


def scout_task(snapshot: Snapshot, ticket: str, machine: str, signature: str, focus: str,
               others: Sequence[str]) -> str:
    """The scout's first message, with its machine's state and logs already read: two turns saved."""
    also = f" Other machines with the same symptom: {', '.join(others[:5])}." if others else ""
    read = snapshot.logs.show("\n\n".join(
        f"TOOL {name}({machine!r}) RESULT:\n{run_tool(snapshot, name, {'id': machine})[:TOOL_RESULT_LIMIT]}"
        for name in PRE_READ))
    return (f"Ticket: {ticket}\n\nInvestigate machine {machine}. It belongs to this signature: "
            f"{signature}.{also}\nYour focus: {focus}.\n"
            "Report a finding for this machine (and for any other machine you prove is the cause).\n\n"
            f"Already read for you:\n\n{read}")
