"""Command line: ``python -m incident_swarm {kinds,demo,storm,bench,scale}`` (SPEC "cli.py").

Prints markdown to stdout; exit code 0 on success, 2 on bad arguments. A real model is used only
when ``--llm`` names one; its API key comes from the environment and is never printed.
"""

from __future__ import annotations

import argparse
import os
import random
import sys
from collections.abc import Sequence
from pathlib import Path

from .actions import get_actions
from .audit import AuditLog
from .bench import NOW, bench_run, make_llm_factory, run_scale, write_outputs
from .budget import BudgetConfig
from .faults import FAULT_ACTION, FAULT_KINDS, inject, make_ticket
from .fleet import REGIONS, build_fleet
from .claude import AnthropicLLM
from .llm import DEEPSEEK_KEY_ENV, LLMError, make_llm
from .model import Fleet, GroundTruth, Ticket
from .orchestrator import SwarmConfig, handle_ticket
from .policy import (
    AUTONOMY_EARNED,
    AUTONOMY_PROFILES,
    Ladder,
    SimulatedHuman,
    decide,
    ladder_for,
)
from .postmortem import render_postmortem
from .report import render_bench_report, render_scale_table, render_ticket_report
from .storm import group_lines, handle_storm, render_storm_table, storm_scenario

EXIT_OK = 0
EXIT_USAGE = 2


def main(argv: Sequence[str] | None = None) -> int:
    """Parse ``argv``, run one command and print its markdown; return the exit code."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["live"]:
        from .live.cli import main as live_main

        return live_main(argv[1:])
    args = _parser().parse_args(argv)
    try:
        _check_llm(args.llm)
        text = args.run(args)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    sys.stdout.write(text)
    return EXIT_OK


def _check_llm(spec: str) -> None:
    """Fail once, early and clearly, instead of inside every agent."""
    try:
        llm = make_llm(spec)
    except ValueError as exc:
        raise ValueError(f"--llm {spec!r}: {exc}") from exc
    if spec.startswith("deepseek") and not os.environ.get(DEEPSEEK_KEY_ENV):
        raise ValueError(f"--llm {spec} needs the {DEEPSEEK_KEY_ENV} environment variable")
    if isinstance(llm, AnthropicLLM):
        try:
            llm.check_access()
        except LLMError as exc:
            raise ValueError(f"--llm {spec}: {exc}") from None


# --- commands --------------------------------------------------------------------------------


def _kinds(args: argparse.Namespace) -> str:
    actions = get_actions()
    ladders = tuple(ladder_for(profile) for profile in AUTONOMY_PROFILES)
    mapped = frozenset(FAULT_ACTION.values())
    kind_rows = tuple(
        f"| {kind} | {FAULT_ACTION[kind]} | {actions[FAULT_ACTION[kind]].risk} | "
        f"{_levels(ladders, FAULT_ACTION[kind])} |"
        for kind in FAULT_KINDS
    )
    other_rows = tuple(
        f"| {name} | {spec.risk} | {_levels(ladders, name)} |"
        for name, spec in sorted(actions.items())
        if name not in mapped
    )
    level_columns = " | ".join(f"level: {profile}" for profile in AUTONOMY_PROFILES)
    rule = " | ".join("---" for _ in AUTONOMY_PROFILES)
    lines = (
        f"| kind | action | risk | {level_columns} |",
        f"| --- | --- | --- | {rule} |",
        *kind_rows,
        "",
        "Actions without a fault kind (never chosen unless nothing else fits):",
        "",
        f"| action | risk | {level_columns} |",
        f"| --- | --- | {rule} |",
        *other_rows,
        "",
        "Under both profiles, customer-data and irreversible actions always wait for a person.",
    )
    return "\n".join(lines) + "\n"


def _levels(ladders: Sequence[Ladder], action: str) -> str:
    """The starting level of one action under each autonomy profile, as table cells."""
    return " | ".join(decide(ladder, action) for ladder in ladders)


def _demo(args: argparse.Namespace) -> str:
    base = build_fleet(args.hosts, args.seed)
    rng = random.Random(args.seed)
    fleet, truth = inject(base, args.kind, _demo_hosts(base, args.affected, rng), rng, NOW)
    ticket = make_ticket("T-001", truth, fleet, rng)
    factory = make_llm_factory(args.llm, args.seed, args.error_rate, args.sim_latency)
    audit = AuditLog()
    after, report, _ = handle_ticket(
        ticket, fleet, factory, ladder_for(args.autonomy), SimulatedHuman(truth), _config(args), audit
    )
    text = render_ticket_report(report)
    if args.postmortem:
        text += "\n" + render_postmortem(report, audit.events(), fleet, after, NOW)
    return text


def _demo_hosts(base: Fleet, affected: int, rng: random.Random) -> tuple[str, ...]:
    """One random host, or ``affected`` random hosts of one random region."""
    names = base.names()
    if affected == 1:
        return (rng.choice(names),)
    region = rng.choice(REGIONS)
    pool = [host.name for host in base.hosts if host.region == region]
    if affected > len(pool):
        raise ValueError(
            f"--affected {affected} is larger than one region ({len(pool)} hosts); use more --hosts"
        )
    return tuple(sorted(rng.sample(pool, affected)))


def _storm(args: argparse.Namespace) -> str:
    """Run one alarm storm twice, grouped and one swarm per alert, and compare the two runs."""
    fleet, tickets = storm_scenario(args.hosts, args.kind, args.alerts, args.seed)
    truth = GroundTruth(args.kind, _storm_hosts(tickets), FAULT_ACTION[args.kind])
    factory = make_llm_factory(args.llm, args.seed, args.error_rate, args.sim_latency)
    approver = SimulatedHuman(truth)
    config = _config(args)
    _, grouped_outcomes, grouped, _ = handle_storm(
        tickets, fleet, factory, ladder_for(args.autonomy), approver, config, AuditLog()
    )
    _, _, ungrouped, _ = handle_storm(
        tickets, fleet, factory, ladder_for(args.autonomy), approver, config, AuditLog(),
        group=False,
    )
    lines = (render_storm_table(grouped, ungrouped), *group_lines(grouped_outcomes))
    return "\n".join(line.rstrip("\n") for line in lines) + "\n"


def _storm_hosts(tickets: Sequence[Ticket]) -> tuple[str, ...]:
    """The affected hosts, in alert order, for the simulated human that knows the ground truth."""
    return tuple(dict.fromkeys(host for ticket in tickets for host in ticket.hint_hosts))


def _bench(args: argparse.Namespace) -> str:
    run = bench_run(
        n_tickets=args.tickets,
        hosts=args.hosts,
        seed=args.seed,
        llm=args.llm,
        error_rate=args.error_rate,
        promote_after=args.promote_after,
        config=_config(args),
        price_in_per_mtok=args.price_in,
        price_out_per_mtok=args.price_out,
        sim_latency_s=args.sim_latency,
        autonomy=args.autonomy,
    )
    if args.out is not None:
        write_outputs(Path(args.out), run)
    return render_bench_report(run.summary, run.ladder)


def _scale(args: argparse.Namespace) -> str:
    rows = run_scale(
        sizes=args.sizes,
        hosts=args.hosts,
        seed=args.seed,
        llm=args.llm,
        kind=args.kind,
        parallelism=args.parallelism,
        price_in_per_mtok=args.price_in,
        price_out_per_mtok=args.price_out,
        sim_latency_s=args.sim_latency,
        budget=_budget(args),
        autonomy=args.autonomy,
    )
    return render_scale_table(rows)


def _config(args: argparse.Namespace) -> SwarmConfig:
    return SwarmConfig(parallelism=args.parallelism, budget=_budget(args))


def _budget(args: argparse.Namespace) -> BudgetConfig:
    """Per-ticket hard limits from the command line; the kill switch file stays the default."""
    return BudgetConfig(
        max_agents=args.max_agents,
        max_llm_calls=args.max_llm_calls,
        max_tokens=args.max_tokens,
        max_seconds=args.max_seconds,
    )


# --- argument parsing ------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m incident_swarm",
        description="Agent swarm per incident ticket, on a simulated fleet.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    kinds = commands.add_parser("kinds", help="fault kinds, actions, risk and default level")
    kinds.set_defaults(run=_kinds, llm="scripted")

    demo = commands.add_parser("demo", help="one incident, printed as a ticket report")
    demo.add_argument("--kind", required=True, choices=FAULT_KINDS)
    demo.add_argument("--affected", type=_positive_int, default=1)
    demo.add_argument(
        "--postmortem",
        action="store_true",
        help="append a postmortem draft built from the ticket's audit log",
    )
    _add_run_options(demo, hosts=200, error_rate=0.0)
    demo.set_defaults(run=_demo)

    storm = commands.add_parser(
        "storm", help="one alert storm: one grouped swarm vs one swarm per alert"
    )
    storm.add_argument("--kind", required=True, choices=FAULT_KINDS)
    storm.add_argument("--alerts", type=_positive_int, default=30)
    _add_run_options(storm, hosts=400, error_rate=0.0)
    storm.set_defaults(run=_storm)

    bench = commands.add_parser("bench", help="many tickets, scored against ground truth")
    bench.add_argument("--tickets", type=_positive_int, default=40)
    bench.add_argument("--promote-after", type=_positive_int, default=3)
    bench.add_argument("--out", default=None, help="directory for the four result files")
    _add_run_options(bench, hosts=1000, error_rate=0.1)
    bench.set_defaults(run=_bench)

    scale = commands.add_parser("scale", help="one incident per size: agents, time and cost")
    scale.add_argument("--sizes", type=_sizes, default=(1, 10, 50, 100))
    scale.add_argument("--kind", choices=FAULT_KINDS, default="bad_config_deploy")
    _add_run_options(scale, hosts=1000, error_rate=0.0)
    scale.set_defaults(run=_scale)
    return parser


def _add_run_options(parser: argparse.ArgumentParser, hosts: int, error_rate: float) -> None:
    parser.add_argument("--hosts", type=_positive_int, default=hosts)
    parser.add_argument("--llm", default="scripted", help="scripted | claude[:model] | deepseek[:model] | ollama:<model>")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--error-rate", type=_rate, default=error_rate)
    parser.add_argument("--parallelism", type=_positive_int, default=16)
    parser.add_argument("--price-in", type=_non_negative, default=0.0, help="USD per 1M prompt tokens")
    parser.add_argument("--price-out", type=_non_negative, default=0.0, help="USD per 1M completion tokens")
    parser.add_argument("--sim-latency", type=_non_negative, default=0.0, help="seconds per LLM call (simulated)")
    parser.add_argument(
        "--autonomy",
        choices=AUTONOMY_PROFILES,
        default=AUTONOMY_EARNED,
        help="earned: reversible actions ask a person until they earn trust; first: they run at "
        "once, guarded by canary, verification and rollback (customer data always asks)",
    )
    limits = BudgetConfig()
    parser.add_argument("--max-agents", type=_positive_int, default=limits.max_agents, help="agents per ticket")
    parser.add_argument("--max-llm-calls", type=_positive_int, default=limits.max_llm_calls, help="LLM calls per ticket")
    parser.add_argument("--max-tokens", type=_positive_int, default=limits.max_tokens, help="tokens per ticket")
    parser.add_argument("--max-seconds", type=_positive_float, default=limits.max_seconds, help="time budget per ticket")


def _positive_int(text: str) -> int:
    value = _parse(int, text, "an integer")
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be a positive integer, got {text!r}")
    return value


def _non_negative(text: str) -> float:
    value = _parse(float, text, "a number")
    if value < 0:
        raise argparse.ArgumentTypeError(f"must be a non-negative number, got {text!r}")
    return value


def _positive_float(text: str) -> float:
    value = _parse(float, text, "a number")
    if value <= 0:
        raise argparse.ArgumentTypeError(f"must be a positive number, got {text!r}")
    return value


def _rate(text: str) -> float:
    value = _parse(float, text, "a number")
    if not 0.0 <= value <= 1.0:
        raise argparse.ArgumentTypeError(f"must be between 0 and 1, got {text!r}")
    return value


def _sizes(text: str) -> tuple[int, ...]:
    try:
        sizes = tuple(int(part) for part in text.split(","))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"sizes must be positive integers like 1,10,50, got {text!r}") from exc
    if not sizes or min(sizes) < 1:
        raise argparse.ArgumentTypeError(f"sizes must be positive integers like 1,10,50, got {text!r}")
    return sizes


def _parse(kind: type, text: str, what: str) -> int | float:
    try:
        return kind(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"must be {what}, got {text!r}") from exc
