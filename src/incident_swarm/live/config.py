"""Settings of a live ticket: how many agents, how big the rollout waves, how long to verify."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..budget import BudgetConfig


@dataclass(frozen=True)
class LiveConfig:
    parallelism: int = 16
    action_parallelism: int = 24
    max_scouts: int = 24
    batch_size: int = 10
    batch_growth: int = 10
    settle_s: float = 150.0
    soak_s: float = 60.0
    poll_s: float = 5.0  # verification and settle polls
    stable_polls: int = 4
    verify_timeout_s: float = 120.0
    max_rounds: int = 3  # investigate again what still fails after verified fixes, up to this many rounds
    budget: BudgetConfig = field(default_factory=lambda: BudgetConfig(
        max_agents=64, max_llm_calls=1500, max_tokens=3_000_000, max_seconds=1200.0))
