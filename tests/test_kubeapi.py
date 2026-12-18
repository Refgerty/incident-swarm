"""KubeAPI against a fake kubectl: a Fly machine config becomes Kubernetes objects, and pods read
back as Fly machines (states, checks, events, logs), with Fly's 404 and 412."""

from __future__ import annotations

import base64
import copy
import itertools
import json
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest

from incident_swarm.live import cli
from incident_swarm.live import kubeapi as k
from incident_swarm.live.flyapi import FlyError
from incident_swarm.live.lab import TEAM, LabMachine, LabState, base_env, is_healthy, load, machine_config, save
from incident_swarm.live.simfly import SimFly

NS = "swarm-lab"
READY_AT = "2026-01-01T10:00:10Z"
RUNNING = {"running": {"startedAt": "2026-01-01T10:00:05Z"}}
CRASH = {"waiting": {"reason": "CrashLoopBackOff", "message": "back-off 10s restarting failed container"}}
OOM_EXIT = {"terminated": {"exitCode": 137, "reason": "OOMKilled", "finishedAt": "2026-01-01T10:00:04Z"}}
NOT_FOUND = 'Error from server (NotFound): deployments.apps "{}" not found'


class FakeKubectl:
    """Answers the kubectl commands KubeAPI runs from objects in memory, and records them."""

    def __init__(self) -> None:
        self.deployments: dict[str, dict] = {}
        self.pods: list[dict] = []
        self.events: list[dict] = []
        self.logs: dict[tuple[str, bool], str] = {}
        self.exec_result = (0, "", "")
        self.applied: list[dict] = []
        self.deleted: list[str] = []
        self.calls: list[list[str]] = []
        self.timeouts: list[float] = []

    def __call__(self, command: Sequence[str], stdin: str | None, timeout_s: float) -> tuple[int, str, str]:
        assert list(command[:3]) == ["kubectl", "-n", NS], command
        args = list(command[3:])
        self.calls.append(args)
        self.timeouts.append(timeout_s)
        handler = {"get": self._get, "apply": self._apply, "patch": self._patch, "delete": self._delete,
                   "exec": self._exec, "logs": self._logs}[args[0]]
        return handler(args[1:], stdin)

    def _get(self, args: list[str], _: str | None) -> tuple[int, str, str]:
        kind = args[0]
        if kind == "deployment":
            found = self.deployments.get(args[1])
            return (0, json.dumps(found), "") if found else (1, "", NOT_FOUND.format(args[1]))
        if kind == "deployments":
            return 0, json.dumps({"items": list(self.deployments.values())}), ""
        if kind == "pods":
            key, value = args[args.index("-l") + 1].split("=")
            return 0, json.dumps({"items": [p for p in self.pods if p["metadata"]["labels"].get(key) == value]}), ""
        assert kind == "events" and args[1:3] == ["--field-selector", "reason=Unhealthy"], args
        return 0, json.dumps({"items": self.events}), ""

    def _apply(self, args: list[str], stdin: str | None) -> tuple[int, str, str]:
        assert {"--server-side", "--force-conflicts", "--field-manager=incident-swarm"} <= set(args) and stdin
        for item in json.loads(stdin)["items"]:
            self.applied.append(item)
            if item["kind"] == "Deployment":
                self.deployments[item["metadata"]["name"]] = item
        return 0, "", ""

    def _patch(self, args: list[str], _: str | None) -> tuple[int, str, str]:
        name, patch = args[1], json.loads(args[args.index("-p") + 1])
        if name not in self.deployments:
            return 1, "", NOT_FOUND.format(name)
        self.deployments[name]["metadata"]["annotations"].update(patch["metadata"]["annotations"])
        self.deployments[name]["spec"].update(patch.get("spec", {}))
        return 0, "", ""

    def _delete(self, args: list[str], _: str | None) -> tuple[int, str, str]:
        kind, name = args[0], args[1]
        if kind == "pod":
            self.deleted.append(name)
            self.pods = [p for p in self.pods if p["metadata"]["name"] != name]
            return 0, "", ""
        if self.deployments.pop(name, None) is None:
            return 1, "", NOT_FOUND.format(name)
        return 0, "", ""

    def _exec(self, args: list[str], _: str | None) -> tuple[int, str, str]:
        return self.exec_result

    def _logs(self, args: list[str], _: str | None) -> tuple[int, str, str]:
        text = self.logs.get((args[0], "--previous" in args))
        return (0, text, "") if text is not None else (1, "", "previous terminated container not found")


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """A clock that moves a second per reading: every apply gets a new rollout mark."""
    ticks = itertools.count(1_798_000_000_000, 1000)
    monkeypatch.setattr(k, "now_ms", lambda: next(ticks))


@pytest.fixture
def fake() -> FakeKubectl:
    return FakeKubectl()


@pytest.fixture
def api(fake: FakeKubectl) -> k.KubeAPI:
    return k.KubeAPI(app=NS, runner=fake, poll_s=0.01)


def lab_config(group: str = "api", standby: bool = False) -> dict:
    return machine_config(group, base_env(group, NS), "v1", TEAM, standby)


def pod_for(deployment: dict, name: str, state: dict, last: dict | None = None, ready: bool = False,
            restarts: int = 0, **meta: str) -> dict:
    """A pod as its ReplicaSet makes it: labels and annotations from the Deployment's template."""
    template = deployment["spec"]["template"]["metadata"]
    return {"metadata": {"name": name, "uid": f"uid-{name}", "labels": dict(template["labels"]),
                         "annotations": dict(template["annotations"]), "creationTimestamp": "2026-01-01T10:00:00Z",
                         **meta},
            "status": {"phase": "Running" if "running" in state else "Pending",
                       "conditions": [{"type": "Ready", "status": "True" if ready else "False",
                                       "lastTransitionTime": READY_AT}],
                       "containerStatuses": [{"name": "service", "state": state, "lastState": last or {},
                                              "restartCount": restarts}]}}


def add_pod(fake: FakeKubectl, machine_id: str, name: str, state: dict, **kwargs: object) -> dict:
    pod = pod_for(fake.deployments[machine_id], name, state, **kwargs)  # type: ignore[arg-type]
    fake.pods.append(pod)
    return pod


def unhealthy(pod: str, message: str, at: str, series: bool = False) -> dict:
    stamp = {"series": {"lastObservedTime": at}} if series else {"lastTimestamp": at}
    return {"involvedObject": {"kind": "Pod", "name": pod}, "reason": "Unhealthy", "message": message,
            "metadata": {"creationTimestamp": "2026-01-01T09:00:00Z"}, **stamp}


# -- from a Fly machine config to Kubernetes objects ----------------------------------------------
def test_a_fly_machine_config_becomes_a_deployment_with_one_pod() -> None:
    config = lab_config()
    deployment = k.deployment(NS, "m1", config, "k3s", "api-k3s-01", 1, [])
    spec, template = deployment["spec"], deployment["spec"]["template"]
    pod, (container,) = template["spec"], template["spec"]["containers"]
    assert (spec["replicas"], spec["strategy"], spec["revisionHistoryLimit"]) == (1, {"type": "Recreate"}, 2)
    assert template["metadata"]["labels"] == {k.LAB: "true", k.MACHINE: "m1", k.GROUP: "api"}
    assert (container["image"], container["imagePullPolicy"]) == ("python:3.12-slim", "IfNotPresent")
    assert container["command"] == config["init"]["cmd"]
    env = {e["name"]: e["value"] for e in container["env"]}
    assert env["UPSTREAM"] == f"http://partner.{NS}.svc.cluster.local:8080"
    assert (env["FLY_MACHINE_ID"], env["FLY_APP_NAME"], env["FLY_REGION"], env["RELEASE"]) == ("m1", NS, "k3s", "v1")
    assert env["PAYMENTS_DSN"] == config["env"]["PAYMENTS_DSN"]  # not Fly's private DNS: kept as it is
    assert container["resources"] == {"limits": {"memory": "256Mi"}, "requests": {"memory": "64Mi", "cpu": "50m"}}
    probe = container["readinessProbe"]
    assert probe["httpGet"] == {"path": "/health", "port": 8080}
    assert (probe["periodSeconds"], probe["timeoutSeconds"], probe["initialDelaySeconds"],
            probe["failureThreshold"]) == (10, 3, 5, 1)
    assert "livenessProbe" not in container  # a frozen process stays frozen until someone restarts it
    assert (pod["shareProcessNamespace"], pod["enableServiceLinks"], pod["terminationGracePeriodSeconds"]) == (
        True, False, 2)
    files = k.file_entries(config)
    assert container["volumeMounts"] == [{"name": "files", "mountPath": "/app/lab_service.py", "subPath": "file0",
                                          "readOnly": True}]
    assert pod["volumes"] == [{"name": "files", "configMap": {"name": k.files_name(files)}}]
    notes = deployment["metadata"]["annotations"]
    assert json.loads(notes[k.CONFIG]) == config and (notes[k.NAME], notes[k.REGION]) == ("api-k3s-01", "k3s")


def test_files_go_into_a_config_map_named_by_content_and_each_group_gets_a_service() -> None:
    files = k.file_entries(lab_config())
    config_map = k.config_map(NS, files)
    assert config_map["metadata"]["name"] == k.files_name(files) and k.files_name(files).startswith("lab-files-")
    assert b"def " in base64.b64decode(config_map["binaryData"]["file0"])
    assert k.files_name([("file0", "/app/a.py", "YQ==")]) != k.files_name([("file0", "/app/a.py", "Yg==")])
    service = k.service(NS, "api")
    assert service["spec"]["selector"] == {k.LAB: "true", k.GROUP: "api"}
    assert service["spec"]["publishNotReadyAddresses"] is True  # like Fly's private DNS: sick machines too
    assert service["spec"]["ports"] == [{"name": "http", "port": 8080, "targetPort": 8080}]


def test_a_config_without_files_or_checks_needs_no_volume_and_no_probe() -> None:
    config = {"init": {"cmd": ["sleep", "inf"]}, "guest": {"memory_mb": 32}}
    (container,) = k.deployment(NS, "m1", config, "k3s", "plain", 1, [])["spec"]["template"]["spec"]["containers"]
    assert "volumeMounts" not in container and "readinessProbe" not in container
    assert container["resources"]["requests"]["memory"] == "32Mi"  # never more than the limit


@pytest.mark.parametrize(("value", "expected"), [
    ("http://api.process.swarm-lab.internal:8080", "http://api.swarm-lab.svc.cluster.local:8080"),
    ("http://api-v2.process.swarm-lab.internal:8080/x", "http://api-v2.swarm-lab.svc.cluster.local:8080/x"),
    ("https://partner.process.lab.internal:8443", "https://partner.lab.svc.cluster.local:8443"),
    ("postgres://payments.lab.internal:5432/payments", "postgres://payments.lab.internal:5432/payments"),
    ("api.process.lab.internal", "api.process.lab.internal"),
])
def test_fly_private_dns_becomes_the_groups_service(value: str, expected: str) -> None:
    assert k.in_cluster(value) == expected


@pytest.mark.parametrize(("text", "minimum", "expected"), [
    ("10s", 1, 10), ("3", 1, 3), ("1500ms", 1, 1), ("500ms", 1, 1), ("2m", 1, 120), ("0s", 0, 0), ("", 1, 7),
    ("soon", 1, 7),
])
def test_fly_durations_become_whole_seconds(text: str, minimum: int, expected: int) -> None:
    assert k.seconds(text, 7, minimum=minimum) == expected


# -- from Kubernetes objects back to a Fly machine -------------------------------------------------
@pytest.mark.parametrize(("replicas", "state", "meta", "expected"), [
    (0, None, {}, "stopped"),
    (0, RUNNING, {}, "stopping"),
    (1, None, {}, "starting"),
    (1, {"waiting": {"reason": "ContainerCreating"}}, {}, "starting"),
    (1, RUNNING, {}, "started"),
    (1, RUNNING, {"deletionTimestamp": "2026-01-01T10:01:00Z"}, "replacing"),
    (1, CRASH, {}, "stopped"),
    (1, {"waiting": {"reason": "RunContainerError"}}, {}, "stopped"),
    (1, {"waiting": {"reason": "ImagePullBackOff"}}, {}, "failed"),
    (1, {"waiting": {"reason": "CreateContainerConfigError"}}, {}, "failed"),
    (1, {"terminated": {"exitCode": 1, "reason": "Error"}}, {}, "stopped"),
])
def test_pods_read_as_fly_machine_states(replicas: int, state: dict | None, meta: dict, expected: str) -> None:
    deployment = k.deployment(NS, "m1", lab_config(), "k3s", "api-k3s-01", replicas, [])
    pod = None if state is None else pod_for(deployment, "p1", state, **meta)
    assert k.machine_state(deployment, pod) == expected


def test_the_pod_of_the_version_before_an_update_reads_replacing_and_adds_no_events() -> None:
    before = k.deployment(NS, "m1", lab_config(), "k3s", "api-k3s-01", 1, [])
    pod = pod_for(before, "p1", RUNNING, last=OOM_EXIT, ready=True, restarts=1)
    after = copy.deepcopy(before)
    after["spec"]["template"]["metadata"]["annotations"][k.ROLLOUT] = "later"
    assert k.machine_state(before, pod) == "started" and k.machine_state(after, pod) == "replacing"
    assert [e["type"] for e in k.machine_events(before, pod)] == ["start", "exit"]
    assert k.machine_events(after, pod) == []


def test_an_exit_kept_from_a_pod_counts_once_while_the_pod_is_still_there() -> None:
    deployment = k.deployment(NS, "m1", lab_config(), "k3s", "api-k3s-01", 1, [])
    pod = pod_for(deployment, "p1", CRASH, last=OOM_EXIT, restarts=1)
    deployment["metadata"]["annotations"][k.EVENTS] = json.dumps(k.exits(pod))
    assert [e["type"] for e in k.machine_events(deployment, pod)] == ["exit"]


def test_the_newest_container_is_the_current_pod_and_a_pod_being_deleted_counts_last() -> None:
    deployment = k.deployment(NS, "m1", lab_config(), "k3s", "api-k3s-01", 1, [])
    old = pod_for(deployment, "old", RUNNING, creationTimestamp="2026-01-01T10:00:00Z")
    going = pod_for(deployment, "going", RUNNING, creationTimestamp="2026-01-01T10:05:00Z",
                    deletionTimestamp="2026-01-01T10:06:00Z")
    new = pod_for(deployment, "new", RUNNING, creationTimestamp="2026-01-01T10:02:00Z")
    assert k.current_pods([old, going, new])["m1"]["metadata"]["name"] == "new"
    assert k.current_pods([going])["m1"]["metadata"]["name"] == "going"


def test_checks_report_readiness_and_the_kubelets_probe_message(fake: FakeKubectl, api: k.KubeAPI) -> None:
    created = api.create_machine(lab_config(), "k3s", "api-k3s-01")
    machine_id = created["id"]
    assert created["state"] == "starting"
    assert [(c["name"], c["status"], c["output"]) for c in created["checks"]] == [
        ("http", "warning", "the machine hasn't started")]
    add_pod(fake, machine_id, "p1", RUNNING, ready=True)
    raw = api.get_machine(machine_id)
    assert [(c["status"], c["output"], c["updated_at"]) for c in raw["checks"]] == [("passing", "ok", READY_AT)]
    assert is_healthy(raw) and raw["instance_id"] == "uid-p1" and raw["k8s"]["ready"] is True
    assert not any(call[1] == "events" for call in fake.calls)  # read only while a running pod is not ready
    fake.pods[0]["status"]["conditions"][0]["status"] = "False"
    fake.events = [
        unhealthy("p1", "Readiness probe failed: HTTP probe failed with statuscode: 500", "2026-01-01T10:02:00Z"),
        unhealthy("p1", 'Readiness probe failed: Get "http://10.42.0.x:8080/health": context deadline\nexceeded',
                  "2026-01-01T10:03:00Z", series=True),
        unhealthy("other", "Readiness probe failed: connection refused", "2026-01-01T10:04:00Z")]
    raw = api.get_machine(machine_id)
    assert not is_healthy(raw)
    assert [(c["status"], c["output"]) for c in raw["checks"]] == [
        ("critical", 'Readiness probe failed: Get "http://10.42.0.x:8080/health": context deadline exceeded')]
    fake.events = []
    assert api.get_machine(machine_id)["checks"][0]["output"] == "readiness probe has not passed yet"


def test_exits_come_from_the_container_and_outlive_its_pod(fake: FakeKubectl, api: k.KubeAPI) -> None:
    machine_id = api.create_machine(lab_config(), "k3s", "api-k3s-01")["id"]
    add_pod(fake, machine_id, "p1", CRASH, last=OOM_EXIT, restarts=2)
    raw = api.get_machine(machine_id)
    assert raw["state"] == "stopped"
    assert raw["k8s"] == {"pod": "p1", "phase": "Pending", "reason": "CrashLoopBackOff", "last_exit": "OOMKilled",
                          "restarts": 2, "ready": False}
    oom = next(e for e in raw["events"] if e["type"] == "exit")
    assert (oom["source"], oom["timestamp"]) == ("kubelet", k.epoch_ms(OOM_EXIT["terminated"]["finishedAt"]))
    assert oom["request"]["exit_event"] == {"exit_code": 137, "oom_killed": True, "requested_stop": False}
    api.start(machine_id)  # a crash loop: the pod is replaced now, not after the back-off
    assert fake.deleted == ["p1"]
    raw = api.get_machine(machine_id)
    assert raw["state"] == "starting" and raw["events"][0]["type"] == "start"
    assert oom in raw["events"]  # kept by the API after its pod is gone, as Fly keeps a machine's history


# -- actions ----------------------------------------------------------------------------------------
def test_create_applies_namespace_service_files_and_deployment_in_one_list(fake: FakeKubectl,
                                                                            api: k.KubeAPI) -> None:
    raw = api.create_machine(lab_config("web"), "k3s", "web-k3s-01")
    assert [o["kind"] for o in fake.applied] == ["Namespace", "Service", "ConfigMap", "Deployment"]
    assert fake.applied[1]["metadata"]["name"] == "web"
    assert (raw["name"], raw["region"], raw["state"], raw["instance_id"]) == ("web-k3s-01", "k3s", "starting", "")
    assert len(raw["id"]) == 14 and int(raw["id"], 16) >= 0
    assert raw["config"] == lab_config("web") and [e["type"] for e in raw["events"]] == ["launch"]


def test_start_scales_a_stopped_machine_up_and_refuses_a_running_one(fake: FakeKubectl, api: k.KubeAPI) -> None:
    created = api.create_machine(lab_config("web", standby=True), "k3s", "standby-k3s-01", skip_launch=True)
    machine_id = created["id"]
    assert fake.deployments[machine_id]["spec"]["replicas"] == 0 and created["state"] == "stopped"
    assert [(e["type"], e["source"]) for e in created["events"]] == [("update", "flyd"), ("launch", "user")]
    api.start(machine_id)
    assert fake.deployments[machine_id]["spec"]["replicas"] == 1
    assert api.get_machine(machine_id)["state"] == "starting"
    add_pod(fake, machine_id, "p1", RUNNING, ready=True)
    with pytest.raises(FlyError, match=r"/start: HTTP 412 machine not in stopped state \(it is started\)"):
        api.start(machine_id)


def test_stop_scales_to_zero_and_a_second_stop_is_refused(fake: FakeKubectl, api: k.KubeAPI) -> None:
    machine_id = api.create_machine(lab_config(), "k3s", "api-k3s-01")["id"]
    add_pod(fake, machine_id, "p1", RUNNING, ready=True)
    api.stop(machine_id)
    assert fake.deployments[machine_id]["spec"]["replicas"] == 0
    assert api.get_machine(machine_id)["state"] == "stopping"  # the pod is still going
    fake.pods.clear()
    raw = api.get_machine(machine_id)
    assert raw["state"] == "stopped" and raw["checks"][0]["status"] == "warning"
    assert [(e["type"], e["status"], e["source"]) for e in raw["events"][:2]] == [
        ("exit", "stopped", "user"), ("stop", "stopping", "user")]
    assert raw["events"][0]["request"]["exit_event"] == {"exit_code": 130, "oom_killed": False, "requested_stop": True}
    with pytest.raises(FlyError, match=r"/stop: HTTP 412 machine not in started state"):
        api.stop(machine_id)


def test_restart_replaces_the_pod_of_a_started_machine_only(fake: FakeKubectl, api: k.KubeAPI) -> None:
    machine_id = api.create_machine(lab_config(), "k3s", "api-k3s-01")["id"]
    with pytest.raises(FlyError, match=r"/restart: HTTP 412 machine not in started state \(it is starting\)"):
        api.restart(machine_id)
    add_pod(fake, machine_id, "p1", RUNNING, ready=False)
    api.restart(machine_id)
    assert fake.deleted == ["p1"]
    events = api.get_machine(machine_id)["events"]
    assert [(e["type"], e["source"]) for e in events[:2]] == [("exit", "user"), ("restart", "user")]
    assert events[0]["request"]["exit_event"]["requested_stop"] is True


def test_update_rolls_the_new_config_and_a_stopped_machine_stays_stopped(fake: FakeKubectl, api: k.KubeAPI) -> None:
    machine_id = api.create_machine(lab_config(), "k3s", "api-k3s-01")["id"]
    add_pod(fake, machine_id, "p1", RUNNING, ready=True)
    mark = fake.deployments[machine_id]["spec"]["template"]["metadata"]["annotations"][k.ROLLOUT]
    bigger = {**lab_config(), "guest": {**lab_config()["guest"], "memory_mb": 512}}
    raw = api.update_machine(machine_id, bigger)
    template = fake.deployments[machine_id]["spec"]["template"]
    assert template["metadata"]["annotations"][k.ROLLOUT] != mark
    assert template["spec"]["containers"][0]["resources"]["limits"]["memory"] == "512Mi"
    assert (raw["state"], raw["name"], raw["config"]["guest"]["memory_mb"]) == ("replacing", "api-k3s-01", 512)
    assert [e["type"] for e in raw["events"]] == ["launch"]  # the list starts over, as on Fly
    api.stop(machine_id)
    fake.pods.clear()
    raw = api.update_machine(machine_id, lab_config())
    assert fake.deployments[machine_id]["spec"]["replicas"] == 0 and raw["state"] == "stopped"
    assert [(e["type"], e["source"]) for e in raw["events"]] == [("update", "flyd"), ("launch", "user")]


def test_destroy_deletes_the_deployment(fake: FakeKubectl, api: k.KubeAPI) -> None:
    machine_id = api.create_machine(lab_config(), "k3s", "api-k3s-01")["id"]
    api.destroy(machine_id)
    assert fake.deployments == {} and api.list_machines() == []


def test_an_unknown_machine_is_404(api: k.KubeAPI) -> None:
    calls = (lambda: api.get_machine("nope"), lambda: api.start("nope"), lambda: api.stop("nope"),
             lambda: api.restart("nope"), lambda: api.destroy("nope"), lambda: api.update_machine("nope", {}),
             lambda: api.logs("nope"), lambda: api.exec("nope", ["true"]))
    for call in calls:
        with pytest.raises(FlyError, match="nope.*: HTTP 404 machine not found"):
            call()
    assert api.wait("nope", "started", timeout_s=1) is False


def test_wait_matches_the_state_and_the_instance(fake: FakeKubectl, api: k.KubeAPI) -> None:
    machine_id = api.create_machine(lab_config(), "k3s", "api-k3s-01")["id"]
    add_pod(fake, machine_id, "p1", RUNNING, ready=True)
    assert api.wait(machine_id, "started", timeout_s=5)
    assert api.wait(machine_id, "started", timeout_s=5, instance_id="uid-p1")
    assert not api.wait(machine_id, "started", timeout_s=1, instance_id="uid-other")


def test_exec_runs_in_the_service_container_of_a_started_machine(fake: FakeKubectl, api: k.KubeAPI) -> None:
    machine_id = api.create_machine(lab_config(), "k3s", "api-k3s-01")["id"]
    with pytest.raises(FlyError, match=r"/exec: HTTP 412 machine not in started state \(it is starting\)"):
        api.exec(machine_id, ["true"])
    add_pod(fake, machine_id, "p1", RUNNING)
    fake.exec_result = (1, "", "kill: no such process\n")
    result = api.exec(machine_id, ["sh", "-c", "kill -STOP 1"], timeout_s=5)
    assert result == {"stdout": "", "stderr": "kill: no such process\n", "exit_code": 1}
    assert fake.calls[-1] == ["exec", "p1", "-c", "service", "--", "sh", "-c", "kill -STOP 1"]
    assert fake.timeouts[-1] == 15  # its own timeout plus room for kubectl


def test_logs_read_the_crashed_container_too_and_come_back_as_fly_entries(fake: FakeKubectl,
                                                                          api: k.KubeAPI) -> None:
    crashing = api.create_machine(lab_config(), "k3s", "api-k3s-01")["id"]
    running = api.create_machine(lab_config("web"), "k3s", "web-k3s-01")["id"]
    add_pod(fake, crashing, "p1", CRASH, last=OOM_EXIT, restarts=1)
    add_pod(fake, running, "p2", RUNNING, ready=True)
    fake.logs[("p1", True)] = ("2026-01-01T10:00:01.123456789Z INFO api v1: listening on :8080\n"
                               "2026-01-01T10:00:03Z ERROR cache: cannot allocate memory\nnot a log line\n")
    fake.logs[("p2", False)] = "2026-01-01T10:00:02.5Z INFO web v1: listening on :8080\r\n"
    entries = api.logs()
    assert [e["timestamp"] for e in entries] == [
        "2026-01-01T10:00:01.123Z", "2026-01-01T10:00:02.500Z", "2026-01-01T10:00:03.000Z"]
    assert entries[0] == {"timestamp": "2026-01-01T10:00:01.123Z", "message": "INFO api v1: listening on :8080",
                          "level": "info", "instance": crashing, "region": "k3s"}
    assert entries[1]["message"] == "INFO web v1: listening on :8080"
    assert [e["instance"] for e in api.logs(crashing)] == [crashing, crashing]
    reads = [call for call in fake.calls if call[0] == "logs"]
    assert ["logs", "p1", "-c", "service", "--timestamps", "--tail=100", "--previous"] in reads
    assert not any(call[1] == "p1" and "--previous" not in call for call in reads)  # waiting: no output yet


@pytest.mark.parametrize(("line", "expected"), [
    ("2026-12-18T16:17:17.217353226+01:00 INFO  api v1: up", ("2026-12-18T15:17:17.217Z", "INFO  api v1: up")),
    ("2026-12-18T23:59:59.9-05:30 x", ("2026-12-19T05:29:59.900Z", "x")),
    ("2026-12-18T15:17:17Z", ("2026-12-18T15:17:17.000Z", "")),
    ("2026-13-45T15:17:17Z broken date", None),
    ("INFO no timestamp", None),
])
def test_log_lines_carry_the_nodes_offset_and_become_utc(line: str, expected: tuple[str, str] | None) -> None:
    entry = k.log_entry(line, "m1", "k3s")
    assert (entry["timestamp"], entry["message"]) == expected if expected else entry is None


# -- kubectl and the environment -------------------------------------------------------------------
def test_other_kubectl_failures_carry_their_cause() -> None:
    api = k.KubeAPI(app=NS, runner=lambda command, stdin, timeout: (
        1, "", "error: You must be logged in to the server (Unauthorized)\n"))
    with pytest.raises(FlyError, match=r"kubectl get: kubectl exit 1: error: You must be logged in"):
        api.list_machines()


def test_the_kubeconfig_given_is_passed_before_the_namespace() -> None:
    seen: list[list[str]] = []
    api = k.KubeAPI(app=NS, kubectl="/opt/kubectl", kubeconfig="/tmp/k3s.yaml",
                    runner=lambda command, stdin, timeout: (seen.append(list(command)), (0, '{"items": []}', ""))[1])
    assert api.list_machines() == []
    assert seen[0][:5] == ["/opt/kubectl", "--kubeconfig", "/tmp/k3s.yaml", "-n", NS]


def test_run_kubectl_runs_the_command_and_reports_timeouts(tmp_path: Path) -> None:
    assert k.run_kubectl([sys.executable, "-c", "import sys; print('x'); sys.exit(3)"], None, 10) == (3, "x\n", "")
    code, _, err = k.run_kubectl([sys.executable, "-c", "import time; time.sleep(5)"], None, 0.3)
    assert code == 124 and "timed out" in err
    with pytest.raises(FlyError, match="kubectl could not run"):
        k.run_kubectl([str(tmp_path / "no-kubectl")], None, 1)


def test_from_environment_reads_the_namespace_and_kubectl(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("K8S_LAB_NAMESPACE", raising=False)
    monkeypatch.delenv("KUBECTL", raising=False)
    assert (k.from_environment().app, k.from_environment().kubectl) == ("swarm-lab", "kubectl")
    monkeypatch.setenv("K8S_LAB_NAMESPACE", "lab-2")
    monkeypatch.setenv("KUBECTL", "/opt/bin/kubectl")
    api = k.from_environment()
    assert (api.app, api.kubectl, api.kubeconfig) == ("lab-2", "/opt/bin/kubectl", None)
    monkeypatch.setenv("K8S_LAB_NAMESPACE", "Not_A_Namespace")
    with pytest.raises(FlyError, match="not a Kubernetes namespace name"):
        k.from_environment()


# -- the CLI ------------------------------------------------------------------------------------------
def test_cli_k8s_backend_keeps_its_own_state_and_size(monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
                                                       capsys: pytest.CaptureFixture[str]) -> None:
    def no_fly() -> SimFly:
        raise AssertionError("the Fly API was used")

    sim = SimFly(app=NS, flap_s=0)
    monkeypatch.setattr(cli, "kube_from_environment", lambda: sim)
    monkeypatch.setattr(cli, "from_environment", no_fly)
    monkeypatch.setattr(cli, "STATE", tmp_path / "lab.json")
    monkeypatch.setattr(cli, "STATE_K8S", tmp_path / "lab-k8s.json")
    monkeypatch.delenv("LAB_BACKEND", raising=False)
    assert cli.main(["--backend", "k8s", "provision", "--web", "11", "--api", "2"]) == 2
    assert "at most 12" in capsys.readouterr().err
    assert cli.main(["--backend", "k8s", "provision", "--web", "2", "--standby", "1"]) == 0
    assert (tmp_path / "lab-k8s.json").exists() and not (tmp_path / "lab.json").exists()
    assert {m.region for m in load(tmp_path / "lab-k8s.json").machines} == {"k3s"}
    monkeypatch.setenv("LAB_BACKEND", "k8s")
    capsys.readouterr()
    assert cli.main(["status"]) == 0 and capsys.readouterr().out.startswith(f"app {NS}\n")
    assert cli.main(["--backend", "nope", "status"]) == 2


def test_cli_refuses_a_state_of_another_app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
                                            capsys: pytest.CaptureFixture[str]) -> None:
    fly_state = tmp_path / "lab.json"
    save(LabState(app="swarm-lab-fly", machines=(), releases=()), fly_state)
    monkeypatch.setattr(cli, "kube_from_environment", lambda: SimFly(app=NS, flap_s=0))
    for command in ("status", "reset", "teardown"):
        assert cli.main(["--backend", "k8s", "--state", str(fly_state), command]) == 2
        assert "is the lab of app swarm-lab-fly" in capsys.readouterr().err
    assert load(fly_state).app == "swarm-lab-fly"


def test_status_names_kubernetes_for_machines_it_cannot_find(api: k.KubeAPI) -> None:
    lab = LabState(app=NS, machines=(LabMachine(id="gone", name="api-k3s-01", group="api", region="k3s",
                                                owner=TEAM, standby=False),), releases=())
    assert cli.status_text(api, lab).endswith("missing in Kubernetes: api-k3s-01")
