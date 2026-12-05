"""Per-ticket hard limits, budget accounting and the kill switch (SPEC "budget.py")."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


@dataclass(frozen=True)
class BudgetConfig:
    """Hard limits for one ticket; ``stop_file`` is the kill switch.

    The defaults fit an incident of several thousand hosts (about 6,000 tokens and 5 calls per
    host with the scripted brain). They are a cost ceiling, not a target: 100M tokens is about
    15 USD at 0.15 USD per 1M prompt tokens. Lower them for pricier models.
    """

    max_agents: int = 10_000
    max_llm_calls: int = 100_000
    max_tokens: int = 100_000_000
    max_seconds: float = 1800.0
    stop_file: str | None = "STOP"


class BudgetExceeded(Exception):
    """Raised when a hard budget limit or the kill switch fires."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class BudgetTracker:
    """Thread-safe per-ticket budget accounting.

    Once any limit or the kill switch fires, the tracker stays stopped: every later ``check``
    raises the first reason again. Agents call ``check`` before each model call, so after the
    first stop no agent pays for another call (the calls already in flight still finish).
    """

    def __init__(self, config: BudgetConfig, clock: Callable[[], float] = time.monotonic) -> None:
        self._config = config
        self._clock = clock
        self._start = clock()
        self._lock = threading.Lock()
        self._agents = 0
        self._llm_calls = 0
        self._tokens = 0
        self._stopped: str | None = None  # the first reason a limit fired

    def spawn_agent(self) -> None:
        """Account for one spawned agent; raise when the agent cap is exceeded."""
        with self._lock:
            if self._stopped is not None:
                raise BudgetExceeded(self._stopped)
            if self._agents + 1 > self._config.max_agents:
                raise self._stop(
                    f"agent budget exceeded: {self._agents + 1} > {self._config.max_agents} agents"
                )
            self._agents += 1

    def charge_llm(self, prompt_tokens: int, completion_tokens: int) -> None:
        """Account for one LLM call; raise when the call or token cap is exceeded."""
        if prompt_tokens < 0 or completion_tokens < 0:
            raise ValueError("token counts must not be negative")
        tokens = prompt_tokens + completion_tokens
        with self._lock:
            if self._llm_calls + 1 > self._config.max_llm_calls:
                raise self._stop(
                    f"LLM call budget exceeded: "
                    f"{self._llm_calls + 1} > {self._config.max_llm_calls} calls"
                )
            if self._tokens + tokens > self._config.max_tokens:
                raise self._stop(
                    f"token budget exceeded: "
                    f"{self._tokens + tokens} > {self._config.max_tokens} tokens"
                )
            self._llm_calls += 1
            self._tokens += tokens

    def check(self) -> None:
        """Raise when a limit already fired, the time limit is past or the stop file exists."""
        with self._lock:
            stopped = self._stopped
        if stopped is not None:
            raise BudgetExceeded(stopped)
        elapsed = self._clock() - self._start
        if elapsed > self._config.max_seconds:
            raise self._stop_now(
                f"time budget exceeded: {elapsed:.1f}s > {self._config.max_seconds:.1f}s"
            )
        stop_file = self._config.stop_file
        if stop_file is not None and Path(stop_file).exists():
            raise self._stop_now(f"kill switch: stop file {stop_file!r} exists")

    def _stop(self, reason: str) -> BudgetExceeded:
        """Remember the first reason (the caller holds the lock) and return the exception."""
        if self._stopped is None:
            self._stopped = reason
        return BudgetExceeded(reason)

    def _stop_now(self, reason: str) -> BudgetExceeded:
        with self._lock:
            return self._stop(reason)

    def snapshot(self) -> dict:
        """Return current counters; ``seconds`` is wall time since construction."""
        with self._lock:
            return {
                "agents": self._agents,
                "llm_calls": self._llm_calls,
                "tokens": self._tokens,
                "seconds": self._clock() - self._start,
            }
