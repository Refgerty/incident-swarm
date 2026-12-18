"""Cause every fault of the live lab's injector on Kubernetes and record what the swarm would see.

    export KUBECONFIG=...   # the cluster; kubectl on PATH (or KUBECTL=/path/to/kubectl)
    .venv/bin/python scripts/k8s_fault_check.py

It provisions the lab through the CLI (``live --backend k8s provision``: web 2, api 2, partner 1,
standby 1; a lab left from an earlier run is reset instead), then causes each fault with the
injector's own code: a bad release in each of its five flavours on one machine, then the hung and
wedged processes, machines stopped by mistake, and the partner's two faults. For each one
``chaos.manifest`` waits until the machines show it, and the report records what the swarm's first
look would be: the machines' state, health check, last exit and pod, the signatures, the alert and
the last log lines, of the faulty machines and of the others that fail with them. The lab is healed
after each fault and stopped at the end (``teardown``, nothing deleted). No model is called. The
report goes to results/k8s/fault-check-<UTC time>.md, with every record in a .jsonl file beside it.
"""

from __future__ import annotations

import io
import json
import random
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime
from pathlib import Path

from incident_swarm.live import chaos, cli, kubeapi
from incident_swarm.live.chaos import FLAVOURS, GENERATORS, Fault, Incident, alert_text, bad_changes, manifest
from incident_swarm.live.lab import LabState, deploy, load, save
from incident_swarm.live.observe import log_text, signatures, take_snapshot

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / cli.STATE_K8S
RESULTS = ROOT / "results" / "k8s"
SIZE = ["--web", "2", "--api", "2", "--partner", "1", "--standby", "1"]
FLAVOUR_GROUP = {"missing_setting": "api", "oom": "api", "leak": "api", "port": "web", "bad_upstream": "web"}
RUNTIME = (("hung_process", "web"), ("wedged_process", "api"), ("stopped_by_mistake", "web"),
           ("partner_revoked", None), ("partner_down", None))
LOG_LINES = 3
OTHER_LINES = 2  # of each machine that fails with the faulty ones
SEED = 2026


def main() -> int:
    api = kubeapi.from_environment()
    began = stamp()
    steps: list[str] = []
    records: list[dict] = []
    if STATE.exists():
        steps.append(command(["reset"]))
    else:
        steps.append(command(["provision", *SIZE]))
    lab = load(STATE)
    rng = random.Random(SEED)
    for flavour in FLAVOURS:
        lab, record = check(api, lab, lambda lab, f=flavour: bad_release(api, lab, f, rng))
        records.append(record)
    for kind, group in RUNTIME:
        lab, record = check(api, lab, lambda lab, k=kind, g=group: GENERATORS[k](rng, api, lab, g, ()))
        records.append(record)
    steps.append(command(["status"]))
    steps.append(command(["teardown"]))
    write(began, cluster(api), steps, records)
    return 0 if all(not r["pending"] for r in records) else 1


def bad_release(api: kubeapi.KubeAPI, lab: LabState, flavour: str, rng: random.Random) -> tuple[LabState, Fault]:
    """``chaos.bad_release`` with the flavour chosen, on one machine of the group."""
    group = FLAVOUR_GROUP[flavour]
    changes, detail = bad_changes(rng, flavour, dict(lab.latest(group).env), lab.app)
    target = next(m.id for m in lab.machines if m.group == group and not m.standby)
    lab = deploy(api, lab, group, changes, [target])
    settles = "stopped" if flavour in ("missing_setting", "oom", "leak") else "sick"
    return lab, Fault(f"bad_release/{flavour}", group, (target,), chaos.ROLLBACK, (),
                      f"{group} {lab.latest(group).name}: {detail}", settles)


def check(api: kubeapi.KubeAPI, lab: LabState,
          cause: Callable[[LabState], tuple[LabState, Fault]]) -> tuple[LabState, dict]:
    """Cause one fault, wait until it shows, record the swarm's first look, heal the lab."""
    started = time.monotonic()
    lab, fault = cause(lab)
    save(lab, STATE)
    pending = manifest(api, Incident(SEED, fault.kind, (fault,), (), lab))
    shown_after = round(time.monotonic() - started)
    snapshot = take_snapshot(api, lab)
    names = {m.id: m.name for m in lab.machines}
    raw = {str(m["id"]): m for m in api.list_machines()}
    machines = []
    for machine_id in fault.machines:
        view, found = snapshot.view(machine_id), raw.get(machine_id, {})
        machines.append({
            "name": names[machine_id], "state": found.get("state"),
            "checks": [f"{status}: {output}" for _, status, output in (view.checks if view else ())],
            "last_exit": view.last_exit if view else "", "k8s": found.get("k8s"),
            "log": [log_text(e) for e in api.logs(machine_id)[-LOG_LINES:]]})
    others = [{"name": v.name, "log": [log_text(e) for e in api.logs(v.id)[-OTHER_LINES:]]}
              for v in snapshot.machines if not v.healthy and not v.standby and v.id not in fault.machines]
    record = {"fault": fault.kind, "detail": fault.detail, "group": fault.group, "settles": fault.settles,
              "shown_after_s": shown_after, "pending": [names[m] for m in pending], "machines": machines,
              "others": others,
              "signatures": [s.summary for s in signatures(snapshot) if not s.healthy],
              "alert": alert_text(api, lab)}
    print(f"{fault.kind}: shown after {shown_after} s" + (f", never on {record['pending']}" if pending else ""),
          flush=True)
    lab = cli.heal(api, lab, state=STATE)
    return lab, record


def command(args: Sequence[str]) -> str:
    """Run the live CLI on the Kubernetes backend; its exit code and output, for the report."""
    out = io.StringIO()
    with redirect_stdout(out), redirect_stderr(out):
        code = cli.main(["--backend", "k8s", "--state", str(STATE), *args])
    text = f"$ incident_swarm live --backend k8s {' '.join(args)}   (exit {code})\n{out.getvalue().rstrip()}"
    print(text, flush=True)
    if code != 0:
        raise SystemExit(f"stopped: {' '.join(args)} exited {code}")
    return text


def cluster(api: kubeapi.KubeAPI) -> str:
    """The cluster's version and the node's size, for the report."""
    version = json.loads(kubectl(api, ["version", "-o", "json"])).get("serverVersion", {}).get("gitVersion", "?")
    nodes = json.loads(kubectl(api, ["get", "nodes", "-o", "json"])).get("items") or []
    sizes = [f"{n['status']['capacity']['cpu']} CPU, {gib(n['status']['capacity']['memory'])} memory" for n in nodes]
    return f"Kubernetes {version}, {len(nodes)} node ({'; '.join(sizes)})"


def gib(quantity: str) -> str:
    """A node's memory as Kubernetes writes it (``3989288Ki``) in GiB."""
    units = {"Ki": 2**10, "Mi": 2**20, "Gi": 2**30}
    number, unit = quantity[:-2], quantity[-2:]
    if unit not in units or not number.isdigit():
        return quantity
    return f"{int(number) * units[unit] / 2**30:.1f} GiB"


def kubectl(api: kubeapi.KubeAPI, args: Sequence[str]) -> str:
    done = subprocess.run([api.kubectl, *args], capture_output=True, text=True, timeout=30, check=False)
    return done.stdout if done.returncode == 0 else "{}"


def write(began: str, where: str, steps: Sequence[str], records: Sequence[dict]) -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    base = RESULTS / f"fault-check-{began.replace('-', '').replace(':', '')}"
    base.with_suffix(".jsonl").write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    rows = [f"| {r['fault']} | {', '.join(m['name'] for m in r['machines'])} | {r['shown_after_s']} s | "
            f"{'; '.join(cell(m) for m in r['machines'])} |" for r in records]
    lines = ["# Every fault of the injector on Kubernetes", "",
             f"{began} to {stamp()}. {where}. Lab: web 2, api 2, partner 1, standby 1, one Deployment each, "
             f"image {kubeapi.IMAGE}, memory limit from the machine config. No model was called.", "",
             "| fault | machines | shown after | state, health check, last exit, pod |", "| --- | --- | --- | --- |",
             *rows, "", "## What the swarm sees first", ""]
    for r in records:
        lines += [f"### {r['fault']}", "", f"Caused: {r['detail']}.", "", "Signatures (unhealthy):", "",
                  *[f"- {s}" for s in r["signatures"]], "", f"Alert: {r['alert']}", ""]
        for m in r["machines"]:
            lines += [f"Last log lines of {m['name']}:", "", "```", *m["log"], "```", ""]
        for m in r["others"]:
            lines += [f"Last log lines of {m['name']}, failing with it:", "", "```", *m["log"], "```", ""]
        if r["pending"]:
            lines += [f"Never showed the fault: {', '.join(r['pending'])}", ""]
    lines += ["## The CLI around it", "", "```", *[s for step in steps for s in (step, "")], "```", ""]
    base.with_suffix(".md").write_text("\n".join(lines), encoding="utf-8")
    print(f"report: {base.with_suffix('.md').relative_to(ROOT)}", flush=True)


def cell(machine: dict) -> str:
    pod = machine.get("k8s") or {}
    parts = [str(machine["state"]), *machine["checks"], f"last exit {machine['last_exit'] or 'none'}",
             f"pod {pod.get('reason') or pod.get('phase') or 'none'}, {pod.get('restarts', 0)} restarts"]
    return ", ".join(p.replace("|", "/") for p in parts)


def stamp() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


if __name__ == "__main__":
    sys.exit(main())
