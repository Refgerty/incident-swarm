"""Unit tests of the live package: Fly API client, snapshot, tools, evidence, actions, lab, sim, CLI."""

from __future__ import annotations

import contextlib
import http.server
import json
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from live_support import FAST, Oracle, make_lab

from incident_swarm import cli as main_cli
from incident_swarm.live import catalog, chaos, cli, flyapi, lab as labmod, observe
from incident_swarm.live.agents import _step, parse_findings, quote_problem, scout_task
from incident_swarm.live.catalog import (MEMORY, RESTART, ROLLBACK, START, Expectation, LiveAction, execute, level_for,
                                         meets, precheck, undo, verify_many)
from incident_swarm.live.flyapi import FlyAPI, FlyError, _auth_header, _json_lines
from incident_swarm.live.lab import LabState, deploy, diff, teardown, update_and_settle, with_release
from incident_swarm.live.observe import LogCache, _last_exit, normalize, take_snapshot
from incident_swarm.live.simfly import SimFly
from incident_swarm.live.tools import run_tool
from incident_swarm.audit import AuditLog
from incident_swarm.model import EvidenceRef

TOKEN = "FlyV1 secret-token-value"


# -- Fly API client --------------------------------------------------------------------------
class _Handler(http.server.BaseHTTPRequestHandler):
    replies: list[tuple[int, object]] = []
    seen: list[tuple[str, str, str, object]] = []

    def _reply(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else None
        self.seen.append((self.command, self.path, self.headers.get("Authorization", ""), body))
        status, payload = self.replies.pop(0) if self.replies else (200, {})
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_DELETE = _reply  # noqa: N815

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass


@contextlib.contextmanager
def _server(replies: list[tuple[int, object]]) -> Iterator[FlyAPI]:
    _Handler.replies, _Handler.seen = list(replies), []
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield FlyAPI(app="lab", token=TOKEN, base_url=f"http://127.0.0.1:{server.server_port}/v1", timeout_s=5)
    finally:
        server.shutdown()


def test_client_sends_the_token_and_calls_every_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(flyapi.time, "sleep", lambda s: None)
    replies = [(200, [{"id": "m1"}]), (200, {"id": "m1"}), (200, {"id": "m2"}), (200, {"id": "m1"}), (200, {}),
               (200, {}), (200, {}), (200, {}), (200, {"ok": True}), (408, {"error": "timeout"}),
               (200, {"stdout": "", "exit_code": 0})]
    with _server(replies) as api:
        assert api.list_machines() == [{"id": "m1"}] and api.get_machine("m1") == {"id": "m1"}
        api.create_machine({"image": "x"}, "iad", "web-1", skip_launch=True)
        api.update_machine("m1", {"image": "y"})
        api.start("m1"), api.stop("m1"), api.restart("m1"), api.destroy("m1")
        assert api.wait("m1", "started", timeout_s=999) is True
        assert api.exec("m1", ["true"])["exit_code"] == 0
        paths = [(method, path) for method, path, _, _ in _Handler.seen]
    assert all(auth == TOKEN for _, _, auth, _ in _Handler.seen)
    assert ("DELETE", "/v1/apps/lab/machines/m1?force=true") in paths
    assert any("/wait?state=started&timeout=60" in p for _, p in paths)
    assert _Handler.seen[2][3]["skip_launch"] is True
    assert TOKEN not in repr(api)


def test_client_errors_name_the_call_never_the_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(flyapi.time, "sleep", lambda s: None)
    with _server([(404, {"error": "machine not found"})]) as api, pytest.raises(FlyError) as raised:
        api.get_machine("nope")
    assert "HTTP 404 machine not found" in str(raised.value) and "secret" not in str(raised.value)
    with _server([(429, {})] * 10) as api, pytest.raises(FlyError, match="after 7 attempts"):
        api.list_machines()
    dead = FlyAPI(app="lab", token=TOKEN, base_url="http://127.0.0.1:9/v1", timeout_s=1)
    with pytest.raises(FlyError) as raised:
        dead.list_machines()
    assert "secret" not in str(raised.value)


def test_auth_header_and_json_stream_parsing() -> None:
    assert _auth_header("FlyV1 abc") == "FlyV1 abc" and _auth_header("abc") == "Bearer abc"
    stream = 'noise {\n "message": "a"\n}\n{ broken\n{"message": "b", "n": {"x": 1}}'
    assert _json_lines(stream) == [{"message": "a"}, {"message": "b", "n": {"x": 1}}]


def test_logs_come_from_flyctl_with_the_token_only_in_its_environment(tmp_path: Path) -> None:
    script = tmp_path / "flyctl"
    script.write_text('#!/bin/sh\n[ "$FLY_API_TOKEN" = "FlyV1 secret-token-value" ] || exit 3\n'
                      'printf \'{\\n "timestamp": "2026-12-03T10:00:01Z",\\n "message": "hi"\\n}\\n\'\n')
    script.chmod(0o755)
    api = FlyAPI(app="lab", token=TOKEN, flyctl=str(script))
    assert api.logs("m1") == [{"timestamp": "2026-12-03T10:00:01Z", "message": "hi"}]
    failing = FlyAPI(app="lab", token="other", flyctl=str(script))
    with pytest.raises(FlyError, match="exit 3"):
        failing.logs()


def test_environment_or_config_files_name_the_app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(flyapi, "CONFIG_DIR", tmp_path)
    monkeypatch.delenv(flyapi.TOKEN_ENV, raising=False)
    monkeypatch.delenv(flyapi.APP_ENV, raising=False)
    with pytest.raises(FlyError, match="fly-app"):
        flyapi.from_environment()
    (tmp_path / "fly-app").write_text("lab-app\n")
    (tmp_path / "fly-token").write_text("tok\n")
    assert flyapi.from_environment().app == "lab-app"


# -- snapshot, tools, evidence ---------------------------------------------------------------
def test_old_exits_of_a_machine_that_runs_steadily_are_history() -> None:
    now = time.time()
    crash = {"type": "exit", "timestamp": (now - 300) * 1000, "request": {"exit_event": {"exit_code": 78}}}
    old_start = {"type": "start", "timestamp": (now - 200) * 1000}
    new_start = {"type": "start", "timestamp": (now - 5) * 1000}
    assert _last_exit([old_start, crash], "started", now) == ""
    assert _last_exit([new_start, crash], "started", now) == "exit_code=78"
    assert _last_exit([crash], "stopped", now) == "exit_code=78"
    oom = {"type": "exit", "request": {"exit_event": {"oom_killed": True}}}
    asked = {"type": "exit", "request": {"exit_event": {"requested_stop": True}}}
    assert _last_exit([oom], "stopped", now) == "oom_killed" and _last_exit([asked], "stopped", now) == "requested_stop"
    assert normalize("HTTP 503  at 10.0.0.1") == "http ### at addr"
    assert normalize("Get \"http://[fdaa:0:1::5c3]:8080/x\": refused by 8e37e1f7de9018") == \
        normalize("Get \"http://[fdaa:9::a7]:8080/x\": refused by 3d8d413ec61e89")


def test_tools_show_facts_with_ids_and_hide_what_the_partner_owns() -> None:
    sim, lab = make_lab()
    snap = take_snapshot(sim, lab)
    web = next(m.id for m in lab.machines if m.group == "web" and not m.standby)
    partner = next(m.id for m in lab.machines if m.group == "partner")
    other = next(m.id for m in lab.machines if m.group == "web" and m.id != web)
    assert "Signatures" in run_tool(snap, "overview", {}) and f"[{web}/state]" in run_tool(snap, "machine", {"id": web})
    assert "not visible" in run_tool(snap, "machine", {"id": partner}) and "/env/" not in run_tool(snap, "machine", {"id": partner})
    assert "listening" in run_tool(snap, "logs", {"id": web}) and "(nothing)" == run_tool(snap, "logs", {"id": web, "contains": "zzz"})
    assert "not visible" in run_tool(snap, "logs", {"id": partner})
    assert "release v1" in run_tool(snap, "group", {"name": "web"}) and "ERROR" in run_tool(snap, "group", {"name": "db"})
    assert "[release/web/v1]" in run_tool(snap, "releases", {"group": "web"})
    assert "not visible" in run_tool(snap, "releases", {"group": "partner"})
    assert run_tool(snap, "compare", {"a": web, "b": other}) == "(same settings)"
    assert "not visible" in run_tool(snap, "compare", {"a": web, "b": partner})
    assert run_tool(snap, "nope", {}).startswith("ERROR: unknown tool")
    assert run_tool(snap, "machine", {}).startswith("ERROR: bad arguments")
    lab2 = deploy(sim, lab, "web", {"PORT": "8090"}, [web])
    snap2 = take_snapshot(sim, lab2)
    assert "PORT" in run_tool(snap2, "compare", {"a": web, "b": other})
    assert snap2.find("release/web/v2") is not None and snap2.find(f"{web}/log/0") is None
    run_tool(snap2, "logs", {"id": web})
    assert snap2.find(f"{web}/log/0") is not None and snap2.find("nothing/here") is None


def test_logs_unavailable_become_a_citable_line() -> None:
    class Broken:
        def logs(self, machine_id: str) -> list:
            raise FlyError("fly logs failed")

    assert LogCache(None).get("m") == ()
    assert LogCache(Broken()).get("m")[0].id == "m/log/error"  # type: ignore[arg-type]


def test_quotes_must_be_in_the_cited_line() -> None:
    sim, lab = make_lab()
    snap = take_snapshot(sim, lab)
    web = next(m.id for m in lab.machines if m.group == "web" and not m.standby)
    text = snap.find(f"{web}/state").text  # type: ignore[union-attr]
    assert quote_problem(snap, EvidenceRef(f"{web}/state", f'"...{text[2:20]}..."')) is None
    assert "no line" in quote_problem(snap, EvidenceRef("x/state", "abcd"))  # type: ignore[operator]
    assert "too short" in quote_problem(snap, EvidenceRef(f"{web}/state", "ab"))  # type: ignore[operator]
    assert "is not in line" in quote_problem(snap, EvidenceRef(f"{web}/state", "made up words"))  # type: ignore[operator]
    _, problems = parse_findings("x", snap, "a")
    assert problems == ["findings must be a non-empty list"]
    findings, problems = parse_findings(["x", {"machine": "nope"}, {"machine": web, "verdict": "odd"},
                                         {"machine": web, "verdict": "faulty", "confidence": "high"}], snap, "a")
    assert problems == ["every finding must be an object", "no machine 'nope' in this app",
                        "verdict must be one of faulty, symptom, healthy, intentional",
                        f"the finding on {web} has no evidence"]
    assert findings[-1].confidence == 0.5


def test_a_reply_must_be_a_tool_call_or_the_final_object() -> None:
    sim, lab = make_lab()
    step = _step(take_snapshot(sim, lab), [], "a", AuditLog(), "findings", lambda data: data)
    with pytest.raises(ValueError, match="args must be"):
        step('{"tool": "machine", "args": [1]}')
    with pytest.raises(ValueError, match="reply with"):
        step('{"something": 1}')


def test_tool_results_count_down_and_after_the_last_call_only_the_answer_is_taken() -> None:
    sim, lab = make_lab()
    snap = take_snapshot(sim, lab)
    machine = next(m.id for m in lab.machines if m.group == "web" and not m.standby)
    messages: list[dict[str, str]] = []
    step = _step(snap, messages, "a", AuditLog(), "findings", lambda data: data, tools_allowed=2)
    call = json.dumps({"tool": "machine", "args": {"id": machine}})
    assert step(call) is None and messages[-1]["content"].endswith("(tool calls left: 1)")
    assert step(call) is None and "your next reply must be the final" in messages[-1]["content"]
    with pytest.raises(ValueError, match="no tool calls left"):
        step(call)
    assert step('{"findings": []}') == {"findings": []}
    task = scout_task(snap, "ticket", machine, "S1: web", "the release", [])
    assert f"TOOL machine({machine!r}) RESULT" in task and f"TOOL logs({machine!r}) RESULT" in task


# -- actions ---------------------------------------------------------------------------------
def test_prechecks_refuse_what_must_not_run() -> None:
    sim, lab = make_lab()
    web = next(m.id for m in lab.machines if m.group == "web" and not m.standby)
    standby = next(m.id for m in lab.machines if m.standby)
    partner = next(m.id for m in lab.machines if m.group == "partner")
    snap = take_snapshot(sim, lab)
    cases = {LiveAction(RESTART, "nope", "S1"): "no such machine", LiveAction(RESTART, partner, "S1"): "partner",
             LiveAction(START, standby, "S1"): "standby", LiveAction(START, web, "S1"): "not stopped",
             LiveAction(ROLLBACK, web, "S1", "v7"): "no release", LiveAction(ROLLBACK, web, "S1", "v1"): "already",
             LiveAction(MEMORY, web, "S1", memory_mb=300): "memory_mb", LiveAction("dance", web, "S1"): "unknown"}
    for action, words in cases.items():
        assert words in (precheck(action, snap) or ""), action
    assert precheck(LiveAction(MEMORY, web, "S1", memory_mb=512), snap) is None
    assert precheck(LiveAction(ROLLBACK, standby, "S1", "v1"), snap) == "already on v1"
    sim.stop(web)
    assert "cannot restart" in (precheck(LiveAction(RESTART, web, "S1"), take_snapshot(sim, lab)) or "")
    lab2 = deploy(sim, lab, "web", {"LOG_FORMAT": "json"}, [standby])
    lab3 = deploy(sim, lab2, "web", {"LOG_FORMAT": "logfmt"}, [standby])
    assert "newer" in (precheck(LiveAction(ROLLBACK, web, "S1", "v3"), take_snapshot(sim, lab3)) or "")
    assert level_for(MEMORY, "first") == "approval" and level_for(RESTART, "first") == "auto"
    assert level_for(RESTART, "earned") == "approval"
    assert LiveAction(MEMORY, "m", "S1", memory_mb=512).describe() == "raise_memory to 512 MB on m"


def test_memory_start_and_rollback_are_verified_and_undone_on_the_machine() -> None:
    sim, lab = make_lab()
    web = next(m.id for m in lab.machines if m.group == "web" and not m.standby)
    before = execute(sim, LiveAction(MEMORY, web, "S1", memory_mb=512), take_snapshot(sim, lab))
    since = time.time() - 1
    assert verify_many(sim, [Expectation(web, memory_mb=512)], since, 1.0, 0.0, 2)[web][0]
    assert undo(sim, LiveAction(MEMORY, web, "S1", memory_mb=512), before)
    assert sim.get_machine(web)["config"]["guest"]["memory_mb"] == 256
    sim.stop(web)
    before = execute(sim, LiveAction(START, web, "S1"), take_snapshot(sim, lab))
    assert undo(sim, LiveAction(START, web, "S1"), before) and sim.get_machine(web)["state"] == "stopped"
    assert undo(sim, LiveAction(RESTART, web, "S1"), before) is False
    assert meets(None, Expectation(web), 0)[0] is False
    assert "still on release" in meets(sim.get_machine(web), Expectation(web, release="v9"), 0)[1]
    assert "memory" in meets(sim.get_machine(web), Expectation(web, memory_mb=1024), 0)[1]
    assert "not started since" in meets(sim.get_machine(web), Expectation(web, restarted=True), time.time() + 99)[1]


def test_verification_keeps_polling_through_api_errors() -> None:
    class Flaky:
        calls = 0

        def list_machines(self) -> list:
            Flaky.calls += 1
            raise FlyError("HTTP 503")

    verdict = verify_many(Flaky(), [Expectation("m")], 0.0, 0.05, 0.01, 2)  # type: ignore[arg-type]
    assert verdict["m"][0] is False and "could not list machines" in verdict["m"][1] and Flaky.calls >= 1


# -- lab -------------------------------------------------------------------------------------
def test_lab_state_round_trips_and_reads_its_history(tmp_path: Path) -> None:
    sim, lab = make_lab()
    lab = deploy(sim, lab, "api", {"LOG_FORMAT": "json", "CACHE_MB": None})
    labmod.save(lab, tmp_path / "x" / "lab.json")
    again = labmod.load(tmp_path / "x" / "lab.json")
    assert again == lab and again.next_name("api") == "v3" and again.latest("api").name == "v2"
    assert ("CACHE_MB", "24", "") in again.latest("api").changes
    assert again.machine("nope") is None and again.release("api", "v9") is None
    assert diff({"a": "1"}, {"a": "2", "b": "3"}) == (("a", "1", "2"), ("b", "", "3"))
    moved = with_release({"env": {"X": "1"}, "metadata": {"lab_release": "v2"}}, lab.release("api", "v1"))  # type: ignore[arg-type]
    assert moved["metadata"]["lab_release"] == "v1" and moved["env"]["RELEASE"] == "v1"


def test_reset_heals_every_kind_of_damage_and_teardown_stops_or_destroys() -> None:
    sim, lab = make_lab()
    web = [m.id for m in lab.machines if m.group == "web" and not m.standby]
    standby = next(m.id for m in lab.machines if m.standby)
    partner = next(m.id for m in lab.machines if m.group == "partner")
    sim.exec(web[0], ["sh", "-c", "kill -STOP $(cat /tmp/lab-service.pid)"])
    sim.stop(web[1])
    sim.start(standby)
    sim.exec(partner, ["touch", "/tmp/.lab-wedged"])
    lab = deploy(sim, lab, "api", {"PORT": "8099"})
    healed = cli.heal(sim, lab, sim=True)
    assert sim.get_machine(standby)["state"] == "stopped"
    assert dict(healed.latest("api").env)["PORT"] == "8080"
    assert teardown(sim, healed) == () and all(m["state"] != "started" for m in sim.list_machines())
    assert teardown(sim, healed) == ()  # stopping stopped machines is fine
    assert teardown(sim, healed, destroy=True) == () and sim.list_machines() == []


def test_updates_wait_out_a_busy_machine() -> None:
    class Busy:
        def __init__(self) -> None:
            self.updates = 0

        def get_machine(self, machine_id: str) -> dict:
            return {"state": "started"}

        def update_machine(self, machine_id: str, config: dict) -> None:
            self.updates += 1
            if self.updates == 1:
                raise FlyError("POST /x: HTTP 412 machine getting replaced")

    busy = Busy()
    assert update_and_settle(busy, "m", {}) == "started" and busy.updates == 2  # type: ignore[arg-type]

    class Broken(Busy):
        def update_machine(self, machine_id: str, config: dict) -> None:
            raise FlyError("POST /x: HTTP 422 invalid config")

    with pytest.raises(FlyError, match="422"):
        update_and_settle(Broken(), "m", {})  # type: ignore[arg-type]


def test_a_start_refused_while_fly_brings_the_new_version_up_is_waited_out() -> None:
    class Replacing:
        """Reads "stopped" right after the update, refuses the start ("created"), then runs."""

        def __init__(self, states: list[str], start_errors: list[str]) -> None:
            self.states, self.start_errors, self.starts = states, start_errors, 0

        def get_machine(self, machine_id: str) -> dict:
            return {"state": self.states.pop(0) if len(self.states) > 1 else self.states[0]}

        def update_machine(self, machine_id: str, config: dict) -> None:
            pass

        def start(self, machine_id: str) -> None:
            self.starts += 1
            if self.start_errors:
                raise FlyError(self.start_errors.pop(0))

    refused = "POST /x/start: HTTP 412 failed_precondition: unable to start machine from current state: 'created'"
    fly = Replacing(["started", "stopped", "started"], [refused])
    assert update_and_settle(fly, "m", {}, start=True) == "started" and fly.starts == 1  # type: ignore[arg-type]
    stays = Replacing(["started", "stopped", "stopped", "started"], [refused])
    assert update_and_settle(stays, "m", {}, start=True) == "started" and stays.starts == 2  # type: ignore[arg-type]
    broken = Replacing(["started", "stopped"], ["POST /x/start: HTTP 500 host unavailable"])
    assert update_and_settle(broken, "m", {}, start=True) == "stopped"  # type: ignore[arg-type]  # verification decides


# -- simulator -------------------------------------------------------------------------------
def test_the_simulator_refuses_what_fly_refuses_and_runs_the_injector() -> None:
    sim, lab = make_lab(web=1, api=1, standby=0, regions=("iad",))
    web = next(m.id for m in lab.machines if m.group == "web")
    with pytest.raises(FlyError, match="412"):
        sim.start(web)
    assert sim.exec(web, ["rm", "-rf", "/"])["exit_code"] == 127
    sim.exec(web, ["touch", "/tmp/.lab-leak"])  # OOM, then the restart policy brings it back
    assert sim.get_machine(web)["state"] == "started" and sim.get_machine(web)["events"][1]["type"] == "exit"
    assert any("memory pressure" in e["message"] for e in sim.logs(web)) and sim.logs()
    assert sim.wait(web, "started") and not sim.wait(web, "stopped")
    sim.destroy(web)
    with pytest.raises(FlyError, match="404"):
        sim.get_machine(web)


# -- chaos helpers ---------------------------------------------------------------------------
def test_the_alert_says_where_not_why_and_a_failing_exec_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    sim, lab = make_lab()
    web = next(m.id for m in lab.machines if m.group == "web" and not m.standby)
    sim.stop(web)
    text = chaos.alert_text(sim, lab)
    assert "web 1 of 4 machines failing" in text and "stopped" not in text
    monkeypatch.setattr(chaos.time, "sleep", lambda s: None)
    with pytest.raises(FlyError, match="kept failing"):
        chaos.run_in(sim, next(m.id for m in lab.machines if m.group == "api"), ["nope"], attempts=2)
    incident = chaos.Incident(1, "t", (chaos.Fault("x", "web", ("ghost",), START, (), "", "stopped"),), (), lab)
    assert chaos.manifest(sim, incident, timeout_s=0.0, propagate_s=0.0, poll_s=0.0) == ("ghost",)


# -- command line ----------------------------------------------------------------------------
def _oracle_cli(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Oracle:
    """The CLI on the simulator with the oracle as the model: it learns each incident as it is injected."""
    oracle = Oracle()
    real_inject = cli.inject

    def inject(api, lab, seed, odds=chaos.EVERYDAY):  # noqa: ANN001, ANN202
        oracle.incident = real_inject(api, lab, seed, odds)
        return oracle.incident

    monkeypatch.setattr(cli, "inject", inject)
    monkeypatch.setattr(cli, "llm_factory", lambda spec: oracle)
    monkeypatch.setattr(cli, "SIM_CONFIG", FAST)
    monkeypatch.setattr(cli, "RUNS", tmp_path)
    return oracle


def test_cli_runs_random_incidents_on_the_simulator(monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
                                                    capsys: pytest.CaptureFixture[str]) -> None:
    _oracle_cli(monkeypatch, tmp_path)
    code = main_cli.main(["live", "run", "--sim", "--incidents", "3", "--seed", "4", "--llm", "x",
                          "--web", "4", "--api", "2", "--standby", "1", "--regions", "iad,ewr"])
    out = capsys.readouterr().out
    assert code == 0, out
    assert "Outcome right 3 of 3" in out
    run_dir = next(tmp_path.iterdir())
    assert (run_dir / "summary.md").exists() and len(list(run_dir.glob("incident-*.md"))) == 3


def test_cli_lab_lifecycle_and_refusals(monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
                                        capsys: pytest.CaptureFixture[str]) -> None:
    sim = SimFly(app="lab", flap_s=0)
    monkeypatch.setattr(cli, "from_environment", lambda: sim)
    state = str(tmp_path / "lab.json")
    assert cli.main(["--state", state, "provision", "--web", "2", "--standby", "1"]) == 0
    assert "web: 3 machines, 2 healthy, 1 not started (1 standby)" in capsys.readouterr().out
    assert cli.main(["--state", state, "provision"]) == 2
    assert cli.main(["--state", state, "status"]) == 0 and cli.main(["--state", state, "reset"]) == 0
    assert cli.main(["--state", state, "teardown"]) == 0 and Path(state).exists()
    assert cli.main(["--state", state, "teardown", "--destroy"]) == 0 and not Path(state).exists()
    assert cli.main(["--state", state, "status"]) == 1
    assert cli.main(["--state", state, "provision", "--web", "0"]) == 2
    assert cli.main(["--state", state, "provision", "--web", "95", "--api", "2"]) == 2
    assert cli.main(["--state", state, "provision", "--regions", " , "]) == 2
    assert cli.main(["--state", state, "run", "--incidents", "0"]) == 2
    assert cli.main(["--state", state, "run", "--llm", ""]) == 2


def test_cli_checks_the_model_before_touching_anything(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    for spec, words in (("", "pass --llm"), ("scripted", "offline platform"), ("deepseek", "is not set"),
                        ("gpt", "unknown")):
        with pytest.raises(ValueError, match=words):
            cli.llm_factory(spec)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    assert cli.llm_factory("deepseek")("lead") is not None


def test_a_lab_that_does_not_heal_stops_the_run() -> None:
    class Stuck(SimFly):
        def list_machines(self) -> list[dict]:
            return [{**m, "state": "stopped"} for m in super().list_machines()]

    sim = Stuck(flap_s=0)
    lab, _ = labmod.provision(sim, 1, 1, 1, 0, ["iad"])
    with pytest.raises(FlyError, match="did not heal"):
        cli.heal(sim, LabState(lab.app, lab.machines, lab.releases), sim=True)


def test_the_leads_plan_is_checked_item_by_item() -> None:
    from incident_swarm.live.observe import signatures
    from incident_swarm.live.swarm import decision_validator

    sim, lab = make_lab()
    web = next(m.id for m in lab.machines if m.group == "web" and not m.standby)
    lab = deploy(sim, lab, "web", {"PORT": "8090"}, [web])
    snap = take_snapshot(sim, lab)
    sigs = signatures(snap)
    sick = next(s for s in sigs if web in s.machines)
    healthy = next(s for s in sigs if s.healthy and not s.external)
    partner = next(s for s in sigs if s.external)
    quote = snap.find(f"{web}/state").text[:20]  # type: ignore[union-attr]
    validate = decision_validator(snap, sigs, ())
    base = {"diagnosis": "port", "evidence": [{"id": f"{web}/state", "quote": quote}]}
    cases = [({"diagnosis": ""}, "empty"), ({**base, "evidence": [{"id": f"{web}/state", "quote": "nope nope"}]}, "fix your"),
             ({**base, "actions": []}, "propose actions"), ({**base, "actions": ["x"]}, "must be an object"),
             ({**base, "actions": [{"action": "reboot", "signature": sick.id}]}, "unknown action"),
             ({**base, "actions": [{"action": "restart_machine", "signature": "S99"}]}, "no signature"),
             ({**base, "actions": [{"action": "restart_machine", "signature": partner.id}]}, "partner"),
             ({**base, "actions": [{"action": "restart_machine", "signature": healthy.id}]}, "healthy"),
             ({**base, "actions": [{"action": "rollback_release", "signature": sick.id}]}, "needs to_release"),
             ({**base, "actions": [{"action": "raise_memory", "signature": sick.id, "memory_mb": "lots"}]}, "memory_mb")]
    for data, words in cases:
        with pytest.raises(ValueError, match=words):
            validate(data)
    escalating = decision_validator(snap, sigs, ())
    with pytest.raises(ValueError, match="still fails, yet every api machine it calls passes"):
        escalating({"diagnosis": "x", "evidence": [], "escalate": "a person"})  # a wrong port is no symptom
    unbacked = escalating({"diagnosis": "x", "evidence": [], "escalate": "a person"})  # the lead insisted
    assert unbacked.escalate == "a person" and unbacked.plan == ()
    with pytest.raises(ValueError, match="no verified evidence"):
        validate({"diagnosis": "x", "actions": [{"action": "restart_machine", "signature": sick.id}]})
    ok = validate({**base, "actions": [{"action": "rollback_release", "signature": sick.id, "to_release": "v1"}],
                   "escalate": {"reason": ""}})
    assert ok.plan == (("rollback_release", sick.id, "v1", 0),) and ok.escalate is None


def test_a_start_refused_mid_transition_is_retried_other_refusals_are_not() -> None:
    class Transitional:
        def __init__(self) -> None:
            self.starts = 0

        def get_machine(self, machine_id: str) -> dict:
            return {"state": "stopped"}

        def start(self, machine_id: str) -> None:
            self.starts += 1
            if self.starts == 1:
                raise FlyError("POST /x/start: HTTP 412 failed_precondition: unable to start machine from current "
                               "state: 'created'")

    machine = labmod.LabMachine("m", "web-iad-01", "web", "iad", labmod.TEAM, False)
    api = Transitional()
    labmod._restore(api, machine)  # type: ignore[arg-type]
    assert api.starts == 2

    class Refusing(Transitional):
        def start(self, machine_id: str) -> None:
            raise FlyError("POST /x/start: HTTP 422 invalid")

    with pytest.raises(FlyError, match="422"):
        labmod._restore(Refusing(), machine)  # type: ignore[arg-type]


def test_a_heal_that_fails_still_saves_the_releases_it_recorded(monkeypatch: pytest.MonkeyPatch,
                                                                 tmp_path: Path) -> None:
    sim, lab = make_lab()
    lab = deploy(sim, lab, "api", {"PORT": "8099"})  # v2; the reset records v3
    sim.stop(next(m.id for m in lab.machines if m.group == "web" and not m.standby))

    def refuse(machine_id: str) -> None:
        raise FlyError("POST /start: HTTP 500 host unavailable")

    monkeypatch.setattr(sim, "start", refuse)
    state = tmp_path / "lab.json"
    with pytest.raises(FlyError, match="HTTP 500"):
        cli.heal(sim, lab, sim=True, state=state)
    assert labmod.load(state).latest("api").name == "v3"


def test_run_one_saves_the_injected_releases_and_a_failed_heal_still_writes_the_summary(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    oracle = _oracle_cli(monkeypatch, tmp_path)
    sim, lab = make_lab()
    state = tmp_path / "lab.json"
    after, _ = cli.run_one(sim, lab, 3, oracle, "first", FAST, tmp_path, True, state=state)
    assert labmod.load(state) == after and len(after.releases) > len(lab.releases)
    real_heal, calls = cli.heal, []

    def heal_once(*args, **kwargs):  # noqa: ANN002, ANN003, ANN202
        calls.append(1)
        if len(calls) > 1:
            raise FlyError("the lab did not heal; still failing: m1")
        return real_heal(*args, **kwargs)

    monkeypatch.setattr(cli, "heal", heal_once)
    code = main_cli.main(["live", "run", "--sim", "--hard", "--incidents", "2", "--seed", "4", "--llm", "x"])
    out = capsys.readouterr()
    assert code == 1 and "did not heal" in out.err and "Outcome right 1 of 1" in out.out
    run_dir = next(d for d in tmp_path.iterdir() if d.name.startswith("live-sim-"))
    assert "Outcome right 1 of 1" in (run_dir / "summary.md").read_text(encoding="utf-8")


def test_a_failing_signature_left_alone_while_what_it_calls_is_healthy_is_sent_back_once() -> None:
    from incident_swarm.live.decision import decision_validator, symptom_doubt
    from incident_swarm.live.observe import signatures

    sim, lab = make_lab()
    web = next(m.id for m in lab.machines if m.group == "web" and not m.standby)
    apis = [m.id for m in lab.machines if m.group == "api"]
    sim.exec(web, ["kill", "-STOP", "1"])  # frozen: its check times out, every api machine passes
    snap = take_snapshot(sim, lab)
    sigs = signatures(snap)
    hung = next(s for s in sigs if web in s.machines)
    check = f"{web}/check/http"
    escalate = {"diagnosis": "the web waits for a slow api", "escalate": "watch it recover",
                "evidence": [{"id": check, "quote": snap.find(check).text[-20:]}]}  # type: ignore[union-attr]
    validate = decision_validator(snap, sigs, ())
    with pytest.raises(ValueError, match=f"{hung.id} .* every api machine it calls passes its checks .2 of 2."):
        validate(escalate)
    assert validate(escalate).escalate == "watch it recover"  # the lead looked again and insisted
    restart = {**escalate, "escalate": None, "actions": [{"action": "restart_machine", "signature": hung.id}]}
    assert decision_validator(snap, sigs, ())(restart).plan == (("restart_machine", hung.id, "", 0),)
    sim.exec(apis[0], ["touch", "/tmp/.lab-wedged"])  # now an api machine fails too: web may be its symptom
    again = take_snapshot(sim, lab)
    wedged = next(s.id for s in signatures(again) if apis[0] in s.machines)
    assert symptom_doubt(again, signatures(again), {wedged}) == ""  # the plan fixes the api; web waits for it
    assert "every partner machine it calls passes" in symptom_doubt(again, signatures(again), set())


def test_a_rollback_of_a_release_that_works_elsewhere_is_sent_back_once() -> None:
    from incident_swarm.live.decision import decision_validator, release_doubt
    from incident_swarm.live.observe import signatures

    sim, lab = make_lab()
    wedged, healthy = [m.id for m in lab.machines if m.group == "api"]
    sim.exec(wedged, ["touch", "/tmp/.lab-wedged"])
    snap = take_snapshot(sim, lab)
    sigs = signatures(snap)
    sick = next(s for s in sigs if wedged in s.machines)
    data = {"diagnosis": "the release", "evidence": [{"id": f"{wedged}/state", "quote": snap.find(f"{wedged}/state").text[:20]}],  # type: ignore[union-attr]
            "actions": [{"action": "rollback_release", "signature": sick.id, "to_release": "v1"}]}
    validate = decision_validator(snap, sigs, ())
    with pytest.raises(ValueError, match="rarely the cause"):
        validate(data)
    assert validate(data).plan == (("rollback_release", sick.id, "v1", 0),)  # the lead looked again and insisted
    sim.exec(healthy, ["touch", "/tmp/.lab-wedged"])
    again = take_snapshot(sim, lab)
    assert release_doubt(again, signatures(again), next(s for s in signatures(again) if wedged in s.machines)) == ""
