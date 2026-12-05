"""Benchmark: many tickets on one simulated fleet, scored against ground truth (SPEC "bench.py").

Numbers from the scripted brain measure the guardrails and the orchestration, not model quality,
and its token counts are estimates. ``sim_latency_s`` adds a fixed sleep to every LLM call: a model
of latency, never a measurement.
"""

from __future__ import annotations

import json
import random
import statistics
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .audit import AuditLog
from .budget import BudgetConfig
from .faults import inject, make_ticket
from .fleet import REGIONS, build_fleet, host_health
from .llm import LLM, LLMReply, make_llm
from .model import Fleet, GroundTruth, Ticket
from .orchestrator import (
    ESCALATED,
    RESOLVED_AUTO,
    RESOLVED_WITH_APPROVAL,
    SwarmConfig,
    TicketReport,
    handle_ticket,
)
from .policy import AUTONOMY_EARNED, Ladder, SimulatedHuman, ladder_for
from .report import AUTONOMY_BLOCK, render_bench_report

NOW = "2026-12-02T21:14:05Z"
CUSTOMER_VOLUME_SHARE = 0.1
FLEET_WIDE_SHARE = 0.2
FLEET_WIDE_HOSTS = (20, 120)
HOSTS_PER_SMALL_TICKET = (1, 1, 2)
FLEET_WIDE_KINDS = (
    "bad_config_deploy",
    "mtu_mismatch",
    "cert_expired",
    "crashed_service",
    "state_lag",
    "wireguard_peer_stale",
    "host_agent_wedged",
)
HOST_KINDS = (
    "inode_exhaustion",
    "deleted_open_file",
    "mtu_mismatch",
    "crashed_service",
    "bad_config_deploy",
    "cert_expired",
    "image_cache_full",
    "host_agent_wedged",
    "state_lag",
    "wireguard_peer_stale",
    "host_hardware_fault",
)
CUSTOMER_KIND = "customer_volume_errors"
TOKENS_PER_PRICE_UNIT = 1_000_000
RESOLVED_STATUSES = (RESOLVED_AUTO, RESOLVED_WITH_APPROVAL)
FAILURE_EVENTS = frozenset({"llm_error", "agent_crashed"})

Row = dict[str, Any]  # one JSON-ready result row


@dataclass(frozen=True)
class LatencyLLM:
    """Sleeps ``seconds`` before every call, then delegates: a model of latency, not a measurement."""

    inner: LLM
    seconds: float

    def complete(self, system: str, messages: Sequence[Mapping[str, str]]) -> LLMReply:
        time.sleep(self.seconds)
        return self.inner.complete(system, messages)


@dataclass(frozen=True)
class Prices:
    """USD per million prompt and completion tokens; no vendor prices are built in."""

    in_per_mtok: float = 0.0
    out_per_mtok: float = 0.0

    def cost(self, prompt_tokens: int, completion_tokens: int) -> float:
        spent = prompt_tokens * self.in_per_mtok + completion_tokens * self.out_per_mtok
        return spent / TOKENS_PER_PRICE_UNIT


@dataclass(frozen=True)
class BenchRun:
    """Everything one benchmark produced."""

    summary: dict[str, object]
    rows: tuple[Row, ...]
    events: tuple[dict, ...]
    ladder: Ladder


@dataclass(frozen=True)
class _Incident:
    ticket: Ticket
    truth: GroundTruth
    fleet: Fleet


def make_llm_factory(
    llm: str, seed: int, error_rate: float, sim_latency_s: float = 0.0
) -> Callable[[str], LLM]:
    """One shared backend for every agent, optionally behind a simulated latency."""
    if sim_latency_s < 0:
        raise ValueError("sim_latency_s must not be negative")
    backend: LLM = make_llm(llm, seed=seed, error_rate=error_rate)
    if sim_latency_s > 0:
        backend = LatencyLLM(backend, sim_latency_s)
    return lambda agent_id: backend


def run_bench(
    n_tickets: int = 40,
    hosts: int = 1000,
    seed: int = 7,
    llm: str = "scripted",
    error_rate: float = 0.1,
    promote_after: int = 3,
    out_dir: str | Path | None = None,
    config: SwarmConfig = SwarmConfig(),
    price_in_per_mtok: float = 0.0,
    price_out_per_mtok: float = 0.0,
    sim_latency_s: float = 0.0,
    autonomy: str = AUTONOMY_EARNED,
) -> dict[str, object]:
    """Run the benchmark, write the four output files when ``out_dir`` is set, return the summary."""
    run = bench_run(
        n_tickets, hosts, seed, llm, error_rate, promote_after, config,
        price_in_per_mtok, price_out_per_mtok, sim_latency_s, autonomy,
    )
    if out_dir is not None:
        write_outputs(Path(out_dir), run)
    return run.summary


def bench_run(
    n_tickets: int = 40,
    hosts: int = 1000,
    seed: int = 7,
    llm: str = "scripted",
    error_rate: float = 0.1,
    promote_after: int = 3,
    config: SwarmConfig = SwarmConfig(),
    price_in_per_mtok: float = 0.0,
    price_out_per_mtok: float = 0.0,
    sim_latency_s: float = 0.0,
    autonomy: str = AUTONOMY_EARNED,
) -> BenchRun:
    """Every ticket gets one fault in the clean base fleet; the ladder carries over between tickets."""
    if n_tickets < 1:
        raise ValueError("n_tickets must be at least 1")
    factory = make_llm_factory(llm, seed, error_rate, sim_latency_s)
    prices = Prices(price_in_per_mtok, price_out_per_mtok)
    incidents = _incidents(build_fleet(hosts, seed), n_tickets, random.Random(seed))
    ladder = ladder_for(autonomy, promote_after)
    rows: list[Row] = []
    events: list[dict] = []
    for incident in incidents:
        audit = AuditLog()
        after, report, ladder = handle_ticket(
            incident.ticket, incident.fleet, factory, ladder, SimulatedHuman(incident.truth), config, audit
        )
        rows.append(_score(incident, report, after, audit.events(), prices))
        events.extend(audit.events())
    meta = {
        "llm": llm,
        "seed": seed,
        "hosts": hosts,
        "error_rate": error_rate,
        "parallelism": config.parallelism,
        "sim_latency_s": sim_latency_s,
        "autonomy": autonomy,
        "price_in_per_mtok": price_in_per_mtok,
        "price_out_per_mtok": price_out_per_mtok,
    }
    return BenchRun(_summarize(rows, meta), tuple(rows), tuple(events), ladder)


def write_outputs(out: Path, run: BenchRun) -> None:
    """results.json, summary.md, audit.jsonl and ladder.json inside ``out`` (created if needed)."""
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps(list(run.rows), indent=2) + "\n", encoding="utf-8")
    (out / "summary.md").write_text(render_bench_report(run.summary, run.ladder), encoding="utf-8")
    audit_lines = "".join(json.dumps(event, default=str) + "\n" for event in run.events)
    (out / "audit.jsonl").write_text(audit_lines, encoding="utf-8")
    (out / "ladder.json").write_text(run.ladder.to_json() + "\n", encoding="utf-8")


def run_scale(
    sizes: Sequence[int] = (1, 10, 50, 100),
    hosts: int = 1000,
    seed: int = 7,
    llm: str = "scripted",
    kind: str = "bad_config_deploy",
    parallelism: int = 16,
    price_in_per_mtok: float = 0.0,
    price_out_per_mtok: float = 0.0,
    sim_latency_s: float = 0.0,
    budget: BudgetConfig | None = None,
    autonomy: str = AUTONOMY_EARNED,
) -> list[Row]:
    """One incident per size in one region: how agents, time and cost grow with the incident.

    ``budget`` holds the per-ticket hard limits; ``None`` means the defaults of ``BudgetConfig``.
    Every incident starts from a fresh ladder of the ``autonomy`` profile.
    """
    base = build_fleet(hosts, seed)
    pool = tuple(host.name for host in base.hosts if host.region == REGIONS[0])
    _check_sizes(sizes, len(pool))
    factory = make_llm_factory(llm, seed, 0.0, sim_latency_s)
    config = SwarmConfig(parallelism=parallelism, budget=budget or BudgetConfig())
    prices = Prices(price_in_per_mtok, price_out_per_mtok)
    ladder = ladder_for(autonomy)
    meta = {"llm": llm, "parallelism": parallelism, "sim_latency_s": sim_latency_s, "autonomy": autonomy}
    return [
        _scale_row(base, pool[:size], kind, factory, config, prices, ladder) | meta for size in sizes
    ]


def _check_sizes(sizes: Sequence[int], region_size: int) -> None:
    if not sizes or min(sizes) < 1:
        raise ValueError("sizes must be positive integers")
    if max(sizes) > region_size:
        raise ValueError(
            f"size {max(sizes)} is larger than one region ({region_size} hosts); use more hosts"
        )


def _scale_row(
    base: Fleet,
    hosts: Sequence[str],
    kind: str,
    factory: Callable[[str], LLM],
    config: SwarmConfig,
    prices: Prices,
    ladder: Ladder,
) -> Row:
    rng = random.Random(len(hosts))
    fleet, truth = inject(base, kind, tuple(hosts), rng, NOW)
    ticket = make_ticket(f"S-{len(hosts):03d}", truth, fleet, rng)
    audit = AuditLog()
    after, report, _ = handle_ticket(
        ticket, fleet, factory, ladder, SimulatedHuman(truth), config, audit
    )
    prompt, completion = _tokens(audit.events())
    return {
        "affected": len(hosts),
        "agents": report.agents,
        "llm_calls": report.llm_calls,
        "llm_errors": _llm_errors(audit.events()),
        "tokens": report.tokens,
        "seconds": round(report.seconds, 3),
        "fixed": all(host_health(after, name) == () for name in truth.hosts),
        "status": report.status,
        "cost_usd": prices.cost(prompt, completion),
    }


def _incidents(base: Fleet, n_tickets: int, rng: random.Random) -> tuple[_Incident, ...]:
    return tuple(_incident(base, index, rng) for index in range(1, n_tickets + 1))


def _incident(base: Fleet, index: int, rng: random.Random) -> _Incident:
    kind, hosts = _pick_fault(base, rng)
    fleet, truth = inject(base, kind, hosts, rng, NOW)
    return _Incident(make_ticket(f"T-{index:03d}", truth, fleet, rng), truth, fleet)


def _pick_fault(base: Fleet, rng: random.Random) -> tuple[str, tuple[str, ...]]:
    """~10% customer volumes, ~20% fleet-wide (20-120 hosts of one region), else 1-2 hosts."""
    roll = rng.random()
    if roll < CUSTOMER_VOLUME_SHARE:
        return CUSTOMER_KIND, (rng.choice(base.names()),)
    if roll < CUSTOMER_VOLUME_SHARE + FLEET_WIDE_SHARE:
        return rng.choice(FLEET_WIDE_KINDS), _region_hosts(base, rng)
    count = rng.choice(HOSTS_PER_SMALL_TICKET)
    return rng.choice(HOST_KINDS), tuple(sorted(rng.sample(base.names(), count)))


def _region_hosts(base: Fleet, rng: random.Random) -> tuple[str, ...]:
    region = rng.choice(REGIONS)
    pool = [host.name for host in base.hosts if host.region == region]
    count = min(rng.randint(*FLEET_WIDE_HOSTS), len(pool))
    return tuple(sorted(rng.sample(pool, count)))


def _score(
    incident: _Incident,
    report: TicketReport,
    after: Fleet,
    events: Sequence[Mapping[str, object]],
    prices: Prices,
) -> Row:
    truth = incident.truth
    prompt, completion = _tokens(events)
    return {
        "ticket": report.ticket.id,
        "kind": truth.kind,
        "affected": len(truth.hosts),
        "root_cause": report.root_cause,
        "diagnosis_correct": report.root_cause == truth.kind,
        "status": report.status,
        "fixed": all(host_health(after, name) == () for name in truth.hosts),
        "hosts_fixed": sum(1 for name in truth.hosts if host_health(after, name) == ()),
        "human_needed": any(result.approved is not None for result in report.results),
        "human_decisions": sum(1 for event in events if event["event"] == "approval"),
        "human_decisions_without_ladder": len({r.proposal.action for r in report.results}),
        "wrong_fixes_caught": sum(1 for result in report.results if result.rolled_back),
        "claims_rejected": len(report.rejected),
        "agents": report.agents,
        "llm_calls": report.llm_calls,
        "llm_errors": _llm_errors(events),
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "tokens": report.tokens,
        "cost_usd": prices.cost(prompt, completion),
        "seconds": round(report.seconds, 4),
    }


def _llm_errors(events: Sequence[Mapping[str, object]]) -> int:
    """LLM calls that failed after the client's retries, plus agents that crashed."""
    return sum(1 for event in events if event["event"] in FAILURE_EVENTS)


def _tokens(events: Sequence[Mapping[str, object]]) -> tuple[int, int]:
    calls = [event for event in events if event["event"] == "llm_call"]
    prompt = sum(int(event["prompt_tokens"]) for event in calls)
    completion = sum(int(event["completion_tokens"]) for event in calls)
    return prompt, completion


def _summarize(rows: Sequence[Row], meta: Mapping[str, object]) -> dict[str, object]:
    cost = sum(float(row["cost_usd"]) for row in rows)
    return {
        "tickets": len(rows),
        "diagnosis_correct_pct": _share(rows, lambda row: row["diagnosis_correct"] is True),
        "fixed_pct": _share(rows, lambda row: row["fixed"] is True),
        "hosts_fixed_pct": round(100.0 * _total(rows, "hosts_fixed") / _total(rows, "affected"), 1),
        "resolved_without_human_pct": _share(rows, lambda row: row["status"] == RESOLVED_AUTO),
        "needed_approval_pct": _share(rows, lambda row: row["human_needed"] is True),
        "escalated_pct": _share(rows, lambda row: row["status"] == ESCALATED),
        "wrong_fixes_caught": _total(rows, "wrong_fixes_caught"),
        "claims_rejected": _total(rows, "claims_rejected"),
        "agents_mean": _mean(rows, "agents"),
        "agents_max": max(int(row["agents"]) for row in rows),
        "llm_calls_mean": _mean(rows, "llm_calls"),
        "tokens_mean": _mean(rows, "tokens"),
        "prompt_tokens_mean": _mean(rows, "prompt_tokens"),
        "completion_tokens_mean": _mean(rows, "completion_tokens"),
        "seconds_median": round(statistics.median(float(row["seconds"]) for row in rows), 4),
        "cost_usd_total": cost,
        "cost_usd_per_ticket": cost / len(rows),
        "human_decisions": _total(rows, "human_decisions"),
        "human_decisions_without_ladder": _total(rows, "human_decisions_without_ladder"),
        "tickets_left_for_people": sum(1 for row in rows if row["status"] not in RESOLVED_STATUSES),
        "hosts_left_for_people": _total(rows, "affected") - _total(rows, "hosts_fixed"),
        "resolved_but_not_fixed": sum(1 for row in rows if _resolved_but_broken(row)),
        "llm_errors": _total(rows, "llm_errors"),
        "autonomy_curve": _autonomy_curve(rows),
        **meta,
    }


def _resolved_but_broken(row: Row) -> bool:
    """Reported as resolved while an affected host is still unhealthy; should never happen."""
    return row["status"] in RESOLVED_STATUSES and row["fixed"] is not True


def _share(rows: Sequence[Row], test: Callable[[Row], bool]) -> float:
    return round(100.0 * sum(1 for row in rows if test(row)) / len(rows), 1)


def _total(rows: Sequence[Row], key: str) -> int:
    return sum(int(row[key]) for row in rows)


def _mean(rows: Sequence[Row], key: str) -> float:
    return round(statistics.fmean(float(row[key]) for row in rows), 1)


def _autonomy_curve(rows: Sequence[Row]) -> list[float]:
    """Share of tickets resolved with no human decision, per block of AUTONOMY_BLOCK tickets."""
    size = AUTONOMY_BLOCK
    blocks = (rows[start : start + size] for start in range(0, len(rows), size))
    return [_share(block, lambda row: row["status"] == RESOLVED_AUTO) for block in blocks]
