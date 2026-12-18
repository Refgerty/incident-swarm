"""The live lab on Kubernetes: the ``FlyAPI`` methods over ``kubectl`` (stdlib only).

One lab machine is one Deployment with a single pod in the lab's namespace, which plays the Fly
app. The lab keeps speaking Fly: it creates machines from Fly machine configs and reads back the
dicts the Machines API returns, so the injector, the swarm and the grader run unchanged. What Fly
does for a machine, Kubernetes does here itself:

- every apply translates the config: image, command, env, files (a ConfigMap mounted file by
  file), the guest's memory (the container's memory limit, so the kernel's OOM killer ends a cache
  that is too big), the health check (a readiness probe, and no liveness probe: a frozen process
  stays frozen until the swarm restarts it, as on Fly);
- Fly's private DNS name of a process group (``<group>.process.<app>.internal``) becomes the
  group's Service, which reaches every pod of the group, passing its health check or not, as
  Fly's private DNS does (a partner that answers 401 is still reached, and says so);
- start and stop scale between one and zero replicas, restart deletes the pod (a fresh /tmp, like
  a reboot), an update rolls the Deployment (Recreate: the old pod goes before the new one starts);
- states, check results and exit events are read from the pod: CrashLoopBackOff, OOMKilled and
  failed readiness probes are the kubelet's own verdicts, not simulated.

The Fly config is kept in an annotation, so ``get_machine`` returns what was applied, and so are
the events of the API's own actions (start, stop, restart, update), which outlive the pods.
Errors are ``FlyError`` with Fly's status codes (404 unknown machine, 412 wrong state): the lab's
retry logic reads them. ``runner`` runs kubectl; the tests pass a fake one.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import subprocess
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from .flyapi import FlyError

Runner = Callable[[Sequence[str], str | None, float], tuple[int, str, str]]

LAB = "incident-swarm/lab"
MACHINE = "incident-swarm/machine"
GROUP = "incident-swarm/group"
CONFIG = "incident-swarm/config"
NAME = "incident-swarm/name"
REGION = "incident-swarm/region"
EVENTS = "incident-swarm/events"
ROLLOUT = "incident-swarm/rollout"
CONTAINER = "service"
FILES_VOLUME = "files"
IMAGE = "python:3.12-slim"  # the lab service needs Python 3.12 and nothing else
NAMESPACE_ENV = "K8S_LAB_NAMESPACE"
KUBECTL_ENV = "KUBECTL"
DEFAULT_NAMESPACE = "swarm-lab"
FIELD_MANAGER = "incident-swarm"
PORT = 8080
REQUEST_MB = 64  # what the scheduler reserves per pod; the limit is the machine's memory
DEFAULT_MEMORY_MB = 256
KUBECTL_TIMEOUT_S = 30.0
EXEC_SLACK_S = 10.0
WAIT_MAX_S = 60
EVENTS_KEPT = 20
LOGS_KEPT = 100
REQUESTED_EXIT = 130  # the exit code SimFly reports for a stop or restart a user asked for
STOPPED_WAITING = frozenset({"CrashLoopBackOff", "RunContainerError", "CreateContainerError"})
FAILED_WAITING = frozenset({"ErrImagePull", "ImagePullBackOff", "InvalidImageName", "CreateContainerConfigError"})
FLY_DNS = re.compile(r"\b(https?://)([a-z0-9-]+)\.process\.([a-z0-9-]+)\.internal\b")
NAMESPACE_NAME = re.compile(r"[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?")
LOG_LINE = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?(Z|[+-]\d\d:\d\d) ?(.*)")
DURATION = re.compile(r"(\d+)(ms|s|m)?")


def run_kubectl(command: Sequence[str], stdin: str | None, timeout_s: float) -> tuple[int, str, str]:
    """Run kubectl: (exit code, stdout, stderr). A timeout reads as exit code 124."""
    try:
        done = subprocess.run(list(command), input=stdin, capture_output=True, text=True,
                              timeout=timeout_s, check=False)
    except subprocess.TimeoutExpired:
        return 124, "", f"kubectl timed out after {timeout_s:.0f} s"
    except OSError as exc:
        raise FlyError(f"kubectl could not run: {exc.strerror or exc}") from None
    return done.returncode, done.stdout, done.stderr


@dataclass(frozen=True)
class KubeAPI:
    app: str  # the namespace
    kubectl: str = "kubectl"
    kubeconfig: str | None = None
    image: str = IMAGE
    runner: Runner = field(default=run_kubectl, repr=False, compare=False)
    poll_s: float = 1.0

    # -- reading -------------------------------------------------------------------------------
    def list_machines(self) -> list[dict]:
        deployments = self._items("deployments", "-l", f"{LAB}=true")
        pods = current_pods(self._items("pods", "-l", f"{LAB}=true"))
        probes = self._probe_failures(pods.values())
        return [machine(d, pods.get(str(d["metadata"]["name"])), probes) for d in deployments]

    def get_machine(self, machine_id: str) -> dict:
        deployment = self._deployment(machine_id, "GET", "")
        pod = self._pod(machine_id)
        return machine(deployment, pod, self._probe_failures([pod]))

    def logs(self, machine_id: str | None = None) -> list[dict]:
        """Recent log lines (oldest first) of the current pods and of each container before its
        last restart: the last words of a crash are in the container that crashed."""
        if machine_id is not None:
            self._deployment(machine_id, "GET", "/logs")
        selector = f"{MACHINE}={machine_id}" if machine_id is not None else f"{LAB}=true"
        entries = [entry for pod in self._items("pods", "-l", selector) for entry in self._pod_logs(pod)]
        entries.sort(key=lambda entry: str(entry["timestamp"]))
        return entries[-LOGS_KEPT:]

    # -- changing ------------------------------------------------------------------------------
    def create_machine(self, config: Mapping[str, object], region: str, name: str,
                       skip_launch: bool = False) -> dict:
        machine_id = secrets.token_hex(7)
        now = now_ms()
        events = [event("launch", "created", "user", now)]
        if skip_launch:
            events.insert(0, event("update", "stopped", "flyd", now + 1))
        self._apply(self._objects(machine_id, config, region, name, 0 if skip_launch else 1, events))
        return self.get_machine(machine_id)

    def update_machine(self, machine_id: str, config: Mapping[str, object]) -> dict:
        """Roll the machine to ``config``. Like Fly, a stopped machine stays stopped and the
        event list starts over."""
        current = self._deployment(machine_id, "POST", "")
        notes, replicas, now = annotations(current), replicas_of(current), now_ms()
        events = [event("launch", "created", "user", now)]
        if replicas == 0:
            events.insert(0, event("update", "stopped", "flyd", now + 1))
        self._apply(self._objects(machine_id, config, notes.get(REGION, ""), notes.get(NAME, machine_id),
                                  replicas, events))
        return self.get_machine(machine_id)

    def start(self, machine_id: str) -> None:
        current = self._deployment(machine_id, "POST", "/start")
        pod = self._pod(machine_id)
        state = machine_state(current, pod)
        if state not in ("stopped", "failed"):
            raise self._refused(machine_id, "start", "stopped", state)
        if replicas_of(current) == 0:
            self._record(machine_id, current, [event("start", "started", "user")], replicas=1)
            return
        self._record(machine_id, current, [event("start", "started", "user"), *exits(pod)])
        if pod is not None:  # a crash loop or a failed pull: try again now, not after the back-off
            self._delete_pod(pod)

    def stop(self, machine_id: str) -> None:
        current = self._deployment(machine_id, "POST", "/stop")
        if replicas_of(current) == 0:
            raise self._refused(machine_id, "stop", "started", "stopped")
        now = now_ms()
        self._record(machine_id, current, [exit_event(REQUESTED_EXIT, now + 1, "user", requested=True),
                                           event("stop", "stopping", "user", now),
                                           *exits(self._pod(machine_id))], replicas=0)

    def restart(self, machine_id: str) -> None:
        current = self._deployment(machine_id, "POST", "/restart")
        pod = self._pod(machine_id)
        state = machine_state(current, pod)
        if state != "started" or pod is None:
            raise self._refused(machine_id, "restart", "started", state)
        now = now_ms()
        self._record(machine_id, current, [exit_event(REQUESTED_EXIT, now + 1, "user", requested=True),
                                           event("restart", "stopping", "user", now), *exits(pod)])
        self._delete_pod(pod)

    def destroy(self, machine_id: str) -> None:
        self._call(["delete", "deployment", machine_id, "--wait=false"],
                   what=f"DELETE /apps/{self.app}/machines/{machine_id}")

    def wait(self, machine_id: str, state: str, timeout_s: int = 60, instance_id: str | None = None) -> bool:
        """True when the machine reached ``state`` within ``timeout_s`` (1 to 60 seconds)."""
        deadline = time.monotonic() + max(1, min(WAIT_MAX_S, timeout_s))
        while True:
            try:
                raw = self.get_machine(machine_id)
            except FlyError:
                return False
            if raw.get("state") == state and instance_id in (None, raw.get("instance_id")):
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(self.poll_s)

    def exec(self, machine_id: str, command: Sequence[str], timeout_s: int = 10) -> dict:
        """Run a command in the machine's container. Used by the lab's fault injector, never by agents."""
        raw = self.get_machine(machine_id)
        pod = str((raw.get("k8s") or {}).get("pod") or "")
        if raw.get("state") != "started" or not pod:
            raise self._refused(machine_id, "exec", "started", str(raw.get("state")))
        code, out, err = self._call(["exec", pod, "-c", CONTAINER, "--", *command],
                                    timeout_s=timeout_s + EXEC_SLACK_S, check=False)
        return {"stdout": out, "stderr": err, "exit_code": code}

    # -- kubectl -------------------------------------------------------------------------------
    def _call(self, args: Sequence[str], stdin: str | None = None, timeout_s: float = KUBECTL_TIMEOUT_S,
              check: bool = True, what: str = "") -> tuple[int, str, str]:
        command = [self.kubectl, *(("--kubeconfig", self.kubeconfig) if self.kubeconfig else ()),
                   "-n", self.app, *args]
        code, out, err = self.runner(command, stdin, timeout_s)
        if check and code != 0:
            raise FlyError(error_text(what or f"kubectl {args[0]}", code, err))
        return code, out, err

    def _items(self, kind: str, *args: str) -> list[dict]:
        _, out, _ = self._call(["get", kind, *args, "-o", "json"])
        return [dict(item) for item in json.loads(out or "{}").get("items") or []]

    def _deployment(self, machine_id: str, verb: str, path: str) -> dict:
        _, out, _ = self._call(["get", "deployment", machine_id, "-o", "json"],
                               what=f"{verb} /apps/{self.app}/machines/{machine_id}{path}")
        return dict(json.loads(out))

    def _pod(self, machine_id: str) -> dict | None:
        return current_pods(self._items("pods", "-l", f"{MACHINE}={machine_id}")).get(machine_id)

    def _delete_pod(self, pod: Mapping[str, object]) -> None:
        name = str(mapping(pod.get("metadata")).get("name", ""))
        self._call(["delete", "pod", name, "--wait=false"], check=False)  # a pod already gone is fine

    def _probe_failures(self, pods: Iterable[Mapping[str, object] | None]) -> dict[str, str]:
        """The newest failed-probe message of each pod; read only while a running pod is not ready."""
        if not any(pod is not None and running_unready(pod) for pod in pods):
            return {}
        newest: dict[str, tuple[int, str]] = {}
        for item in self._items("events", "--field-selector", "reason=Unhealthy"):
            name = str(mapping(item.get("involvedObject")).get("name", ""))
            at = epoch_ms(mapping(item.get("series")).get("lastObservedTime") or item.get("lastTimestamp")
                          or item.get("eventTime") or mapping(item.get("metadata")).get("creationTimestamp"))
            if name and (name not in newest or at >= newest[name][0]):
                newest[name] = (at, " ".join(str(item.get("message", "")).split()))
        return {name: message for name, (_, message) in newest.items()}

    def _pod_logs(self, pod: Mapping[str, object]) -> list[dict]:
        meta = mapping(pod.get("metadata"))
        machine_id = str(mapping(meta.get("labels")).get(MACHINE, ""))
        region = str(mapping(meta.get("annotations")).get(REGION, ""))
        status = container_status(pod)
        if status is None:
            return []
        runs = [["--previous"]] if int(status.get("restartCount", 0)) > 0 else []
        if "waiting" not in mapping(status.get("state")):  # a container waiting to start has no output yet
            runs.append([])
        entries: list[dict] = []
        for extra in runs:
            code, out, _ = self._call(["logs", str(meta.get("name", "")), "-c", CONTAINER, "--timestamps",
                                       f"--tail={LOGS_KEPT}", *extra], check=False)
            if code == 0:
                entries += [entry for line in out.splitlines() if (entry := log_entry(line, machine_id, region))]
        return entries

    def _apply(self, objects: Sequence[Mapping[str, object]]) -> None:
        body = json.dumps({"apiVersion": "v1", "kind": "List", "items": list(objects)})
        self._call(["apply", "--server-side", "--force-conflicts", f"--field-manager={FIELD_MANAGER}", "-f", "-"],
                   stdin=body)

    def _record(self, machine_id: str, current: Mapping[str, object], new: Sequence[Mapping[str, object]],
                replicas: int | None = None) -> None:
        """Prepend events to the machine's own list (newest first) and scale it in the same patch."""
        patch: dict[str, object] = {"metadata": {"annotations": {
            EVENTS: json.dumps(newest_first([*new, *stored_events(current)]))}}}
        if replicas is not None:
            patch["spec"] = {"replicas": replicas}
        self._call(["patch", "deployment", machine_id, "--type=merge", "-p", json.dumps(patch)],
                   what=f"POST /apps/{self.app}/machines/{machine_id}")

    def _refused(self, machine_id: str, verb: str, wanted: str, state: str) -> FlyError:
        return FlyError(f"POST /apps/{self.app}/machines/{machine_id}/{verb}: HTTP 412 machine not in "
                        f"{wanted} state (it is {state})")

    def _objects(self, machine_id: str, config: Mapping[str, object], region: str, name: str, replicas: int,
                 events: Sequence[Mapping[str, object]]) -> list[dict]:
        files, group = file_entries(config), group_of(config)
        return [namespace(self.app), *([service(self.app, group)] if group else []),
                *([config_map(self.app, files)] if files else []),
                deployment(self.app, machine_id, config, region, name, replicas, events, self.image)]


# -- from a Fly machine config to Kubernetes objects ----------------------------------------------
def namespace(app: str) -> dict:
    return {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": app, "labels": {LAB: "true"}}}


def service(app: str, group: str) -> dict:
    """The group's Service: what ``<group>.process.<app>.internal`` is on Fly. Fly's private DNS
    does not look at health checks, so the Service does not either: a caller can land on a
    sick machine of the group, as on Fly."""
    return {"apiVersion": "v1", "kind": "Service",
            "metadata": {"name": group, "namespace": app, "labels": {LAB: "true"}},
            "spec": {"selector": {LAB: "true", GROUP: group}, "publishNotReadyAddresses": True,
                     "ports": [{"name": "http", "port": PORT, "targetPort": PORT}]}}


def config_map(app: str, files: Sequence[tuple[str, str, str]]) -> dict:
    return {"apiVersion": "v1", "kind": "ConfigMap",
            "metadata": {"name": files_name(files), "namespace": app, "labels": {LAB: "true"}},
            "binaryData": {key: raw for key, _, raw in files}}


def deployment(app: str, machine_id: str, config: Mapping[str, object], region: str, name: str,
               replicas: int, events: Sequence[Mapping[str, object]], image: str = IMAGE) -> dict:
    files, group = file_entries(config), group_of(config)
    labels = {LAB: "true", MACHINE: machine_id, **({GROUP: group} if group else {})}
    pod: dict[str, object] = {
        "containers": [container(app, machine_id, config, region, image)],
        "shareProcessNamespace": True,  # the service is then not PID 1, which ignores SIGSTOP
        "enableServiceLinks": False, "automountServiceAccountToken": False,
        "terminationGracePeriodSeconds": 2}
    if files:
        pod["volumes"] = [{"name": FILES_VOLUME, "configMap": {"name": files_name(files)}}]
    return {"apiVersion": "apps/v1", "kind": "Deployment",
            "metadata": {"name": machine_id, "namespace": app, "labels": labels,
                         "annotations": {CONFIG: json.dumps(config, sort_keys=True), NAME: name, REGION: region,
                                         EVENTS: json.dumps(list(events))}},
            "spec": {"replicas": replicas, "revisionHistoryLimit": 2, "strategy": {"type": "Recreate"},
                     "selector": {"matchLabels": {MACHINE: machine_id}},
                     "template": {"metadata": {"labels": labels,  # a new rollout annotation: every update rolls
                                               "annotations": {REGION: region, ROLLOUT: str(now_ms())}},
                                  "spec": pod}}}


def container(app: str, machine_id: str, config: Mapping[str, object], region: str, image: str = IMAGE) -> dict:
    spec: dict[str, object] = {
        "name": CONTAINER, "image": image, "imagePullPolicy": "IfNotPresent",
        "env": [{"name": key, "value": value} for key, value in pod_env(config, app, machine_id, region).items()],
        "ports": [{"name": "http", "containerPort": PORT}],
        "resources": resources(config)}
    command = [str(part) for part in mapping(config.get("init")).get("cmd") or []]
    if command:
        spec["command"] = command
    files = file_entries(config)
    if files:
        spec["volumeMounts"] = [{"name": FILES_VOLUME, "mountPath": path, "subPath": key, "readOnly": True}
                                for key, path, _ in files]
    probe = readiness_probe(config)
    if probe is not None:
        spec["readinessProbe"] = probe
    return spec


def pod_env(config: Mapping[str, object], app: str, machine_id: str, region: str) -> dict[str, str]:
    env = {str(key): in_cluster(str(value)) for key, value in mapping(config.get("env")).items()}
    return {**env, "FLY_MACHINE_ID": machine_id, "FLY_APP_NAME": app, "FLY_REGION": region}


def in_cluster(value: str) -> str:
    """Fly's private DNS name of a process group as the group's Service in the app's namespace:
    http://api.process.lab.internal:8080 -> http://api.lab.svc.cluster.local:8080."""
    return FLY_DNS.sub(lambda m: f"{m.group(1)}{m.group(2)}.{m.group(3)}.svc.cluster.local", value)


def resources(config: Mapping[str, object]) -> dict:
    memory = int(mapping(config.get("guest")).get("memory_mb") or DEFAULT_MEMORY_MB)
    return {"limits": {"memory": f"{memory}Mi"},
            "requests": {"memory": f"{min(REQUEST_MB, memory)}Mi", "cpu": "50m"}}


def readiness_probe(config: Mapping[str, object]) -> dict | None:
    """The first HTTP check as a readiness probe: one failure takes the pod out of its Service."""
    for value in mapping(config.get("checks")).values():
        check = mapping(value)
        if check.get("type") == "http":
            return {"httpGet": {"path": str(check.get("path") or "/"), "port": int(check.get("port") or PORT)},
                    "periodSeconds": seconds(check.get("interval"), 10),
                    "timeoutSeconds": seconds(check.get("timeout"), 2),
                    "initialDelaySeconds": seconds(check.get("grace_period"), 0, minimum=0),
                    "failureThreshold": 1, "successThreshold": 1}
    return None


def seconds(text: object, default: int, minimum: int = 1) -> int:
    """Whole seconds of a Fly duration such as "10s", "500ms" or "1m"."""
    match = DURATION.fullmatch(str(text or "").strip())
    if match is None:
        return default
    value, unit = int(match.group(1)), match.group(2) or "s"
    total = value // 1000 if unit == "ms" else value * 60 if unit == "m" else value
    return max(minimum, total)


def file_entries(config: Mapping[str, object]) -> list[tuple[str, str, str]]:
    """(ConfigMap key, path in the container, base64 content) of each file of the config."""
    files = config.get("files")
    entries = []
    for index, value in enumerate(files if isinstance(files, list) else []):
        item = mapping(value)
        path, raw = str(item.get("guest_path") or ""), item.get("raw_value")
        if path and isinstance(raw, str):
            entries.append((f"file{index}", path, raw))
    return entries


def files_name(files: Sequence[tuple[str, str, str]]) -> str:
    """A ConfigMap per content: a new service version is a new ConfigMap, never an edit under a running pod."""
    return "lab-files-" + hashlib.sha256(json.dumps(list(files)).encode("utf-8")).hexdigest()[:10]


def group_of(config: Mapping[str, object]) -> str:
    return str(mapping(config.get("metadata")).get("lab_group") or "")


# -- from Kubernetes objects back to a Fly machine -------------------------------------------------
def machine(deployment: Mapping[str, object], pod: Mapping[str, object] | None, probes: Mapping[str, str]) -> dict:
    notes = annotations(deployment)
    machine_id = str(mapping(deployment.get("metadata")).get("name", ""))
    try:
        config = json.loads(notes.get(CONFIG) or "{}")
    except json.JSONDecodeError:
        config = {}
    state = machine_state(deployment, pod)
    events = machine_events(deployment, pod)
    status = container_status(pod) or {}
    current, last = mapping(status.get("state")), mapping(status.get("lastState"))
    pod_meta = mapping((pod or {}).get("metadata"))
    reason = mapping(current.get("waiting")).get("reason") or mapping(current.get("terminated")).get("reason")
    return {"id": machine_id, "name": notes.get(NAME, machine_id), "state": state, "region": notes.get(REGION, ""),
            "instance_id": str(pod_meta.get("uid", "")), "config": config,
            "checks": machine_checks(config, state, pod, probes, events), "events": events,
            "k8s": {"pod": str(pod_meta.get("name", "")),
                    "phase": str(mapping((pod or {}).get("status")).get("phase", "")),
                    "reason": str(reason or ""), "last_exit": str(mapping(last.get("terminated")).get("reason") or ""),
                    "restarts": int(status.get("restartCount", 0)),
                    "ready": ready_condition(pod).get("status") == "True"}}


def machine_state(deployment: Mapping[str, object], pod: Mapping[str, object] | None) -> str:
    """Fly's machine state from the Deployment (scaled to zero: stopped) and its current pod. A pod
    of an older version reads "replacing" from the moment of the update, as on Fly, not "started"
    until the Deployment gets to it."""
    if replicas_of(deployment) == 0:
        return "stopping" if pod is not None else "stopped"
    if pod is None:
        return "starting"
    if mapping(pod.get("metadata")).get("deletionTimestamp") or outdated(deployment, pod):
        return "replacing"
    state = mapping((container_status(pod) or {}).get("state"))
    if "running" in state:
        return "started"
    if "waiting" in state:
        reason = str(mapping(state["waiting"]).get("reason", ""))
        return "failed" if reason in FAILED_WAITING else "stopped" if reason in STOPPED_WAITING else "starting"
    return "stopped" if "terminated" in state else "starting"


def machine_checks(config: Mapping[str, object], state: str, pod: Mapping[str, object] | None,
                   probes: Mapping[str, str], events: Sequence[Mapping[str, object]]) -> list[dict]:
    """Fly's check results: the pod's Ready condition, and the kubelet's message when it failed."""
    names = list(mapping(config.get("checks")))
    if not names:
        return []
    ready = ready_condition(pod)
    if state != "started":
        status, output = "warning", "the machine hasn't started"
    elif ready.get("status") == "True":
        status, output = "passing", "ok"
    else:
        pod_name = str(mapping((pod or {}).get("metadata")).get("name", ""))
        status, output = "critical", probes.get(pod_name, "readiness probe has not passed yet")
    newest = max((int(str(e.get("timestamp", 0))) for e in events), default=0)
    since = str(ready.get("lastTransitionTime") or iso(newest or now_ms()))
    return [{"name": name, "status": status, "output": output, "updated_at": since} for name in names]


def machine_events(deployment: Mapping[str, object], pod: Mapping[str, object] | None) -> list[dict]:
    """The API's own events and the kubelet's starts and exits, newest first. An update starts the
    list over, so the pod of the version before it adds nothing."""
    current = None if pod is None or outdated(deployment, pod) else pod
    return newest_first([*stored_events(deployment), *kubelet_events(current)])


def newest_first(events: Iterable[Mapping[str, object]]) -> list[dict]:
    """At most EVENTS_KEPT events, newest first; an event kept from a pod that is gone and the same
    event read from the pod itself count once. Equal times keep their order."""
    unique = {str(e.get("id")): dict(e) for e in events}
    return sorted(unique.values(), key=lambda e: int(str(e.get("timestamp", 0))), reverse=True)[:EVENTS_KEPT]


def exits(pod: Mapping[str, object] | None) -> list[dict]:
    """The pod's exits, kept by the API before the pod goes: on Fly a machine keeps its history."""
    return [e for e in kubelet_events(pod) if e["type"] == "exit"]


def outdated(deployment: Mapping[str, object], pod: Mapping[str, object]) -> bool:
    """The pod runs a version the Deployment has replaced since (every apply sets a new rollout mark)."""
    wanted = str(dig(deployment, "spec", "template", "metadata", "annotations", ROLLOUT) or "")
    return bool(wanted) and annotations(pod).get(ROLLOUT, wanted) != wanted


def kubelet_events(pod: Mapping[str, object] | None) -> list[dict]:
    status = container_status(pod)
    if status is None:
        return []
    found = []
    for which in ("lastState", "state"):
        state = mapping(status.get(which))
        if "terminated" in state:
            done = mapping(state["terminated"])
            found.append(exit_event(int(done.get("exitCode", 0)), epoch_ms(done.get("finishedAt")), "kubelet",
                                    oom=done.get("reason") == "OOMKilled"))
        if "running" in state:
            found.append(event("start", "started", "kubelet", epoch_ms(mapping(state["running"]).get("startedAt"))))
    return found


def stored_events(deployment: Mapping[str, object]) -> list[dict]:
    try:
        events = json.loads(annotations(deployment).get(EVENTS) or "[]")
    except json.JSONDecodeError:
        return []
    return [dict(e) for e in events if isinstance(e, Mapping)] if isinstance(events, list) else []


def event(kind: str, status: str, source: str, at: int | None = None) -> dict:
    stamp = now_ms() if at is None else at
    return {"id": f"{stamp:013d}-{kind}", "type": kind, "status": status, "source": source, "timestamp": stamp}


def exit_event(code: int, at: int | None, source: str, oom: bool = False, requested: bool = False) -> dict:
    record = event("exit", "stopped", source, at)
    record["request"] = {"exit_event": {"exit_code": code, "oom_killed": oom, "requested_stop": requested}}
    return record


def log_entry(line: str, machine_id: str, region: str) -> dict | None:
    """A ``kubectl logs --timestamps`` line as a Fly log entry (UTC, milliseconds); None for anything
    else. The node writes its own time zone's offset, the entry is in UTC like Fly's."""
    match = LOG_LINE.fullmatch(line.rstrip("\r"))
    if match is None:
        return None
    zone = "+00:00" if match.group(3) == "Z" else match.group(3)
    try:
        stamp = datetime.fromisoformat(match.group(1) + zone).astimezone(UTC)
    except ValueError:
        return None
    millis = (match.group(2) or "").ljust(3, "0")[:3]
    return {"timestamp": stamp.strftime("%Y-%m-%dT%H:%M:%S") + f".{millis}Z", "message": match.group(4),
            "level": "info", "instance": machine_id, "region": region}


def current_pods(pods: Iterable[Mapping[str, object]]) -> dict[str, dict]:
    """Each machine's pod: the newest one not being deleted, else the newest one."""
    chosen: dict[str, dict] = {}
    for pod in pods:
        machine_id = str(mapping(mapping(pod.get("metadata")).get("labels")).get(MACHINE) or "")
        if machine_id and (machine_id not in chosen or _rank(pod) > _rank(chosen[machine_id])):
            chosen[machine_id] = dict(pod)
    return chosen


def _rank(pod: Mapping[str, object]) -> tuple[bool, str]:
    meta = mapping(pod.get("metadata"))
    return "deletionTimestamp" not in meta, str(meta.get("creationTimestamp", ""))


def container_status(pod: Mapping[str, object] | None) -> dict | None:
    statuses = [mapping(s) for s in mapping((pod or {}).get("status")).get("containerStatuses") or []]
    return next((s for s in statuses if s.get("name") == CONTAINER), statuses[0] if statuses else None)


def ready_condition(pod: Mapping[str, object] | None) -> dict:
    conditions = [mapping(c) for c in mapping((pod or {}).get("status")).get("conditions") or []]
    return next((c for c in conditions if c.get("type") == "Ready"), {})


def running_unready(pod: Mapping[str, object]) -> bool:
    running = "running" in mapping((container_status(pod) or {}).get("state"))
    return running and ready_condition(pod).get("status") != "True"


def annotations(obj: Mapping[str, object]) -> dict[str, str]:
    return {str(k): str(v) for k, v in mapping(mapping(obj.get("metadata")).get("annotations")).items()}


def replicas_of(deployment: Mapping[str, object]) -> int:
    return int(mapping(deployment.get("spec")).get("replicas", 1))


def mapping(value: object) -> dict:
    return dict(value) if isinstance(value, Mapping) else {}


def dig(value: object, *keys: str) -> object:
    for key in keys:
        value = mapping(value).get(key)
    return value


def error_text(what: str, code: int, stderr: str) -> str:
    if "(NotFound)" in stderr:
        return f"{what}: HTTP 404 machine not found"
    return f"{what}: kubectl exit {code}: {' '.join(stderr.split())[:200]}"


def now_ms() -> int:
    return int(time.time() * 1000)


def epoch_ms(stamp: object) -> int:
    try:
        return int(datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp() * 1000)
    except ValueError:
        return 0


def iso(millis: int) -> str:
    stamp = datetime.fromtimestamp(millis / 1000, UTC)
    return stamp.strftime("%Y-%m-%dT%H:%M:%S") + f".{stamp.microsecond // 1000:03d}Z"


def from_environment() -> KubeAPI:
    """The lab namespace from ``K8S_LAB_NAMESPACE`` (default swarm-lab); kubectl from ``KUBECTL``
    (default: the one on PATH), which finds its cluster through ``KUBECONFIG`` as usual."""
    namespace_name = os.environ.get(NAMESPACE_ENV) or DEFAULT_NAMESPACE
    if NAMESPACE_NAME.fullmatch(namespace_name) is None:
        raise FlyError(f"{NAMESPACE_ENV}={namespace_name!r} is not a Kubernetes namespace name")
    return KubeAPI(app=namespace_name, kubectl=os.environ.get(KUBECTL_ENV) or "kubectl")
