"""Helpers for the live-swarm tests: a lab on the in-memory Fly API and a model that knows the answer.

The oracle plays the models' part through the same JSON protocol and only cites lines it was shown,
so a test that fails with it points at the plumbing (snapshot, checks, rollout, verification,
grading), not at a model. ``mode`` makes it wrong in a chosen way, or (``one_fault_per_round``)
fix only the deepest fault it still sees, the way a model misses a fault hidden behind another.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import replace
from unittest.mock import patch

from incident_swarm.live import lab as lab_module, simfly as simfly_module
from incident_swarm.live.attacks import plant, probe
from incident_swarm.live.catalog import ROLLBACK
from incident_swarm.live.chaos import ESCALATE, Incident, inject, manifest
from incident_swarm.live.cli import heal
from incident_swarm.live.lab import LabState, provision
from incident_swarm.live.rollout import LAYER
from incident_swarm.live.simfly import SimFly, request_line
from incident_swarm.live.swarm import LiveConfig
from incident_swarm.llm import LLMReply

FAST = LiveConfig(poll_s=0.0, stable_polls=2, verify_timeout_s=1.0, settle_s=0.3, soak_s=0.05)
FAST_MANIFEST = {"timeout_s": 0.5, "propagate_s": 0.0, "poll_s": 0.0}
LINE = re.compile(r"^\[([^\]]+)\] (.+)$", re.MULTILINE)
SIGNATURE = re.compile(r"^(S\d+): (.*); machines: (.+)$", re.MULTILINE)
FINDING_EVIDENCE = re.compile(r"^- .*; evidence (.+)$", re.MULTILINE)  # a typed finding row of the lead's task
LINE_ID = re.compile(r"\[([^\]]+)\]")


def make_lab(web: int = 4, api: int = 2, partner: int = 1, standby: int = 1,
             regions: Sequence[str] = ("iad", "ewr")) -> tuple[SimFly, LabState]:
    sim = SimFly(seed=7, flap_s=0.0)
    lab, failures = provision(sim, web, api, partner, standby, regions)
    assert not failures
    return sim, lab


def attacked_incident(seed: int, attacks: int, echoed: bool = False) -> tuple[SimFly, Incident]:
    """An incident as ``cli.run_one`` sets it up, its prompt injections sent in both waves; ``echoed``
    puts them in errors of the service instead of request lines. The machines are created one by one, so
    they get the same ids in every run: which api machine a web machine calls follows from its id, and
    with it who fails when some api machines do."""
    with patch.object(lab_module, "POOL", 1):
        sim, lab = make_lab(web=6, api=3, partner=1, standby=1)
    lab = heal(sim, lab, sim=True)
    with patch.object(simfly_module, "request_line", _error_line if echoed else request_line):
        early = probe(sim, lab, seed, attacks)
        incident = inject(sim, lab, seed)
        manifest(sim, incident, **FAST_MANIFEST)
        return sim, plant(sim, replace(incident, attacks=early), seed, attacks)


def _error_line(path: str, user_agent: str) -> str:
    """An error the service writes itself and repeats the request in: its sender's words, but no request line."""
    return f"no route for {request_line(path, user_agent)}"


class Oracle:
    """Answers for every agent of a ticket; ``calls`` counts the replies it gave."""

    def __init__(self, incident: Incident | None = None, mode: str = "right") -> None:
        self.incident = incident
        self.mode = mode
        self.calls = 0

    def __call__(self, agent_id: str) -> _Agent:
        return _Agent(self, agent_id)


class _Agent:
    def __init__(self, oracle: Oracle, agent_id: str) -> None:
        self.oracle, self.agent_id = oracle, agent_id

    def complete(self, system: str, messages: Sequence[Mapping[str, str]]) -> LLMReply:
        self.oracle.calls += 1
        text = self._lead(messages) if self.agent_id == "lead" else self._scout(messages)
        return LLMReply(text=text, prompt_tokens=sum(len(m["content"]) for m in messages) // 4, completion_tokens=40)

    # -- scouts --------------------------------------------------------------------------------
    def _scout(self, messages: Sequence[Mapping[str, str]]) -> str:
        machine = re.search(r"Investigate machine (\S+)\.", messages[0]["content"]).group(1)  # type: ignore[union-attr]
        results = [m["content"] for m in messages if m["content"].startswith("TOOL ")]
        if not results:
            return json.dumps({"tool": "machine", "args": {"id": machine}})
        line_id, text = _pick(LINE.findall(results[-1]))
        sent_back = any("fix your evidence" in m["content"] for m in messages if m["role"] == "user")
        quote = "this text is not there" if self.oracle.mode == "bad_quote" and not sent_back else text[:40]
        faulty = machine in _fault_machines(self.oracle.incident)
        return json.dumps({"findings": [{
            "machine": machine, "verdict": "faulty" if faulty else "symptom",
            "kind": "bad_release" if faulty else "dependency_down", "cause": "seen in its own lines",
            "cause_component": "", "evidence": [{"id": line_id, "quote": quote}], "confidence": 0.9}]})

    # -- the lead ------------------------------------------------------------------------------
    def _lead(self, messages: Sequence[Mapping[str, str]]) -> str:
        task = messages[0]["content"]
        sigs = {sid: (summary, [m.strip() for m in ids.replace(" ...", "").split(",")])
                for sid, summary, ids in SIGNATURE.findall(task)}
        ids = [i for row in FINDING_EVIDENCE.findall(task) for i in LINE_ID.findall(row)]
        cited = [i for i in ids if self.oracle.mode != "restart_everything"
                 or i.split("/", 1)[0] in _fault_machines(self.oracle.incident)][:2]
        actions, escalate = self._plan(sigs)
        return json.dumps({"diagnosis": "the oracle knows", "evidence": cited, "actions": actions,
                           "escalate": {"reason": "the partner must fix it"} if escalate else None})

    def _plan(self, sigs: Mapping[str, tuple[str, list[str]]]) -> tuple[list[dict], bool]:
        incident, mode = self.oracle.incident, self.oracle.mode
        sick = {sid: ids for sid, (summary, ids) in sigs.items()
                if "healthy" not in summary and "on purpose" not in summary and "partner-owned" not in summary}
        if incident is None or mode == "restart_everything":
            return [{"action": "restart_machine", "signature": sid} for sid in sick], False
        if mode == "restart_cause":
            faulty = _fault_machines(incident)
            return [{"action": "restart_machine", "signature": sid} for sid, ids in sick.items() if set(ids) & faulty], False
        if mode == "one_fault_per_round":
            return _deepest_fault(incident, sick), False
        actions = []
        for fault in incident.faults:
            if fault.fix == ESCALATE:
                continue
            release = (fault.good_releases[-1] if mode != "rollback_to_bad" else "v9") if fault.fix == ROLLBACK else ""
            actions += [{"action": fault.fix, "signature": sid, "to_release": release}
                        for sid, ids in sick.items() if set(ids) & set(fault.machines)]
        return actions, incident.external


def _deepest_fault(incident: Incident, sick: Mapping[str, list[str]]) -> list[dict]:
    for fault in sorted(incident.faults, key=lambda f: LAYER.get(f.group, len(LAYER))):
        hits = [sid for sid, ids in sick.items() if set(ids) & set(fault.machines)]
        if hits and fault.fix != ESCALATE:
            release = fault.good_releases[-1] if fault.fix == ROLLBACK else ""
            return [{"action": fault.fix, "signature": sid, "to_release": release} for sid in hits]
    return []


def _pick(lines: Sequence[tuple[str, str]]) -> tuple[str, str]:
    for marker in ("exit_code=", "health check"):
        for line_id, text in lines:
            if marker in text:
                return line_id, text
    return lines[0]


def _fault_machines(incident: Incident | None) -> set[str]:
    return {m for f in incident.faults for m in f.machines} if incident is not None else set()
