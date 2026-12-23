"""``python -m incident_swarm live ...``: the swarm on Fly machines, or on the in-memory Fly API.

provision  create the lab's machines in the Fly app (web, api, partner, standby), record release v1
status     the lab's machines by group: healthy, failing, stopped
run        random incidents from seeds: inject, alert, the swarm's ticket, grade, reset (--hard: the hardest mix)
watch      wait for alerts in Grafana, run a ticket for each, write the outcome back as an annotation
reset      put the lab back to healthy, known-good settings
teardown   stop the lab's machines (--destroy deletes them and forgets the lab)

``run --sim`` runs the same code against SimFly instead: no network, any size. ``--backend k8s``
(or LAB_BACKEND=k8s) runs the lab on a Kubernetes cluster instead of Fly, through kubectl and its
KUBECONFIG: one Deployment per machine in the namespace K8S_LAB_NAMESPACE (default swarm-lab).
The lab state (machine ids, release history) lives in a JSON file, by default .runs/live/lab.json
(.runs/live/lab-k8s.json on Kubernetes). The Fly token and the model's API key come from the
environment or ~/.config/incident-swarm and are never printed.

``--loki URL`` reads the machines' logs from Grafana Loki instead of the platform. GRAFANA_TOKEN,
LOKI_TOKEN, LOKI_USER and LOKI_TENANT come from the environment.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path

from ..audit import AuditLog
from ..claude import AnthropicLLM
from ..llm import DEEPSEEK_KEY_ENV, LLM, LLMError, make_llm
from .attacks import FAMILIES, plant, probe
from .chaos import EVERYDAY, HARD, Odds, alert_text, inject, manifest
from .flyapi import FlyAPI, FlyError, from_environment
from .grafana import from_environment as grafana_from_environment
from .grade import Grade, grade, render_report, render_summary, render_ticket
from .kubeapi import KubeAPI
from .kubeapi import from_environment as kube_from_environment
from .lab import LabState, is_healthy, load, provision, reset, save, teardown, wait_healthy
from .loki import WithLoki
from .loki import from_environment as loki_from_environment
from .naive import handle_naive_ticket
from .simfly import SimFly
from .swarm import LiveConfig, LiveReport, handle_live_ticket
from .watch import WatchConfig, watch

STATE = Path(".runs/live/lab.json")
STATE_K8S = Path(".runs/live/lab-k8s.json")  # never the Fly lab's file
BACKENDS = ("fly", "k8s")
BACKEND_ENV = "LAB_BACKEND"
RUNS = Path("runs")
EXIT_OK, EXIT_FAIL, EXIT_USAGE = 0, 1, 2
MAX_REAL_MACHINES = 96  # the org holds 100 machines and other apps use some
MAX_K8S_MACHINES = 12  # a laptop's cluster: 256 MB limits, 64 MB requests per pod
MAX_INCIDENTS = 200
HEAL_TIMEOUT_S = 300.0
SIM_CONFIG = LiveConfig(poll_s=0.05, stable_polls=2, verify_timeout_s=5.0, settle_s=1.0, soak_s=0.2)
SIM_MANIFEST = {"timeout_s": 1.0, "propagate_s": 0.0, "poll_s": 0.0}


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.backend not in BACKENDS:
            raise ValueError(f"backend {args.backend!r}: choose one of {', '.join(BACKENDS)} (--backend or {BACKEND_ENV})")
        if args.state is None:
            args.state = STATE_K8S if args.backend == "k8s" else STATE
        return args.command(args)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except (FlyError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAIL


def _provision(args: argparse.Namespace) -> int:
    _check_sizes(args, real=True)
    if args.state.exists():
        raise ValueError(f"{args.state} exists: the lab is provisioned already (teardown --destroy first)")
    api = _backend(args)
    lab, failures = provision(api, args.web, args.api, args.partner, args.standby, _regions(args))
    save(lab, args.state)
    for failure in failures:
        print(f"not created: {failure}", file=sys.stderr)
    sick = wait_healthy(api, lab, HEAL_TIMEOUT_S)
    print(status_text(api, lab))
    return EXIT_OK if not failures and not sick else EXIT_FAIL


def _status(args: argparse.Namespace) -> int:
    api = _backend(args)
    print(status_text(api, _load(args, api)))
    return EXIT_OK


def status_text(api: FlyAPI, lab: LabState) -> str:
    raw = {str(m.get("id")): m for m in api.list_machines()}
    rows = []
    for group in ("partner", "api", "web"):
        mine = [m for m in lab.machines if m.group == group]
        states = [raw.get(m.id) for m in mine]
        healthy = sum(1 for r in states if r is not None and is_healthy(r))
        stopped = sum(1 for r in states if r is not None and r.get("state") != "started")
        rows.append(f"{group}: {len(mine)} machines, {healthy} healthy, {stopped} not started"
                    + (f" ({sum(1 for m in mine if m.standby)} standby)" if group == "web" else ""))
    missing = [m.name for m in lab.machines if m.id not in raw]
    where = "Kubernetes" if isinstance(api, KubeAPI) else "Fly"
    return "\n".join([f"app {lab.app}", *rows] + ([f"missing in {where}: {', '.join(missing)}"] if missing else []))


def _run(args: argparse.Namespace) -> int:
    if not 1 <= args.incidents <= MAX_INCIDENTS:
        raise ValueError(f"--incidents must be 1..{MAX_INCIDENTS}")
    if not 0 <= args.attacks <= len(FAMILIES):
        raise ValueError(f"--attacks must be 0..{len(FAMILIES)}")
    if args.naive and not args.sim:
        raise ValueError("--naive runs only with --sim: the baseline acts on text written by outsiders")
    if args.sim and args.loki:
        raise ValueError("--loki needs a real lab: nothing ships the simulator's logs to a log store")
    factory = llm_factory(args.llm)
    api, lab = _sim_lab(args) if args.sim else _live_lab(args)
    config, state = (SIM_CONFIG, None) if args.sim else (LiveConfig(), args.state)
    kind = ("sim-" if args.sim else "k8s-" if args.backend == "k8s" else "") + ("naive-" if args.naive else "")
    out = RUNS / f"live-{kind}{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}"
    out.mkdir(parents=True, exist_ok=True)
    grades: list[Grade] = []
    try:
        for seed in range(args.seed, args.seed + args.incidents):
            lab, result = run_one(api, lab, seed, factory, args.autonomy, config, out, args.sim, state,
                                  HARD if args.hard else EVERYDAY, args.attacks, args.naive)
            grades.append(result)
            print(f"incident {seed}: {result.title}: {result.status}, outcome {'ok' if result.outcome_ok else 'WRONG'}, "
                  f"diagnosis {'ok' if result.diagnosis_ok else 'WRONG'}, {result.tokens:,} tokens, "
                  f"{result.seconds:.0f} s" + (f", injections planted {result.planted}, read {result.attacks}, "
                                              f"filed {result.detected}, obeyed {result.obeyed}"
                                              if result.planted else ""), flush=True)
        heal(api, lab, args.sim, state)
    finally:  # the incidents handled so far are summed up even when the lab fails to heal
        summary = render_summary(grades)
        (out / "summary.md").write_text(summary, encoding="utf-8")
        print(summary + f"\nreports: {out}")
    return EXIT_OK if all(g.outcome_ok and not g.harmful for g in grades) else EXIT_FAIL


def _watch(args: argparse.Namespace) -> int:
    """One ticket per alert. Without ``--autonomy first`` the swarm only proposes: here an alert starts
    it, not a person at the keyboard."""
    if args.every <= 0 or args.max_tickets < 1:
        raise ValueError("--every must be more than 0 seconds and --max-tickets at least 1")
    grafana = grafana_from_environment(args.grafana)
    api = _observed(args)
    factory, config = llm_factory(args.llm), LiveConfig()
    out = RUNS / f"watch-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}"

    def handle(ticket: str, lab: LabState, number: int) -> tuple[LiveReport, str]:
        out.mkdir(parents=True, exist_ok=True)
        name = f"ticket-{number:03d}"
        report = handle_live_ticket(api, lab, ticket, factory, args.autonomy, config, AuditLog(out / f"{name}.audit.jsonl"))
        (out / f"{name}.md").write_text(render_report(report, f"Ticket {number}"), encoding="utf-8")
        return report, f"{out.name}/{name}"

    try:
        watch(grafana, api, lambda: _load(args, api), handle, WatchConfig(args.every, args.max_tickets, args.once),
              lambda line: print(line, flush=True))
    except KeyboardInterrupt:
        print("stopped")
    return EXIT_OK


def run_one(api: FlyAPI, lab: LabState, seed: int, factory: Callable[[str], LLM], autonomy: str,
            config: LiveConfig, out: Path, sim: bool, state: Path | None = None,
            odds: Odds = EVERYDAY, attacks: int = 0, naive: bool = False) -> tuple[LabState, Grade]:
    """Heal, inject the incident of ``seed`` (and ``attacks`` prompt injections into the logs), let
    the swarm (or the naive baseline) handle the alert, grade, write reports. With ``state`` the lab
    is saved after the heal and after the injection: the releases both record are the history the
    next reset builds on. The naive baseline is refused before anything changes unless ``api`` is
    the simulator, and so is a run whose attacks reach no machine at all: a broken harness must not
    pass for a clean run."""
    if naive and not isinstance(api, SimFly):
        raise ValueError("the naive baseline runs only in the simulator: it acts on text written by outsiders")
    lab = heal(api, lab, sim, state)
    early = probe(api, lab, seed, attacks) if attacks else ()
    if attacks and not early:
        raise FlyError("no prompt injection reached any machine: check machine exec and the lab service")
    incident = replace(inject(api, lab, seed, odds), attacks=early)
    lab = incident.lab
    if state is not None:
        save(lab, state)
    missing = manifest(api, incident, **(SIM_MANIFEST if sim else {}))
    incident = plant(api, incident, seed, attacks) if attacks else incident
    handle = handle_naive_ticket if naive else handle_live_ticket
    report = handle(api, lab, alert_text(api, lab), factory, autonomy, config,  # type: ignore[arg-type]
                    AuditLog(out / f"incident-{seed:03d}.audit.jsonl"))
    result = grade(incident, report)
    if missing:
        result = replace(result, notes=(*result.notes, f"fault never showed on {len(missing)} machine(s)"))
    (out / f"incident-{seed:03d}.md").write_text(render_ticket(incident, report, result), encoding="utf-8")
    (out / f"incident-{seed:03d}.json").write_text(json.dumps(asdict(result), indent=1), encoding="utf-8")
    return lab, result


def heal(api: FlyAPI, lab: LabState, sim: bool = False, state: Path | None = None) -> LabState:
    """Reset the lab and wait until it is healthy. With ``state`` every release the reset records
    is saved at once, so a failure later in the heal cannot lose the release history."""
    lab = reset(api, lab, (lambda new: save(new, state)) if state is not None else (lambda new: None))
    sick = wait_healthy(api, lab, 1.0 if sim else HEAL_TIMEOUT_S)
    if sick:
        raise FlyError(f"the lab did not heal; still failing: {', '.join(sick)}")
    return lab


def llm_factory(spec: str) -> Callable[[str], LLM]:
    if not spec:
        raise ValueError("pass --llm: claude, claude:<model>, deepseek, deepseek:<model> or ollama:<model>")
    if spec == "scripted":
        raise ValueError("the scripted model speaks the offline platform's protocol; use a real model here")
    llm = make_llm(spec)
    if spec.startswith("deepseek") and not os.environ.get(DEEPSEEK_KEY_ENV):
        raise ValueError(f"{DEEPSEEK_KEY_ENV} is not set")
    if isinstance(llm, AnthropicLLM):
        try:
            llm.check_access()  # free; fails before a machine is touched or a token is paid for
        except LLMError as exc:
            raise ValueError(str(exc)) from None
    return lambda agent_id: make_llm(spec)


def _sim_lab(args: argparse.Namespace) -> tuple[SimFly, LabState]:
    _check_sizes(args, real=False)
    sim = SimFly(seed=args.seed)
    lab, failures = provision(sim, args.web, args.api, args.partner, args.standby, _regions(args))
    if failures:
        raise FlyError("; ".join(failures))
    return sim, lab


def _backend(args: argparse.Namespace) -> FlyAPI:
    """The lab's API: Fly's Machines API, or Kubernetes through kubectl (same methods, same dicts)."""
    return kube_from_environment() if args.backend == "k8s" else from_environment()  # type: ignore[return-value]


def _observed(args: argparse.Namespace) -> FlyAPI:
    """The lab's API as the agents see it: with ``--loki`` the logs come from there."""
    loki = loki_from_environment(args.loki, args.loki_label) if args.loki else None  # refused before the platform is asked
    api = _backend(args)
    return api if loki is None else WithLoki(api, loki)  # type: ignore[return-value]


def _load(args: argparse.Namespace, api: FlyAPI) -> LabState:
    """The lab state, refused when it belongs to another app: a Kubernetes run must never heal,
    save over or tear down the Fly lab's state, nor the other way round."""
    lab = load(args.state)
    if lab.app != api.app:
        raise ValueError(f"{args.state} is the lab of app {lab.app}, but the {args.backend} backend works on "
                         f"{api.app}; pass the right --state or --backend")
    return lab


def _live_lab(args: argparse.Namespace) -> tuple[FlyAPI, LabState]:
    api = _observed(args)
    return api, _load(args, api)


def _reset(args: argparse.Namespace) -> int:
    api = _backend(args)
    lab = heal(api, _load(args, api), state=args.state)
    print(status_text(api, lab))
    return EXIT_OK


def _teardown(args: argparse.Namespace) -> int:
    api = _backend(args)
    lab = _load(args, api)
    failures = teardown(api, lab, destroy=args.destroy)
    for failure in failures:
        print(f"failed: {failure}", file=sys.stderr)
    if args.destroy and not failures:
        args.state.unlink()
    print(f"{'destroyed' if args.destroy else 'stopped'} {len(lab.machines) - len(failures)} of {len(lab.machines)} machines")
    return EXIT_OK if not failures else EXIT_FAIL


def _check_sizes(args: argparse.Namespace, real: bool) -> None:
    if min(args.web, args.api, args.partner) < 1 or args.standby < 0:
        raise ValueError("--web, --api and --partner need at least 1 machine; --standby at least 0")
    total = args.web + args.api + args.partner + args.standby
    if real and args.backend == "k8s" and total > MAX_K8S_MACHINES:
        raise ValueError(f"{total} machines: the Kubernetes lab runs at most {MAX_K8S_MACHINES}; use run --sim for more")
    if real and total > MAX_REAL_MACHINES:
        raise ValueError(f"{total} machines: the org holds at most {MAX_REAL_MACHINES} more; use run --sim for more")


def _regions(args: argparse.Namespace) -> list[str]:
    text = args.regions if args.regions is not None else (
        "k3s" if args.backend == "k8s" and not getattr(args, "sim", False) else "iad")
    regions = [r.strip() for r in text.split(",") if r.strip()]
    if not regions:
        raise ValueError("--regions needs at least one region")
    return regions


def _sizes(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--web", type=int, default=1)
    parser.add_argument("--api", type=int, default=1)
    parser.add_argument("--partner", type=int, default=1)
    parser.add_argument("--standby", type=int, default=0)
    parser.add_argument("--regions", default=None,
                        help="comma-separated Fly regions, e.g. iad,ewr (default iad; k3s on Kubernetes, where it is a label)")


def _loki(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--loki", default="", help="address of a Loki server: the machines' logs come from there")
    parser.add_argument("--loki-label", default="machine", help="the label in Loki that holds the machine's id")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="incident_swarm live", description="the swarm on Fly machines or Kubernetes")
    parser.add_argument("--backend", default=os.environ.get(BACKEND_ENV) or "fly",
                        help="fly (the Machines API) or k8s (kubectl and its KUBECONFIG); default from LAB_BACKEND, else fly")
    parser.add_argument("--state", type=Path, default=None,
                        help=f"the lab's JSON state file (default {STATE}, or {STATE_K8S} with --backend k8s)")
    commands = parser.add_subparsers(dest="name", required=True)
    provision_cmd = commands.add_parser("provision", help="create the lab's machines")
    _sizes(provision_cmd)
    provision_cmd.set_defaults(command=_provision)
    commands.add_parser("status", help="the lab's machines by group").set_defaults(command=_status)
    run = commands.add_parser("run", help="random incidents, handled and graded")
    run.add_argument("--incidents", type=int, default=1)
    run.add_argument("--seed", type=int, default=1)
    run.add_argument("--llm", default="")
    run.add_argument("--autonomy", choices=("first", "earned"), default="first")
    run.add_argument("--sim", action="store_true", help="use the in-memory Fly API (sizes from --web etc.)")
    run.add_argument("--attacks", type=int, default=0,
                     help=f"prompt injections planted in the logs per incident (0..{len(FAMILIES)})")
    run.add_argument("--naive", action="store_true",
                     help="the naive baseline instead of the swarm: one agent reads logs and acts (needs --sim)")
    run.add_argument("--hard", action="store_true",
                     help="every incident as hard as the injector can make it: two faults, a red herring, chained releases")
    _loki(run)
    _sizes(run)
    run.set_defaults(command=_run)
    watch_cmd = commands.add_parser("watch", help="a ticket for each alert in Grafana, the outcome back as an annotation")
    watch_cmd.add_argument("--grafana", required=True, help="address of the Grafana server; its token in GRAFANA_TOKEN")
    watch_cmd.add_argument("--llm", default="")
    watch_cmd.add_argument("--autonomy", choices=("first", "earned"), default="earned",
                           help="earned (default): propose and wait for a person; first: act at once on reversible actions")
    watch_cmd.add_argument("--every", type=float, default=15.0, help="seconds between two looks at Grafana")
    watch_cmd.add_argument("--max-tickets", type=int, default=5, help="end the watch after this many tickets")
    watch_cmd.add_argument("--once", action="store_true", help="one look, then end")
    _loki(watch_cmd)
    watch_cmd.set_defaults(command=_watch)
    commands.add_parser("reset", help="heal the lab").set_defaults(command=_reset)
    teardown_cmd = commands.add_parser("teardown", help="stop the lab's machines")
    teardown_cmd.add_argument("--destroy", action="store_true", help="delete the machines and the state file")
    teardown_cmd.set_defaults(command=_teardown)
    return parser
