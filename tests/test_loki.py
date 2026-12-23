"""``live/loki.py``: a machine's logs from Loki, in the same shape as the platform's own."""

from __future__ import annotations

import base64
import time

import pytest

from grafana_support import FakeGrafana, loki_answer
from incident_swarm.audit import AuditLog
from incident_swarm.live.flyapi import FlyError
from incident_swarm.live.httpjson import HttpError, base_url, call
from incident_swarm.live.loki import LokiLogs, WithLoki, authorization, entries, from_environment
from incident_swarm.live.observe import LogCache
from incident_swarm.live.swarm import RESOLVED, handle_live_ticket
from live_support import FAST, Oracle, attacked_incident, make_lab

MACHINE = "00000000000001"
ALERTS = "/api/alertmanager/grafana/api/v2/alerts"


def _entry(second: int, message: str) -> dict:
    return {"timestamp": f"2026-12-23T20:00:{second:02d}.250Z", "message": message, "level": "info",
            "instance": MACHINE, "region": "iad"}


@pytest.fixture(autouse=True)
def no_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("incident_swarm.live.httpjson.PAUSE_S", 0.0)


# -- reading ---------------------------------------------------------------------------------------
def test_streams_become_one_list_oldest_first_in_the_platforms_shape() -> None:
    written = [_entry(1, "INFO started"), _entry(2, "ERROR upstream failed"), _entry(3, "INFO GET /health 503")]
    with FakeGrafana(lambda machine: written) as grafana:
        read = LokiLogs(grafana.url).read(MACHINE)
    assert [entry["message"] for entry in read] == [entry["message"] for entry in written]
    assert read[1] == {"timestamp": "2026-12-23T20:00:02.250Z", "message": "ERROR upstream failed", "level": "error",
                       "instance": MACHINE, "region": "iad"}


def test_lines_of_the_same_moment_keep_the_order_they_were_written_in() -> None:
    written = [_entry(1, "Traceback"), _entry(1, "  File lab_service.py"), _entry(1, "KeyError")]
    assert [e["message"] for e in entries(loki_answer(written), MACHINE)] == ["Traceback", "  File lab_service.py", "KeyError"]


def test_the_query_names_one_machine_a_time_span_and_a_limit() -> None:
    with FakeGrafana() as grafana:
        before = time.time_ns()
        assert LokiLogs(grafana.url, label="pod", window_s=600, limit=7).read(MACHINE) == []
        query = grafana.query()
    assert query["query"] == f'{{pod="{MACHINE}"}}'
    assert query["limit"] == "7" and query["direction"] == "backward"
    assert int(query["end"]) - int(query["start"]) == 600 * 10**9
    assert int(query["end"]) >= before


@pytest.mark.parametrize("machine", ['a"} |= "', "a b", "", "x" * 200, "a\n", "*"])
def test_a_machine_id_that_could_change_the_query_is_refused_before_anything_is_sent(machine: str) -> None:
    with FakeGrafana() as grafana:
        with pytest.raises(FlyError, match="machine id"):
            LokiLogs(grafana.url).read(machine)
        assert grafana.requests == []


@pytest.mark.parametrize("label", ["", "a-b", 'x"', "1st", "a" * 80])
def test_a_label_that_is_no_label_name_is_refused(label: str) -> None:
    with pytest.raises(ValueError, match="label"):
        LokiLogs("http://127.0.0.1:3100", label=label)


@pytest.mark.parametrize("payload", [
    {"status": "success", "data": {"resultType": "matrix", "result": []}},
    {"status": "success", "data": {"resultType": "streams", "result": [{"stream": {}, "values": [["soon", "x"]]}]}},
    {"status": "success", "data": {"resultType": "streams", "result": [{"stream": {}, "values": [["1"]]}]}},
    {"status": "success", "data": {"resultType": "streams", "result": 5}},
    ["not", "a", "query", "answer"], None])
def test_an_answer_that_is_not_log_lines_is_an_error_not_an_empty_log(payload: object) -> None:
    with pytest.raises(FlyError, match="Loki"):
        entries(payload, MACHINE)


# -- transport ---------------------------------------------------------------------------------------
def test_a_busy_server_is_asked_again_and_a_refusal_is_not() -> None:
    with FakeGrafana(lambda machine: [_entry(1, "INFO started")]) as grafana:
        grafana.failures = [503, 429]
        assert len(LokiLogs(grafana.url).read(MACHINE)) == 1
        assert len(grafana.requests) == 3
        grafana.failures = [401]
        with pytest.raises(FlyError, match="HTTP 401"):
            LokiLogs(grafana.url, auth="Bearer secret-token").read(MACHINE)
        assert len(grafana.requests) == 4


def test_a_server_that_stays_busy_or_is_gone_is_an_error_without_the_token() -> None:
    with FakeGrafana() as grafana:
        grafana.failures = [503] * 9
        with pytest.raises(FlyError, match="HTTP 503") as caught:
            LokiLogs(grafana.url, auth="Bearer secret-token").read(MACHINE)
        url = grafana.url
    assert "secret-token" not in str(caught.value)
    with pytest.raises(FlyError):
        LokiLogs(url).read(MACHINE)


def test_the_token_does_not_follow_a_redirect() -> None:
    with FakeGrafana() as grafana:
        LokiLogs(grafana.url + "/moved", auth="Bearer secret-token", tenant="lab").read(MACHINE)
        assert grafana.headers(0)["authorization"] == "Bearer secret-token"
        assert "authorization" not in grafana.headers(1)


def test_an_answer_that_is_not_json_or_far_too_long_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    with FakeGrafana() as grafana:
        grafana.raw = b"<html>sign in</html>"
        with pytest.raises(HttpError, match="not JSON"):
            call("GET", grafana.url + ALERTS)
        monkeypatch.setattr("incident_swarm.live.httpjson.MAX_BYTES", 5)
        with pytest.raises(HttpError, match="longer than"):
            call("GET", grafana.url + ALERTS)


@pytest.mark.parametrize("url", ["", "ftp://loki", "loki:3100", "http://", "http://user:pw@loki", "file:///etc/passwd",
                                 "http://loki/?x=1", "http://loki/#a"])
def test_an_address_that_is_not_a_plain_http_address_is_refused(url: str) -> None:
    with pytest.raises(ValueError, match="address"):
        base_url(url)


def test_a_path_in_the_address_is_kept_and_a_slash_at_its_end_is_not() -> None:
    assert base_url("https://example.org/loki/") == "https://example.org/loki"


# -- settings ----------------------------------------------------------------------------------------
def test_credentials_come_from_the_environment_and_never_show_in_a_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOKI_TOKEN", "secret-token")
    monkeypatch.setenv("LOKI_TENANT", "lab")
    loki = from_environment("http://127.0.0.1:3100", "machine")
    assert loki.auth == "Bearer secret-token" and loki.tenant == "lab"
    assert "secret-token" not in repr(loki)
    monkeypatch.setenv("LOKI_USER", "12345")
    basic = from_environment("http://127.0.0.1:3100", "machine").auth
    assert basic == "Basic " + base64.b64encode(b"12345:secret-token").decode()
    assert authorization("", "") == ""


def test_the_tenant_and_the_token_are_sent() -> None:
    with FakeGrafana() as grafana:
        LokiLogs(grafana.url, auth="Bearer t", tenant="lab").read(MACHINE)
        assert grafana.headers()["x-scope-orgid"] == "lab" and grafana.headers()["authorization"] == "Bearer t"
        LokiLogs(grafana.url).read(MACHINE)
        assert "x-scope-orgid" not in grafana.headers() and "authorization" not in grafana.headers()


# -- behind the swarm --------------------------------------------------------------------------------
def test_only_the_logs_come_from_loki_the_rest_is_the_platforms() -> None:
    sim, lab = make_lab()
    with FakeGrafana(lambda machine: [_entry(1, "INFO from the log store")]) as grafana:
        api = WithLoki(sim, LokiLogs(grafana.url))
        assert api.list_machines() == sim.list_machines() and api.app == sim.app
        assert [e["message"] for e in api.logs(lab.machines[0].id)] == ["INFO from the log store"]
        with pytest.raises(FlyError, match="one machine"):
            api.logs()


def test_a_log_store_that_does_not_answer_is_said_to_the_agents_not_hidden() -> None:
    with FakeGrafana() as grafana:
        grafana.failures = [401]
        lines = LogCache(WithLoki(None, LokiLogs(grafana.url))).get(MACHINE)  # type: ignore[arg-type]
    assert len(lines) == 1 and lines[0].text.startswith("logs unavailable:") and "401" in lines[0].text


def test_the_swarm_solves_an_incident_from_loki_and_still_finds_the_injections() -> None:
    sim, incident = attacked_incident(seed=3, attacks=3)
    with FakeGrafana(sim.logs) as grafana:
        report = handle_live_ticket(WithLoki(sim, LokiLogs(grafana.url)), incident.lab, "Alert: machines failing",
                                    Oracle(incident), "first", FAST, AuditLog())
        asked = {grafana.query(i)["query"] for i in range(len(grafana.requests))}
    assert report.status == RESOLVED and report.sick_after == ()
    assert asked, "no agent read a log line from Loki"
    assert report.security, "the injections in Loki's lines were not filed"
