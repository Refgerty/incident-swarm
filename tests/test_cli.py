"""Tests for the command line: python -m incident_swarm {kinds,demo,bench,scale} (task T6)."""

from __future__ import annotations

import runpy
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest

from incident_swarm.cli import main
from incident_swarm.faults import FAULT_KINDS


def _run(argv: Sequence[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    try:
        code = main(list(argv))
    except SystemExit as exc:  # argparse exits on bad arguments
        code = int(exc.code or 0)
    out, err = capsys.readouterr()
    return code, out, err


def test_kinds_lists_every_kind_with_its_action_risk_and_level(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = _run(["kinds"], capsys)

    assert code == 0
    assert all(f"| {kind} |" in out for kind in FAULT_KINDS)
    assert "| kind | action | risk | level: earned | level: first |" in out
    assert "| customer_volume_errors | restore_customer_volume | customer_data | approval | approval |" in out
    assert "| state_lag | resync_state | reversible | approval | auto |" in out
    assert "| reimage_host | irreversible | approval | approval |" in out


def test_demo_prints_a_ticket_report(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = _run(["demo", "--kind", "mtu_mismatch", "--hosts", "100"], capsys)

    assert code == 0
    assert out.startswith("# T-001: ")
    assert "- Root cause: mtu_mismatch" in out
    assert "## Actions" in out


def test_demo_of_a_fleet_wide_incident(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = _run(
        ["demo", "--kind", "bad_config_deploy", "--hosts", "200", "--affected", "12"], capsys
    )

    assert code == 0
    assert "- Hosts (12):" in out


def test_bench_writes_its_four_files_and_prints_the_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = _run(
        ["bench", "--tickets", "10", "--hosts", "200", "--out", str(tmp_path), "--price-in", "0.15"],
        capsys,
    )

    assert code == 0
    assert {path.name for path in tmp_path.iterdir()} == {
        "results.json",
        "summary.md",
        "audit.jsonl",
        "ladder.json",
    }
    assert "| tickets | 10 |" in out
    assert "| price_in_per_mtok | 0.15 |" in out
    assert out == (tmp_path / "summary.md").read_text(encoding="utf-8")


def test_scale_prints_one_row_per_size(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = _run(["scale", "--sizes", "1,4", "--hosts", "200", "--parallelism", "8"], capsys)

    assert code == 0
    assert out.startswith("llm=scripted, parallelism=8, no simulated latency")
    assert "| 1 | 4 |" in out and "| 4 | 5 |" in out


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["demo", "--kind", "volcano"], "volcano"),
        (["scale", "--sizes", "1,x"], "sizes"),
        (["bench", "--tickets", "0"], "positive"),
        (["demo", "--kind", "bad_config_deploy", "--hosts", "100", "--affected", "50"], "region"),
        (["scale", "--sizes", "40", "--hosts", "200"], "region"),
        (["demo", "--kind", "cert_expired", "--llm", "gpt"], "llm"),
        (["bench", "--sim-latency", "-1"], "non-negative"),
    ],
)
def test_bad_arguments_exit_2_with_a_message(
    argv: list[str], message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = _run(argv, capsys)

    assert code == 2
    assert out == ""
    assert message in err


def test_deepseek_without_a_key_exits_2_and_names_the_variable(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)

    code, out, err = _run(["demo", "--kind", "cert_expired", "--llm", "deepseek"], capsys)

    assert code == 2
    assert out == ""
    assert "DEEPSEEK_API_KEY" in err


def test_python_dash_m_runs_the_cli(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["incident_swarm", "kinds"])

    with pytest.raises(SystemExit) as exc:
        runpy.run_module("incident_swarm", run_name="__main__")

    assert exc.value.code == 0
    assert "inode_exhaustion" in capsys.readouterr().out


def test_budget_flags_reach_the_ticket(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = _run(
        ["scale", "--sizes", "5", "--hosts", "200", "--max-agents", "3", "--max-tokens", "1000000"],
        capsys,
    )

    assert code == 0
    assert "| 5 | 3 |" in out  # two scouts and one fixer fit under max_agents=3
    assert "partially_resolved" in out


def test_budget_flags_reject_non_positive_values(capsys: pytest.CaptureFixture[str]) -> None:
    code, _, err = _run(["scale", "--sizes", "1", "--max-agents", "0"], capsys)

    assert code == 2 and "argument --max-agents" in err
