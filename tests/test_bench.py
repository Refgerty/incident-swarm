"""Tests for the benchmark: bench.run_bench, bench.run_scale and LatencyLLM (task T6)."""

from __future__ import annotations

import json
import time
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest

from incident_swarm import bench as bench_module
from incident_swarm.bench import LatencyLLM, bench_run, run_bench, run_scale
from incident_swarm.llm import LLMError, LLMReply

RESOLVED = ("resolved_auto", "resolved_with_approval")

TIMING_KEYS = frozenset({"seconds_median"})
SUMMARY_KEYS = frozenset(
    {
        "tickets",
        "diagnosis_correct_pct",
        "fixed_pct",
        "hosts_fixed_pct",
        "resolved_without_human_pct",
        "needed_approval_pct",
        "escalated_pct",
        "wrong_fixes_caught",
        "claims_rejected",
        "agents_mean",
        "agents_max",
        "llm_calls_mean",
        "tokens_mean",
        "prompt_tokens_mean",
        "completion_tokens_mean",
        "seconds_median",
        "cost_usd_total",
        "cost_usd_per_ticket",
        "human_decisions",
        "human_decisions_without_ladder",
        "tickets_left_for_people",
        "hosts_left_for_people",
        "resolved_but_not_fixed",
        "llm_errors",
        "autonomy_curve",
        "llm",
        "seed",
        "hosts",
        "error_rate",
        "parallelism",
        "autonomy",
        "sim_latency_s",
        "price_in_per_mtok",
        "price_out_per_mtok",
    }
)


class EchoLLM:
    def __init__(self) -> None:
        self.calls = 0

    def complete(self, system: str, messages: Sequence[Mapping[str, str]]) -> LLMReply:
        self.calls += 1
        return LLMReply(text="{}", prompt_tokens=1, completion_tokens=1)


class NoBalanceLLM:
    def complete(self, system: str, messages: Sequence[Mapping[str, str]]) -> LLMReply:
        raise LLMError("HTTP 402 from stub")


def _without_timing(summary: Mapping[str, object]) -> dict[str, object]:
    return {key: value for key, value in summary.items() if key not in TIMING_KEYS}


@pytest.fixture(scope="module")
def bench20() -> dict[str, object]:
    return run_bench(n_tickets=20, hosts=300, seed=7)


def test_bench_is_deterministic_fast_and_mostly_right(bench20: dict[str, object]) -> None:
    started = time.monotonic()
    again = run_bench(n_tickets=20, hosts=300, seed=7)

    assert time.monotonic() - started < 30
    assert _without_timing(again) == _without_timing(bench20)
    assert bench20["tickets"] == 20
    assert bench20["diagnosis_correct_pct"] >= 80
    assert bench20["wrong_fixes_caught"] + bench20["claims_rejected"] > 0


def test_bench_summary_has_the_documented_keys(bench20: dict[str, object]) -> None:
    assert set(bench20) == SUMMARY_KEYS
    assert bench20["llm"] == "scripted" and bench20["error_rate"] == 0.1
    assert 0 < bench20["agents_mean"] <= bench20["agents_max"]
    assert bench20["fixed_pct"] <= bench20["hosts_fixed_pct"] <= 100


def test_costs_are_zero_by_default_and_follow_the_prices(
    bench20: dict[str, object], tmp_path: Path
) -> None:
    summary = run_bench(
        n_tickets=5, hosts=100, seed=3, out_dir=tmp_path, price_in_per_mtok=0.15, price_out_per_mtok=0.6
    )

    rows = json.loads((tmp_path / "results.json").read_text(encoding="utf-8"))
    expected = sum(row["prompt_tokens"] * 0.15 + row["completion_tokens"] * 0.6 for row in rows) / 1e6
    assert bench20["cost_usd_total"] == 0
    assert summary["cost_usd_total"] == pytest.approx(expected)
    assert summary["cost_usd_total"] > 0
    assert summary["cost_usd_per_ticket"] == pytest.approx(expected / 5)


def test_the_ladder_saves_human_decisions(bench20: dict[str, object]) -> None:
    assert 0 < bench20["human_decisions"] <= bench20["human_decisions_without_ladder"]


def test_summary_counts_the_work_left_for_people() -> None:
    run = bench_run(n_tickets=20, hosts=300, seed=7)
    rows = run.rows

    assert run.summary["tickets_left_for_people"] == sum(row["status"] not in RESOLVED for row in rows)
    assert run.summary["hosts_left_for_people"] == sum(
        int(row["affected"]) - int(row["hosts_fixed"]) for row in rows
    )
    assert run.summary["resolved_but_not_fixed"] == sum(
        row["status"] in RESOLVED and not row["fixed"] for row in rows
    )
    assert run.summary["resolved_but_not_fixed"] == 0
    assert run.summary["llm_errors"] == 0 and all(row["llm_errors"] == 0 for row in rows)


def test_failed_llm_calls_are_counted_not_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    broken = NoBalanceLLM()
    monkeypatch.setattr(
        bench_module, "make_llm_factory", lambda *args, **kwargs: lambda agent_id: broken
    )

    summary = run_bench(n_tickets=2, hosts=100, seed=7)

    assert summary["llm_errors"] > 0
    assert summary["escalated_pct"] == 100
    assert summary["tickets_left_for_people"] == 2


def test_autonomy_grows_while_the_ladder_learns() -> None:
    curve = run_bench(n_tickets=40, hosts=300, seed=7, promote_after=3)["autonomy_curve"]

    assert len(curve) == 4
    assert curve[-1] >= curve[0]
    assert curve[-1] > 0


def test_bench_writes_results_summary_audit_and_ladder(tmp_path: Path) -> None:
    out = tmp_path / "bench"

    run_bench(n_tickets=4, hosts=100, seed=7, out_dir=out)

    rows = json.loads((out / "results.json").read_text(encoding="utf-8"))
    assert len(rows) == 4
    assert {"ticket", "kind", "status", "fixed", "cost_usd", "human_decisions"} <= set(rows[0])
    summary_md = (out / "summary.md").read_text(encoding="utf-8")
    assert "| tickets | 4 |" in summary_md
    assert "## Autonomy ladder" in summary_md
    events = [json.loads(line) for line in (out / "audit.jsonl").read_text(encoding="utf-8").splitlines()]
    assert sum(event["event"] == "ticket_done" for event in events) == 4
    ladder = json.loads((out / "ladder.json").read_text(encoding="utf-8"))
    assert "grow_volume" in ladder["entries"]


def test_bench_run_exposes_rows_events_and_the_final_ladder() -> None:
    run = bench_run(n_tickets=3, hosts=100, seed=7)

    assert len(run.rows) == 3
    assert run.summary["tickets"] == 3
    assert any(event["event"] == "plan" for event in run.events)
    assert run.ladder.promote_after == 3


def test_bench_rejects_bad_arguments() -> None:
    with pytest.raises(ValueError, match="n_tickets"):
        run_bench(n_tickets=0)
    with pytest.raises(ValueError, match="sim_latency_s"):
        run_bench(n_tickets=1, hosts=100, sim_latency_s=-1.0)


def test_scale_fixes_every_incident_size() -> None:
    rows = run_scale(sizes=(1, 4, 12), hosts=200, seed=7)

    assert [row["affected"] for row in rows] == [1, 4, 12]
    assert all(row["fixed"] for row in rows)
    assert rows[0]["agents"] == 4  # three hypothesis scouts and one fixer
    assert rows[-1]["agents"] == 13  # one scout per host and one fixer
    assert all(row["cost_usd"] == 0 for row in rows)
    assert all(row["llm_errors"] == 0 for row in rows)


def test_parallel_scouts_keep_wall_time_flat_under_simulated_latency() -> None:
    parallel = run_scale(sizes=(1, 8), hosts=200, seed=7, parallelism=16, sim_latency_s=0.02)
    sequential = run_scale(sizes=(8,), hosts=200, seed=7, parallelism=1, sim_latency_s=0.02)

    assert parallel[1]["seconds"] < 3 * parallel[0]["seconds"]
    assert sequential[0]["seconds"] > 2 * parallel[1]["seconds"]
    assert parallel[0]["sim_latency_s"] == 0.02 and sequential[0]["parallelism"] == 1


def test_scale_rejects_sizes_larger_than_a_region() -> None:
    with pytest.raises(ValueError, match="region"):
        run_scale(sizes=(50,), hosts=200)  # 200 hosts -> 25 per region
    with pytest.raises(ValueError, match="sizes"):
        run_scale(sizes=(0,), hosts=200)


def test_latency_llm_sleeps_then_delegates() -> None:
    inner = EchoLLM()
    started = time.monotonic()

    reply = LatencyLLM(inner, 0.01).complete("system", [{"role": "user", "content": "hi"}])

    assert time.monotonic() - started >= 0.01
    assert inner.calls == 1 and reply.text == "{}"


def test_a_thousand_host_incident_fits_the_default_budget() -> None:
    started = time.monotonic()

    rows = run_scale(sizes=(1000,), hosts=8000, seed=7, parallelism=64)

    assert rows[0]["fixed"] is True and rows[0]["status"] == "resolved_with_approval"
    assert rows[0]["agents"] == 1000 + 40  # one scout per host, one fixer per 25 hosts
    assert time.monotonic() - started < 30
