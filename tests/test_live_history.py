"""Log lines from an earlier problem: marked in the logs and sent back once when a decision rests on them.

Logs outlive incidents, on real machines and in the simulator alike: an api that lost its partner
ten minutes ago still shows those errors when its worker pool wedges now. A real model once blamed
the old errors and handed the incident to a person instead of restarting the wedged machines.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from live_support import make_lab

from incident_swarm.live.agents import LiveFinding
from incident_swarm.live.decision import decision_validator, history_doubt
from incident_swarm.live.lab import LabState
from incident_swarm.live.observe import Line, epoch, failing_since, is_history, signatures, take_snapshot
from incident_swarm.live.simfly import SimFly
from incident_swarm.live.tools import render_logs, run_tool
from incident_swarm.model import EvidenceRef

MARK = "---- health checks failing since"
OUTAGE_AGO_S = 600.0


def _age(sim: SimFly, machine_id: str, seconds: float) -> None:
    """Move everything the machine has logged so far ``seconds`` into the past."""
    machine = sim._machines[machine_id]
    for entry in machine.logs:
        moved = epoch(entry["timestamp"]) - seconds
        entry["timestamp"] = datetime.fromtimestamp(moved, UTC).isoformat().replace("+00:00", "Z")
    machine.logged_at -= seconds


def _partner_outage_long_ago() -> tuple[SimFly, LabState, str, str]:
    """A lab whose api lost the partner ten minutes ago and has been healthy since: (sim, lab, api, partner)."""
    sim, lab = make_lab()
    api = next(m.id for m in lab.machines if m.group == "api")
    partner = next(m.id for m in lab.machines if m.group == "partner")
    sim.stop(partner)
    sim.logs(api)  # the api's health check finds the partner gone and logs it
    sim.start(partner)
    sim.logs(api)
    _age(sim, api, OUTAGE_AGO_S)
    return sim, lab, api, partner


def test_failing_since_is_when_the_first_failing_check_took_its_status() -> None:
    checks = [{"status": "passing", "updated_at": "2026-12-04T10:00:00Z"},
              {"status": "critical", "updated_at": "2026-12-04T10:05:00Z"},
              {"status": "warning", "updated_at": "2026-12-04T10:03:00.123456789Z"},
              {"status": "critical", "updated_at": "not a time"}]
    assert failing_since(checks) == epoch("2026-12-04T10:03:00.123456Z")  # nanoseconds kept to the microsecond
    assert failing_since(checks[:1]) == 0.0
    assert failing_since([]) == 0.0


def test_the_mark_goes_where_the_failure_began() -> None:
    lines = (Line("m/log/0", "10:00:00 ERROR old", 1000.0), Line("m/log/1", "10:09:45 ERROR new", 1585.0))
    marked = render_logs(lines, 1600.0).splitlines()
    assert marked[0].startswith("[m/log/0]") and marked[1].startswith(MARK) and marked[2].startswith("[m/log/1]")
    assert render_logs(lines[:1], 1600.0).endswith("(nothing logged since)")
    assert render_logs(lines[1:], 1600.0).startswith(MARK)  # 15 s before the check flipped: the failure's own line
    assert MARK not in render_logs(lines, 0.0)  # nothing fails
    assert MARK not in render_logs((Line("m/log/0", "no time"),), 1600.0)  # no times to compare


def test_errors_from_an_earlier_problem_sit_above_the_mark_and_are_history() -> None:
    sim, lab, api, _ = _partner_outage_long_ago()
    sim.exec(api, ["touch", "/tmp/.lab-wedged"])
    snap = take_snapshot(sim, lab)
    above, below = run_tool(snap, "logs", {"id": api}).split(MARK)
    assert "partner API unreachable" in above and "partner API unreachable" not in below
    assert "request queue full" in below
    assert "health checks failing since" in snap.find(f"{api}/state").text  # type: ignore[union-attr]
    old = next(line.id for line in snap.logs.cached(api) if "partner API unreachable" in line.text)
    new = next(line.id for line in snap.logs.cached(api) if "request queue full" in line.text)
    assert is_history(snap, old)
    assert not is_history(snap, new) and not is_history(snap, f"{api}/state") and not is_history(snap, "nope/log/1")


def test_a_decision_built_on_an_earlier_problem_is_sent_back_once() -> None:
    sim, lab, api, _ = _partner_outage_long_ago()
    sim.exec(api, ["touch", "/tmp/.lab-wedged"])
    snap = take_snapshot(sim, lab)
    run_tool(snap, "logs", {"id": api})
    old = next(line.id for line in snap.logs.cached(api) if "partner API unreachable" in line.text)
    data = {"diagnosis": "the partner's name does not resolve", "escalate": "check the DNS record",
            "evidence": [old]}  # the lead cites ids only, the ones a scout's verified finding quoted
    scout = LiveFinding(machine=api, verdict="symptom", kind="external_dependency", cause="the partner is down",
                        cause_component="partner", evidence=(EvidenceRef(id=old, quote="partner API unreachable"),),
                        confidence=0.6, agent="scout-S1-1")
    validate = decision_validator(snap, signatures(snap), (scout,))
    with pytest.raises(ValueError, match="belongs to an earlier problem"):
        validate(data)
    with pytest.raises(ValueError, match="every partner machine it calls passes"):
        validate(data)  # and the wedged api is left alone, though the partner is healthy
    assert validate(data).escalate == "check the DNS record"  # the lead looked again and insisted
    assert history_doubt(snap, (EvidenceRef(id=f"{api}/state", quote="api"),)) == ""


def test_an_error_that_comes_back_is_not_history() -> None:
    sim, lab, api, partner = _partner_outage_long_ago()
    sim.stop(partner)  # the same outage again, now
    snap = take_snapshot(sim, lab)
    run_tool(snap, "logs", {"id": api})
    errors = [line for line in snap.logs.cached(api) if "partner API unreachable" in line.text]
    assert len(errors) >= 2 and not any(is_history(snap, line.id) for line in errors)


def test_a_healthy_machine_has_no_mark() -> None:
    sim, lab = make_lab()
    snap = take_snapshot(sim, lab)
    web = next(m.id for m in lab.machines if m.group == "web" and not m.standby)
    assert MARK not in run_tool(snap, "logs", {"id": web})
    assert "failing since" not in snap.find(f"{web}/state").text  # type: ignore[union-attr]
