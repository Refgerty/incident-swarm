"""What failed a minute ago may pass by now: the swarm looks again before it objects to a plan that
leaves a machine alone, and before it restarts one.

Learned on real machines: a failing check can outlive its cause. A web machine still showed the
error of an api that was healthy again. The lead left it alone, the check on its plan objected, and
the machine was restarted for nothing.
"""

from __future__ import annotations

import pytest
from live_support import FAST, Oracle, make_lab

from incident_swarm.audit import AuditLog
from incident_swarm.budget import BudgetTracker
from incident_swarm.live.catalog import RESTART, ROLLBACK, LiveAction, LiveResult
from incident_swarm.live.chaos import Fault, Incident
from incident_swarm.live.decision import symptom_doubt
from incident_swarm.live.flyapi import FlyError
from incident_swarm.live.lab import LabState, deploy
from incident_swarm.live.observe import signatures, take_snapshot
from incident_swarm.live.rollout import roll_out
from incident_swarm.live.simfly import SimFly
from incident_swarm.live.swarm import (ESCALATED, NO_ACTION, RESOLVED, LiveReport, Round, another_round, follow_up,
                                       handle_live_ticket, status_of)

WEDGE = ("sh", "-c", "touch /tmp/.lab-wedged")
FREEZE = ("kill", "-STOP", "1")  # answers nothing: another signature than a wedged worker pool


def group(lab: LabState, name: str) -> list[str]:
    return [m.id for m in lab.machines if m.group == name and not m.standby]


def restarts(sim: SimFly) -> list[str]:
    return [machine for action, machine in sim.actions if action == "restart"]


def run(sim: SimFly, lab: LabState, actions: list[LiveAction]) -> tuple[dict[str, LiveResult], str | None, AuditLog]:
    """Roll the actions out from a snapshot taken now."""
    audit = AuditLog()
    results, stopped = roll_out(sim, take_snapshot(sim, lab), actions, "first", FAST, BudgetTracker(FAST.budget), audit)
    return {r.action.machine: r for r in results}, stopped, audit


# -- before the check on the plan objects --------------------------------------------------------
def test_a_plan_may_leave_a_machine_alone_that_passes_by_now() -> None:
    sim, lab = make_lab(web=3, api=2, standby=0)
    frozen = group(lab, "web")[:2]
    for machine in frozen:
        sim.exec(machine, FREEZE)
    snapshot = take_snapshot(sim, lab)
    sigs = signatures(snapshot)

    assert "(2 web machine(s)) still fails" in symptom_doubt(snapshot, sigs, set())
    assert "(1 web machine(s)) still fails" in symptom_doubt(snapshot, sigs, set(), lambda ids: frozenset(frozen[:1]))
    assert symptom_doubt(snapshot, sigs, set(), lambda ids: frozenset(ids)) == ""


@pytest.mark.parametrize("recovers", [True, False])
def test_the_lead_is_asked_again_only_about_a_machine_that_still_fails(recovers: bool) -> None:
    sim, lab = make_lab(web=3, api=2, standby=0)
    wedged, frozen, _ = group(lab, "web")
    sim.exec(wedged, WEDGE)
    sim.exec(frozen, FREEZE)
    fault = Fault("wedged_process", "web", (wedged,), RESTART, (), "one wedged worker pool", "sick")
    oracle = Oracle(Incident(1, "one wedged web machine", (fault,), (), lab))

    def factory(agent: str) -> object:
        if agent == "lead" and recovers:
            sim.restart(frozen)  # somebody else's doing, after the snapshot and before the plan
        return oracle(agent)

    audit = AuditLog()
    report: LiveReport = handle_live_ticket(sim, lab, "web fails", factory, "first", FAST, audit)  # type: ignore[arg-type]

    asked = [e["reason"] for e in audit.events() if e["event"] == "invalid_reply" and e["agent"] == "lead"]
    looked = [e["passing"] for e in audit.events() if e["event"] == "looked_again"]
    assert [("still fails" in reason) for reason in asked][:1] == ([] if recovers else [True])
    assert looked[0] == ([frozen] if recovers else [])
    assert [r.action.machine for r in report.results if r.executed] == [wedged]
    assert (report.status == RESOLVED) == recovers


# -- before every wave ---------------------------------------------------------------------------
def test_a_machine_that_recovered_with_its_dependency_is_not_restarted() -> None:
    sim, lab = make_lab(web=3, api=2, standby=0)
    api, web = group(lab, "api"), group(lab, "web")
    for machine in api:
        sim.exec(machine, WEDGE)
    plan = [*(LiveAction(RESTART, m, "S1") for m in api), LiveAction(RESTART, web[0], "S2")]

    results, stopped, _ = run(sim, lab, plan)

    assert stopped is None and sorted(restarts(sim)) == sorted(api)
    assert not results[web[0]].executed and results[web[0]].verified
    assert "passes every check again" in results[web[0]].reason


def test_the_canary_is_always_a_machine_that_still_fails() -> None:
    sim, lab = make_lab(web=4, api=2, standby=0)
    healthy, *wedged = group(lab, "web")
    for machine in wedged:
        sim.exec(machine, WEDGE)

    results, stopped, audit = run(sim, lab, [LiveAction(RESTART, m, "S1") for m in (healthy, *wedged)])

    waves = [(e["size"], e["canary"]) for e in audit.events() if e["event"] == "wave"]
    assert stopped is None and waves == [(1, True), (2, False)]
    assert restarts(sim)[0] == wedged[0] and sorted(restarts(sim)) == sorted(wedged)
    assert not results[healthy].executed


def test_a_rollback_runs_on_a_machine_that_passes() -> None:
    sim, lab = make_lab(web=2, api=2, standby=0)
    web = group(lab, "web")
    lab = deploy(sim, lab, "web", {"LOG_FORMAT": "logfmt"}, web)

    results, stopped, _ = run(sim, lab, [LiveAction(ROLLBACK, web[0], "S1", "v1")])

    assert stopped is None and results[web[0]].executed and results[web[0]].verified


def test_the_plan_stands_when_the_app_cannot_be_read(monkeypatch: pytest.MonkeyPatch) -> None:
    sim, lab = make_lab(web=2, api=2, standby=0)
    web = group(lab, "web")[0]
    sim.exec(web, WEDGE)
    snapshot, listed, calls = take_snapshot(sim, lab), sim.list_machines, []

    def flaky() -> list[dict]:
        calls.append(1)
        if len(calls) == 1:
            raise FlyError("GET /machines: HTTP 503")
        return listed()

    monkeypatch.setattr(sim, "list_machines", flaky)
    results, stopped = roll_out(sim, snapshot, [LiveAction(RESTART, web, "S1")], "first", FAST,
                                BudgetTracker(FAST.budget), AuditLog())

    assert stopped is None and results[0].executed and results[0].verified


def test_a_restart_left_out_is_not_counted_as_a_fix() -> None:
    left_out = LiveResult(LiveAction(RESTART, "m1", "S1"), "auto", False, True, False, "passes every check again", 0.0)
    last = Round(1, (), (), 0, None, (left_out,), (), ("m1", "m2"), ("m2",), (), (), ())

    assert status_of([left_out], ()) == NO_ACTION
    assert status_of([left_out], ("m2",)) == ESCALATED
    assert another_round(last, 1, FAST, BudgetTracker(FAST.budget))  # what it saw has changed: look again
    assert "restart_machine" not in follow_up("Alert", [last])
