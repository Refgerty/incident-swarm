"""Tests for incident_swarm.audit (SPEC "audit.py")."""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path

from incident_swarm.audit import AuditLog

TS_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def _file_records(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_record_adds_event_and_ts() -> None:
    log = AuditLog()

    log.record("ticket_start", ticket="T-1", agents=3)

    events = log.events()
    assert isinstance(events, tuple)
    assert len(events) == 1
    entry = events[0]
    assert entry["event"] == "ticket_start"
    assert entry["ticket"] == "T-1"
    assert entry["agents"] == 3
    datetime.strptime(entry["ts"], TS_FORMAT)


def test_record_without_extra_fields() -> None:
    log = AuditLog()

    log.record("started")

    events = log.events()
    assert len(events) == 1
    assert set(events[0]) == {"event", "ts", "t"}
    assert events[0]["event"] == "started"


def test_record_adds_seconds_since_creation() -> None:
    log = AuditLog()

    log.record("first")
    log.record("second")

    first, second = log.events()
    assert isinstance(first["t"], float)
    assert first["t"] >= 0.0
    assert first["t"] == round(first["t"], 3)
    assert second["t"] >= first["t"]


def test_events_are_in_record_order() -> None:
    log = AuditLog()

    for index in range(5):
        log.record("step", index=index)

    assert [entry["index"] for entry in log.events()] == [0, 1, 2, 3, 4]


def test_events_returns_copies() -> None:
    log = AuditLog()
    log.record("event", value=1)

    first = log.events()
    first[0]["value"] = 999
    first[0]["extra"] = "injected"

    second = log.events()
    assert second[0]["value"] == 1
    assert "extra" not in second[0]


def test_empty_log_has_no_events() -> None:
    assert AuditLog().events() == ()


def test_jsonl_file_gets_one_json_line_per_record(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)

    log.record("first", n=1)
    log.record("second", n=2, nested={"a": [1, 2]})

    raw_lines = path.read_text(encoding="utf-8").splitlines()
    assert len(raw_lines) == 2
    first, second = (json.loads(line) for line in raw_lines)
    assert first["event"] == "first"
    assert first["n"] == 1
    assert second["event"] == "second"
    assert second["nested"] == {"a": [1, 2]}
    assert "ts" in first and "ts" in second
    assert [entry["event"] for entry in log.events()] == ["first", "second"]


def test_file_records_match_the_in_memory_events(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)

    log.record("alpha", x=1)
    log.record("beta", x=2)

    assert _file_records(path) == [dict(entry) for entry in log.events()]


def test_a_second_instance_appends_to_the_same_file(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"

    AuditLog(path).record("first")
    second = AuditLog(path)
    second.record("second")

    records = _file_records(path)
    assert [record["event"] for record in records] == ["first", "second"]
    assert [entry["event"] for entry in second.events()] == ["second"]


def test_non_json_values_are_stringified_in_the_file(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    payload = Path("some/where.json")

    log.record("export", path=payload)

    record = _file_records(path)[0]
    assert record["path"] == "some/where.json"
    assert log.events()[0]["path"] == payload


def test_concurrent_writers_produce_one_valid_line_per_record(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    workers = 20
    per_worker = 25
    barrier = threading.Barrier(workers)

    def worker(index: int) -> None:
        barrier.wait()
        for step in range(per_worker):
            log.record("step", worker=index, step=step)

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    records = _file_records(path)
    assert len(records) == workers * per_worker
    assert {(record["worker"], record["step"]) for record in records} == {
        (worker_index, step) for worker_index in range(workers) for step in range(per_worker)
    }
    assert len(log.events()) == workers * per_worker
