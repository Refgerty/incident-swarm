"""Tests for incident_swarm.budget (SPEC "budget.py")."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable

import pytest

from incident_swarm.budget import BudgetConfig, BudgetExceeded, BudgetTracker


class FakeClock:
    """Manually advanced, thread-safe clock for budget tests."""

    def __init__(self, now: float = 100.0) -> None:
        self._now = now
        self._lock = threading.Lock()

    def __call__(self) -> float:
        with self._lock:
            return self._now

    def advance(self, seconds: float) -> None:
        with self._lock:
            self._now += seconds


def _run_in_threads(workers: int, target: Callable[[], None]) -> None:
    threads = [threading.Thread(target=target) for _ in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


def _tracker(**overrides: object) -> BudgetTracker:
    config = BudgetConfig(**overrides)  # type: ignore[arg-type]
    return BudgetTracker(config, clock=FakeClock())


def test_config_defaults_fit_incidents_of_thousands_of_hosts() -> None:
    config = BudgetConfig()

    assert config.max_agents == 10_000
    assert config.max_llm_calls == 100_000
    assert config.max_tokens == 100_000_000
    assert config.max_seconds == 1800.0
    assert config.stop_file == "STOP"


def test_spawn_agent_beyond_max_agents_raises() -> None:
    tracker = _tracker(max_agents=2, stop_file=None)

    tracker.spawn_agent()
    tracker.spawn_agent()
    with pytest.raises(BudgetExceeded) as caught:
        tracker.spawn_agent()

    assert "agent" in caught.value.reason.lower()
    assert tracker.snapshot()["agents"] == 2


def test_llm_calls_beyond_limit_raise() -> None:
    tracker = _tracker(max_llm_calls=2, stop_file=None)

    tracker.charge_llm(1, 1)
    tracker.charge_llm(1, 1)
    with pytest.raises(BudgetExceeded) as caught:
        tracker.charge_llm(1, 1)

    assert "call" in caught.value.reason.lower()
    assert tracker.snapshot()["llm_calls"] == 2
    assert tracker.snapshot()["tokens"] == 4


def test_tokens_beyond_limit_raise() -> None:
    tracker = _tracker(max_tokens=100, stop_file=None)

    tracker.charge_llm(60, 39)
    tracker.charge_llm(1, 0)
    with pytest.raises(BudgetExceeded) as caught:
        tracker.charge_llm(0, 1)

    assert "token" in caught.value.reason.lower()
    snapshot = tracker.snapshot()
    assert snapshot["tokens"] == 100
    assert snapshot["llm_calls"] == 2


def test_negative_token_counts_are_rejected() -> None:
    tracker = _tracker(stop_file=None)

    with pytest.raises(ValueError):
        tracker.charge_llm(-1, 0)
    with pytest.raises(ValueError):
        tracker.charge_llm(0, -5)

    assert tracker.snapshot()["llm_calls"] == 0
    assert tracker.snapshot()["tokens"] == 0


def test_time_limit_uses_the_injected_clock() -> None:
    clock = FakeClock(100.0)
    tracker = BudgetTracker(BudgetConfig(max_seconds=10.0, stop_file=None), clock=clock)

    clock.advance(10.0)
    tracker.check()
    clock.advance(0.5)
    with pytest.raises(BudgetExceeded) as caught:
        tracker.check()

    assert "time" in caught.value.reason.lower()


def test_stop_file_is_the_kill_switch(tmp_path: Path) -> None:
    stop_file = tmp_path / "STOP"
    tracker = _tracker(stop_file=str(stop_file))

    tracker.check()
    stop_file.write_text("stop now", encoding="utf-8")
    with pytest.raises(BudgetExceeded) as caught:
        tracker.check()

    assert "stop file" in caught.value.reason.lower()


def test_stop_file_none_disables_the_kill_switch() -> None:
    tracker = _tracker(stop_file=None)

    tracker.check()


def test_snapshot_has_all_counters_and_seconds() -> None:
    clock = FakeClock(100.0)
    tracker = BudgetTracker(BudgetConfig(stop_file=None), clock=clock)
    tracker.spawn_agent()
    tracker.charge_llm(2, 3)
    clock.advance(7.5)

    assert tracker.snapshot() == {"agents": 1, "llm_calls": 1, "tokens": 5, "seconds": 7.5}


def test_snapshot_returns_a_detached_dict() -> None:
    tracker = _tracker(stop_file=None)

    snapshot = tracker.snapshot()
    snapshot["agents"] = 99

    assert tracker.snapshot()["agents"] == 0


def test_budget_exceeded_exposes_reason() -> None:
    error = BudgetExceeded("because")

    assert error.reason == "because"
    assert str(error) == "because"


def test_threaded_charge_llm_totals_are_exact() -> None:
    tracker = _tracker(max_llm_calls=10_000, max_tokens=10**9, stop_file=None)

    def worker() -> None:
        for _ in range(100):
            tracker.charge_llm(3, 2)

    _run_in_threads(50, worker)

    snapshot = tracker.snapshot()
    assert snapshot["llm_calls"] == 50 * 100
    assert snapshot["tokens"] == 50 * 100 * 5


def test_threaded_spawn_agent_totals_are_exact() -> None:
    tracker = _tracker(max_agents=10_000, stop_file=None)

    def worker() -> None:
        for _ in range(10):
            tracker.spawn_agent()

    _run_in_threads(50, worker)

    assert tracker.snapshot()["agents"] == 50 * 10


def test_a_tripped_cap_stops_every_later_check() -> None:
    tracker = BudgetTracker(BudgetConfig(max_tokens=100, stop_file=None))
    with pytest.raises(BudgetExceeded):
        tracker.charge_llm(90, 20)

    with pytest.raises(BudgetExceeded, match="token budget exceeded"):
        tracker.check()  # agents check before each call, so none of them pays for another one


def test_a_kill_switch_stays_on_after_the_stop_file_is_gone(tmp_path: Path) -> None:
    stop = tmp_path / "STOP"
    stop.write_text("stop", encoding="utf-8")
    tracker = BudgetTracker(BudgetConfig(stop_file=str(stop)))
    with pytest.raises(BudgetExceeded):
        tracker.check()
    stop.unlink()

    with pytest.raises(BudgetExceeded, match="kill switch"):
        tracker.check()


def test_no_agent_is_spawned_after_a_stop() -> None:
    tracker = BudgetTracker(BudgetConfig(max_tokens=10, stop_file=None))
    with pytest.raises(BudgetExceeded):
        tracker.charge_llm(20, 0)

    with pytest.raises(BudgetExceeded, match="token budget exceeded"):
        tracker.spawn_agent()
