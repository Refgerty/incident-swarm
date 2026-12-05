"""Fault injection and symptom-only ticket synthesis (SPEC "faults.py")."""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import replace
from typing import Sequence

from .fleet import GIB, DATA_INODES, DATA_SIZE, append_logs, replace_disk, replace_process, set_service
from .fault_noise import with_noise
from .model import Disk, Fleet, GroundTruth, Host, Process, Ticket
from .platform_faults import PLATFORM_SYMPTOMS, PLATFORM_TRANSFORMS

FAULT_KINDS = (
    "inode_exhaustion",
    "deleted_open_file",
    "mtu_mismatch",
    "crashed_service",
    "bad_config_deploy",
    "cert_expired",
    "customer_volume_errors",
    "image_cache_full",
    "host_agent_wedged",
    "state_lag",
    "wireguard_peer_stale",
    "host_hardware_fault",
)

FAULT_ACTION = {
    "inode_exhaustion": "grow_volume",
    "deleted_open_file": "truncate_deleted_file",
    "mtu_mismatch": "set_mtu",
    "crashed_service": "restart_service",
    "bad_config_deploy": "rollback_config",
    "cert_expired": "renew_cert",
    "customer_volume_errors": "restore_customer_volume",
    "image_cache_full": "reclaim_images",
    "host_agent_wedged": "restart_host_agent",
    "state_lag": "resync_state",
    "wireguard_peer_stale": "reset_wireguard_peer",
    "host_hardware_fault": "drain_host",
}

_MTU_AFTER_FAULT = 1420
_VOLUME_ERRORS = 3
_BAD_CONFIG_VERSION = "v42"
_DELETED_JOURNAL = "/var/log/journal/system@0001.journal (deleted)"

_SYMPTOMS: dict[str, tuple[str, ...]] = {
    "inode_exhaustion": (
        'Writes to /data fail with "no space left on device" although the disk reports free space.',
        'Applications cannot create files on /data; every write returns "no space left on device".',
    ),
    "deleted_open_file": (
        "The root filesystem is almost full and application writes are failing.",
        "Disk usage on the root filesystem is near capacity; writes are rejected.",
    ),
    "mtu_mismatch": (
        "Large downloads through the proxy time out while small health checks succeed.",
        "Proxy requests for large objects hang and eventually time out.",
    ),
    "crashed_service": (
        "The app service stopped responding; clients get 502 bad gateway errors.",
        "The app is down and the proxy reports no healthy upstream.",
    ),
    "bad_config_deploy": (
        "The app began failing right after a configuration deploy.",
        "Requests to the app started failing shortly after a deploy.",
    ),
    "cert_expired": (
        "Clients report TLS certificate verification failures.",
        "TLS handshakes fail because the certificate is not accepted.",
    ),
    "customer_volume_errors": (
        "Filesystem errors appear on a customer data disk and some reads fail.",
        "A customer data disk reports filesystem errors during reads.",
    ),
    **PLATFORM_SYMPTOMS,
}


def inject(
    fleet: Fleet,
    kind: str,
    hosts: Sequence[str],
    rng: random.Random,
    now: str,
) -> tuple[Fleet, GroundTruth]:
    """Return a new fleet with ``kind`` injected into ``hosts`` plus its ground truth."""
    transform = _TRANSFORMS.get(kind)
    if transform is None:
        raise ValueError(f"unknown fault kind: {kind!r}")
    affected = tuple(hosts)
    for name in affected:
        fleet.host(name)
    affected_set = set(affected)
    updated = tuple(
        transform(host, rng, now) if host.name in affected_set else host for host in fleet.hosts
    )
    bad_versions = fleet.bad_config_versions
    if kind == "bad_config_deploy":
        bad_versions = bad_versions | {_BAD_CONFIG_VERSION}
    new_fleet = Fleet(hosts=updated, bad_config_versions=bad_versions)
    return new_fleet, GroundTruth(kind=kind, hosts=affected, action=FAULT_ACTION[kind])


def make_ticket(ticket_id: str, truth: GroundTruth, fleet: Fleet, rng: random.Random) -> Ticket:
    """Build a ticket whose text only describes symptoms, never the cause or the fix."""
    if not truth.hosts:
        raise ValueError("ground truth has no hosts")
    symptoms = _SYMPTOMS.get(truth.kind)
    if symptoms is None:
        raise ValueError(f"unknown fault kind: {truth.kind!r}")
    symptom = rng.choice(symptoms)
    if len(truth.hosts) > 3:
        region = _most_common_region(fleet, truth.hosts)
        title = f"Elevated errors in {region}: {len(truth.hosts)} hosts"
        description = f"{symptom} The same pattern appears on {len(truth.hosts)} hosts in {region}."
        return Ticket(
            id=ticket_id,
            title=title,
            description=description,
            hint_hosts=truth.hosts[:2],
            region=region,
        )
    if len(truth.hosts) == 1:
        title = f"Degraded host {truth.hosts[0]}"
    else:
        title = f"Degraded hosts: {', '.join(truth.hosts)}"
    description = f"{symptom} Observed on: {', '.join(truth.hosts)}."
    return Ticket(id=ticket_id, title=title, description=description, hint_hosts=truth.hosts)


def _most_common_region(fleet: Fleet, hosts: Sequence[str]) -> str:
    counts = Counter(fleet.host(name).region for name in hosts)
    return counts.most_common(1)[0][0]


def _disk(host: Host, mount: str) -> Disk:
    for disk in host.disks:
        if disk.mount == mount:
            return disk
    raise KeyError(f"host {host.name} has no mount {mount!r}")


def _process(host: Host, name: str) -> Process:
    for process in host.processes:
        if process.name == name:
            return process
    raise KeyError(f"host {host.name} has no process {name!r}")


def _inode_exhaustion(host: Host, rng: random.Random, now: str) -> Host:
    data = _disk(host, "/data")
    host = replace_disk(
        host,
        "/data",
        inodes_used=data.inodes_total,
        used_bytes=int(data.size_bytes * rng.uniform(0.36, 0.44)),
    )
    obj = rng.randint(1000, 99_999)
    entries = [("app", now, f"write /data/cache/obj-{obj}: no space left on device")]
    if rng.random() < 0.5:
        entries.append(("app", now, f"cannot create /data/cache/obj-{obj + 1}: no space left on device"))
    return append_logs(host, with_noise(rng, now, entries))


def _deleted_open_file(host: Host, rng: random.Random, now: str) -> Host:
    root = _disk(host, "/")
    ratio = rng.uniform(0.98, 0.99)
    host = replace_disk(host, "/", used_bytes=int(root.size_bytes * ratio))
    shipper = _process(host, "logshipper")
    host = replace_process(
        host,
        shipper.pid,
        deleted_open_bytes=rng.randint(30, 48) * GIB,
        deleted_path=_DELETED_JOURNAL,
    )
    entries = [
        ("app", now, "write /var/lib/app/state.db: no space left on device"),
        ("syslog", now, f"journald: disk usage of / at {int(round(ratio * 100))}%"),
    ]
    return append_logs(host, with_noise(rng, now, entries))


def _mtu_mismatch(host: Host, rng: random.Random, now: str) -> Host:
    host = replace(host, path_mtu=_MTU_AFTER_FAULT)
    payload = rng.choice(("archive.tar.gz", "model.bin", "bundle.zip"))
    entries = [
        ("proxy", now, f"upstream timeout: GET /download/{payload} (response 1.8 MB)"),
        ("proxy", now, "GET /health 200 2ms"),
    ]
    if rng.random() < 0.5:
        entries.append(
            ("proxy", now, f"upstream timeout: GET /download/{payload}?mirror=1 (response 1.8 MB)")
        )
    return append_logs(host, with_noise(rng, now, entries))


def _crashed_service(host: Host, rng: random.Random, now: str) -> Host:
    host = set_service(host, "app", "exited")
    app = _process(host, "app")
    entries = [
        ("kernel", now, f"Out of memory: Killed process {app.pid} (app)"),
        ("syslog", now, "app.service: Main process exited, code=killed, status=9/KILL"),
        ("proxy", now, "502 bad gateway: no healthy upstream for app"),
    ]
    return append_logs(host, with_noise(rng, now, entries))


def _bad_config_deploy(host: Host, rng: random.Random, now: str) -> Host:
    previous = host.config_version
    host = replace(host, previous_config_version=previous, config_version=_BAD_CONFIG_VERSION)
    entries = [
        ("deploy", now, f"config {_BAD_CONFIG_VERSION} applied (previous {previous})"),
        ("app", now, 'config error: unknown upstream pool "primary"'),
    ]
    if rng.random() < 0.5:
        entries.append(("app", now, 'config reload failed: unknown upstream pool "primary"'))
    return append_logs(host, with_noise(rng, now, entries))


def _cert_expired(host: Host, rng: random.Random, now: str) -> Host:
    host = replace(host, cert_days_left=-1)
    entries = [
        ("proxy", now, "tls: failed to verify certificate: x509: certificate has expired or is not yet valid")
    ]
    return append_logs(host, with_noise(rng, now, entries))


def _customer_volume_errors(host: Host, rng: random.Random, now: str) -> Host:
    volume_disk = next((disk for disk in host.disks if disk.volume is not None), None)
    if volume_disk is None:
        volume = f"vol_{rng.getrandbits(24):06x}"
        volume_disk = Disk(
            mount=f"/vol/{volume}",
            size_bytes=DATA_SIZE,
            used_bytes=int(DATA_SIZE * rng.uniform(0.20, 0.60)),
            inodes_total=DATA_INODES,
            inodes_used=int(DATA_INODES * rng.uniform(0.05, 0.30)),
            errors=_VOLUME_ERRORS,
            volume=volume,
        )
        host = replace(host, disks=host.disks + (volume_disk,))
    else:
        volume = str(volume_disk.volume)
        host = replace_disk(host, volume_disk.mount, errors=_VOLUME_ERRORS)
    entries = [
        (
            "kernel",
            now,
            "EXT4-fs error (device vdb): ext4_lookup:1855: "
            f"inode #{rng.randint(200_000, 300_000)}: comm app: deleted inode referenced",
        ),
        ("kernel", now, f"vdb holds volume {volume} mounted at /vol/{volume}"),
    ]
    return append_logs(host, with_noise(rng, now, entries))


_TRANSFORMS = {
    "inode_exhaustion": _inode_exhaustion,
    "deleted_open_file": _deleted_open_file,
    "mtu_mismatch": _mtu_mismatch,
    "crashed_service": _crashed_service,
    "bad_config_deploy": _bad_config_deploy,
    "cert_expired": _cert_expired,
    "customer_volume_errors": _customer_volume_errors,
    **PLATFORM_TRANSFORMS,
}
