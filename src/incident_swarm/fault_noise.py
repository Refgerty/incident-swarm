"""Harmless log noise shared by fault transforms (SPEC_PLATFORM.md section 3)."""

from __future__ import annotations

import random
from typing import Sequence

NOISE_LINES: tuple[tuple[str, str], ...] = (
    ("syslog", "systemd[1]: Started daily apt upgrade."),
    ("app", "GET /health 200 3ms"),
    ("proxy", "GET /static/app.js 200 12ms"),
    ("deploy", "no configuration changes to apply"),
    ("syslog", "cron[2412]: job nightly-backup finished"),
)


def noise_entry(rng: random.Random, now: str) -> tuple[str, str, str]:
    source, text = NOISE_LINES[rng.randrange(len(NOISE_LINES))]
    return source, now, text


def with_noise(
    rng: random.Random, now: str, entries: Sequence[tuple[str, str, str]]
) -> tuple[tuple[str, str, str], ...]:
    """Surround the fault entries with one to three harmless lines, drawing as before."""
    count = rng.randint(1, 3)
    before_count = rng.randint(0, count)
    before = tuple(noise_entry(rng, now) for _ in range(before_count))
    after = tuple(noise_entry(rng, now) for _ in range(count - before_count))
    return before + tuple(entries) + after
