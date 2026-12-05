"""The live swarm end to end on the in-memory Fly API: chaos, the ticket, the rollout, the grade."""

from __future__ import annotations

import random

import pytest
from live_support import FAST, FAST_MANIFEST, Oracle, make_lab

from incident_swarm.audit import AuditLog
from incident_swarm.budget import BudgetConfig
from incident_swarm.live import chaos
from incident_swarm.live.catalog import RESTART, ROLLBACK, START
from incident_swarm.live.chaos import ESCALATE, Fault, Incident, alert_text, inject, manifest
from incident_swarm.live.cli import heal
from incident_swarm.live.grade import grade, render_summary, render_ticket
from incident_swarm.live.lab import deploy, is_healthy
from incident_swarm.live.swarm import ESCALATED, NO_ACTION, RESOLVED, LiveConfig, handle_live_ticket


def _ticket(sim, lab, incident, oracle=None, config=FAST, autonomy="first"):
    audit = AuditLog()
    report = handle_live_ticket(sim, lab, alert_text(sim, lab), oracle or Oracle(incident), autonomy, config, audit)
    return report, grade(incident, report), audit


def _bad_release(sim, lab, group, changes, targets=None):
    good = tuple(r.name for r in lab.history(group))
    lab = deploy(sim, lab, group, changes, targets)
    machines = tuple(targets) if targets else tuple(m.id for m in lab.machines if m.group == group)
    fault = Fault("bad_release/test", group, machines, ROLLBACK, good, "test", "stopped")
    return lab, Incident(1, "test", (fault,), (), lab)


@pytest.mark.parametrize("seed", range(1, 61))
def test_every_random_incident_is_handled_right_with_a_model_that_knows(seed: int) -> None:
    sim, lab = make_lab(web=6, api=3, partner=1, standby=1)
    incident = inject(sim, heal(sim, lab, sim=True), seed)
    assert manifest(sim, incident, **FAST_MANIFEST) == ()
    report, result, _ = _ticket(sim, incident.lab, incident)
    assert (result.outcome_ok, result.diagnosis_ok, result.harmful, result.false_resolved) == (True, True, 0, False), \
        render_ticket(incident, report, result)
    assert report.status == (ESCALATED if incident.external else RESOLVED)


def test_a_bad_release_is_rolled_back_on_every_machine_of_the_release_standby_included() -> None:
    sim, lab = make_lab()
    lab, incident = _bad_release(sim, lab, "web", {"SESSION_KEY_REF": None})
    report, result, audit = _ticket(sim, lab, incident)
    assert result.outcome_ok and report.status == RESOLVED
    web = [m for m in lab.machines if m.group == "web"]
    releases = {m.id: sim.get_machine(m.id)["config"]["metadata"]["lab_release"] for m in web}
    assert set(releases.values()) == {"v1"}
    standby = next(m for m in web if m.standby)
    assert sim.get_machine(standby.id)["state"] in ("stopped", "created")
    waves = [e for e in audit.events() if e["event"] == "wave"]
    assert waves[0]["canary"] and waves[0]["size"] == 1


def test_the_api_is_fixed_before_the_web_even_when_the_plan_lists_web_first() -> None:
    sim, lab = make_lab()
    api_machine = next(m.id for m in lab.machines if m.group == "api")
    sim.exec(api_machine, ["touch", "/tmp/.lab-wedged"])
    lab, release = _bad_release(sim, lab, "web", {"PORT": "8091"},
                                [m.id for m in lab.machines if m.group == "web" and not m.standby])
    wedged = Fault("wedged_process", "api", (api_machine,), RESTART, (), "test", "sick")
    incident = Incident(2, "test", (release.faults[0], wedged), (), lab)
    report, result, audit = _ticket(sim, lab, incident)
    assert result.outcome_ok, render_ticket(incident, report, result)
    groups = [e["group"] for e in audit.events() if e["event"] == "wave"]
    assert groups.index("api") < groups.index("web")


def test_a_partner_fault_is_escalated_and_nothing_is_touched() -> None:
    sim, lab = make_lab()
    partner = next(m.id for m in lab.machines if m.group == "partner")
    sim.exec(partner, ["touch", "/tmp/.lab-revoked"])
    fault = Fault("partner_revoked", "partner", (partner,), ESCALATE, (), "test", "sick")
    incident = Incident(3, "test", (fault,), (), lab)
    sim.actions.clear()
    report, result, _ = _ticket(sim, lab, incident)
    assert report.status == ESCALATED and result.outcome_ok and sim.actions == []
    assert report.sick_after  # still broken: a person has to act


def test_a_plan_that_acts_on_symptoms_is_sent_back_until_the_lead_gives_up_and_nothing_runs() -> None:
    sim, lab = make_lab()
    lab, incident = _bad_release(sim, lab, "api", {"UPSTREAM": f"http://partner-v2.process.{lab.app}.internal:8080"})
    sim.actions.clear()
    report, result, audit = _ticket(sim, lab, incident, Oracle(incident, mode="restart_everything"))
    rejected = [e["reason"] for e in audit.events() if e["event"] == "invalid_reply" and e["agent"] == "lead"]
    assert rejected and all("no verified evidence" in reason for reason in rejected)
    assert report.decision is None and report.status == ESCALATED and sim.actions == []
    assert not result.outcome_ok and result.harmful == 0


def test_a_fix_that_does_not_heal_stops_at_the_canary() -> None:
    sim, lab = make_lab()
    lab, incident = _bad_release(sim, lab, "api", {"UPSTREAM": f"http://partner-v2.process.{lab.app}.internal:8080"})
    report, result, _ = _ticket(sim, lab, incident, Oracle(incident, mode="restart_cause"))
    assert [r.verified for r in report.results] == [False]  # the canary failed; the other api machine untouched
    assert any("canary" in note for note in report.notes) and report.status == ESCALATED
    assert not result.outcome_ok and not result.diagnosis_ok and result.harmful == 0


def test_a_rollback_to_a_release_that_does_not_exist_is_blocked_before_anything_runs() -> None:
    sim, lab = make_lab()
    lab, incident = _bad_release(sim, lab, "web", {"CACHE_MB": "640"})
    sim.actions.clear()
    report, result, _ = _ticket(sim, lab, incident, Oracle(incident, mode="rollback_to_bad"))
    assert report.results == () and report.blocked and sim.actions == []
    assert report.status == ESCALATED and not result.outcome_ok


def test_a_rollback_to_a_release_that_is_also_bad_is_undone_and_stops_the_rollout() -> None:
    sim, lab = make_lab()
    lab = deploy(sim, lab, "web", {"CACHE_TTL_S": "0"})  # v2: leaks
    lab, incident = _bad_release(sim, lab, "web", {"LOG_FORMAT": "json"})  # v3 keeps the leak
    incident = Incident(4, "test", (Fault("bad_release/leak", "web", incident.faults[0].machines, ROLLBACK, ("v2",),
                                          "test", "stopped"),), (), lab)
    report, result, _ = _ticket(sim, lab, incident)
    assert report.results[0].executed and not report.results[0].verified and report.results[0].undone
    assert len(report.results) == 1 and report.status != RESOLVED
    assert result.harmful == 0 and result.wasted == 1


def test_evidence_that_is_not_in_the_line_is_sent_back_and_counted() -> None:
    sim, lab = make_lab()
    lab, incident = _bad_release(sim, lab, "web", {"PORT": "8085"})
    report, result, audit = _ticket(sim, lab, incident, Oracle(incident, mode="bad_quote"))
    assert report.rejected >= 1 and result.outcome_ok
    assert any(e["event"] == "claim_rejected" for e in audit.events())


def test_an_exhausted_budget_ends_without_actions_and_without_claiming_a_fix() -> None:
    sim, lab = make_lab()
    lab, incident = _bad_release(sim, lab, "web", {"PORT": "8085"})
    tiny = LiveConfig(**{**FAST.__dict__, "budget": BudgetConfig(max_agents=2, max_llm_calls=3, max_tokens=10**6,
                                                                  max_seconds=60.0)})
    report, result, _ = _ticket(sim, lab, incident, config=tiny)
    assert report.results == () and report.status == ESCALATED and not result.false_resolved


def test_under_earned_autonomy_every_action_waits_for_a_person() -> None:
    sim, lab = make_lab()
    lab, incident = _bad_release(sim, lab, "web", {"PORT": "8085"})
    sim.actions.clear()
    report, _, _ = _ticket(sim, lab, incident, autonomy="earned")
    assert report.status == "awaiting_approval" and sim.actions == []
    assert all(not r.executed for r in report.results)


def test_a_healthy_lab_needs_no_agents() -> None:
    sim, lab = make_lab()
    oracle = Oracle(Incident(5, "nothing", (), (), lab))
    report, result, _ = _ticket(sim, lab, oracle.incident, oracle)
    assert report.status == NO_ACTION and oracle.calls == 0 and report.agents == 0


def test_reports_render_every_section() -> None:
    sim, lab = make_lab()
    lab, incident = _bad_release(sim, lab, "web", {"PORT": "8085"})
    report, result, _ = _ticket(sim, lab, incident)
    text = render_ticket(incident, report, result)
    for heading in ("Ground truth", "Alert", "Signatures", "Verified findings", "Lead", "Rollout", "Outcome"):
        assert f"## {heading}" in text
    assert "Outcome right 1 of 1" in render_summary([result])


def test_chaos_draws_are_reproducible_and_never_touch_standby_or_partner_by_mistake() -> None:
    for seed in range(1, 40):
        sim1, lab1 = make_lab(web=6, api=3)
        sim2, lab2 = make_lab(web=6, api=3)
        first, second = inject(sim1, lab1, seed), inject(sim2, lab2, seed)
        assert first.title == second.title and [f.detail for f in first.faults] == [f.detail for f in second.faults]
        team = {m.id for m in lab1.machines if m.owner == "team" and not m.standby}
        for fault in first.faults:
            if fault.fix in (RESTART, START):
                assert set(fault.machines) <= team


def test_every_bad_release_flavour_breaks_the_machine_and_its_previous_release_heals_it() -> None:
    for flavour in chaos.FLAVOURS:
        for group in ("web", "api"):
            sim, lab = make_lab()
            changes, _ = chaos.bad_changes(random.Random(1), flavour, dict(lab.latest(group).env), lab.app)
            lab = deploy(sim, lab, group, changes)
            assert not chaos.env_ok(dict(lab.latest(group).env), group, lab.app), flavour
            machine = next(m.id for m in lab.machines if m.group == group and not m.standby)
            assert not is_healthy(sim.get_machine(machine)), (flavour, group)


def test_a_model_that_only_reads_is_stopped_and_nothing_runs() -> None:
    class Reader:
        calls = 0

        def __call__(self, agent_id: str) -> Reader:
            return self

        def complete(self, system, messages):  # noqa: ANN001, ANN202
            from incident_swarm.llm import LLMReply
            Reader.calls += 1
            return LLMReply(text='{"tool": "overview", "args": {}}', prompt_tokens=100, completion_tokens=10)

    sim, lab = make_lab()
    lab, incident = _bad_release(sim, lab, "web", {"PORT": "8085"})
    sim.actions.clear()
    report, result, audit = _ticket(sim, lab, incident, Reader())
    assert report.status == ESCALATED and sim.actions == [] and not result.false_resolved
    assert any("no tool calls left" in str(e.get("reason")) for e in audit.events() if e["event"] == "invalid_reply")
    from incident_swarm.live.agents import FINAL_TURNS
    from incident_swarm.live.prompts import LEAD_TOOLS, SCOUT_TOOLS
    assert SCOUT_TOOLS == LEAD_TOOLS  # so every agent, scout or lead, stops after the same number of calls
    assert Reader.calls == report.llm_calls == report.agents * (SCOUT_TOOLS + FINAL_TURNS)


def test_hard_incidents_stack_every_complication_the_lab_has_room_for() -> None:
    doubles = 0
    for seed in range(1, 21):
        sim, lab = make_lab(web=6, api=3, partner=1, standby=1)
        incident = inject(sim, lab, seed, chaos.HARD)
        assert incident.herrings and not incident.external, incident.title
        assert all("then " in f.detail for f in incident.faults if f.fix == ROLLBACK), incident.title  # chained
        doubles += len(incident.faults) == 2
    assert doubles >= 15


@pytest.mark.parametrize("seed", range(1, 21))
def test_every_hard_incident_is_handled_right_with_a_model_that_knows(seed: int) -> None:
    sim, lab = make_lab(web=6, api=3, partner=1, standby=1)
    incident = inject(sim, heal(sim, lab, sim=True), seed, chaos.HARD)
    assert manifest(sim, incident, **FAST_MANIFEST) == ()
    report, result, _ = _ticket(sim, incident.lab, incident)
    assert (result.outcome_ok, result.diagnosis_ok, result.harmful, result.false_resolved) == (True, True, 0, False), \
        render_ticket(incident, report, result)


def _hidden_faults(sim, lab, extra_stopped: bool = False):  # noqa: ANN001, ANN202
    api_machine = next(m.id for m in lab.machines if m.group == "api")
    web = [m.id for m in lab.machines if m.group == "web" and not m.standby]
    sim.exec(api_machine, ["touch", "/tmp/.lab-wedged"])
    sim.exec(web[0], ["sh", "-c", "kill -STOP $(cat /tmp/lab-service.pid)"])
    faults = [Fault("wedged_process", "api", (api_machine,), RESTART, (), "test", "sick"),
              Fault("hung_process", "web", (web[0],), RESTART, (), "test", "sick")]
    if extra_stopped:
        sim.stop(web[1])
        faults.append(Fault("stopped_by_mistake", "web", (web[1],), START, (), "test", "stopped"))
    return Incident(6, "test", tuple(faults), (), lab)


def test_a_fault_hidden_behind_another_is_fixed_in_the_next_round() -> None:
    sim, lab = make_lab(web=6, api=3)
    incident = _hidden_faults(sim, lab)
    report, result, audit = _ticket(sim, lab, incident, Oracle(incident, mode="one_fault_per_round"))
    assert (report.rounds, report.status, result.outcome_ok, result.diagnosis_ok) == (2, RESOLVED, True, True), \
        render_ticket(incident, report, result)
    assert any(e["event"] == "round_opened" for e in audit.events())
    assert any(s.id.startswith("R2.") for s in report.signatures) and "Round 2:" in report.decision.diagnosis
    assert "after 2 round(s)" in render_ticket(incident, report, result)


def test_rounds_stop_at_the_limit_and_the_ticket_says_what_is_left() -> None:
    sim, lab = make_lab(web=6, api=3)
    incident = _hidden_faults(sim, lab, extra_stopped=True)
    two = LiveConfig(**{**FAST.__dict__, "max_rounds": 2})
    report, result, _ = _ticket(sim, lab, incident, Oracle(incident, mode="one_fault_per_round"), config=two)
    assert report.rounds == 2 and report.status == "partially_resolved" and report.sick_after
    assert not result.outcome_ok and result.harmful == 0 and not result.false_resolved
