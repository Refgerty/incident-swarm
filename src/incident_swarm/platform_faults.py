"""Platform fault transforms and their symptom-only descriptions (SPEC_PLATFORM.md section 3)."""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import replace

from .fault_noise import with_noise
from .fleet import append_logs, replace_disk, set_wg_peer
from .model import Disk, Host

IMAGE_CACHE_FAULT_RANGE = (0.62, 0.70)
ROOT_USED_FAULT_RANGE = (0.96, 0.99)
HEARTBEAT_FAULT_RANGE = (600, 1800)
STATE_LAG_FAULT_RANGE = (300, 900)
HANDSHAKE_FAULT_RANGE = (900, 3600)
HW_ERRORS_RANGE = (3, 12)

Transform = Callable[[Host, random.Random, str], Host]

PLATFORM_SYMPTOMS: dict[str, tuple[str, ...]] = {
    "image_cache_full": (
        "New machines on the host stay pending and image pulls fail.",
        "Machine creates fail during the image pull; the root filesystem is nearly full.",
    ),
    "host_agent_wedged": (
        "Machine start and stop requests to the host time out.",
        "Machines on the host do not react to API calls; the host looks stuck.",
    ),
    "state_lag": (
        "Requests to recently deployed apps fail with app not found.",
        "The proxy answers app not found for apps that exist.",
    ),
    "wireguard_peer_stale": (
        "Apps on the host cannot reach their databases over the private network.",
        "Private network connections from the host time out while public traffic works.",
    ),
    "host_hardware_fault": (
        "The host logs hardware errors and its machines are unstable.",
        "Machines on the host crash; the kernel reports machine check errors.",
    ),
}


def _root_disk(host: Host) -> Disk:
    for disk in host.disks:
        if disk.mount == "/":
            return disk
    raise KeyError(f"host {host.name} has no / filesystem")


def _image_cache_full(host: Host, rng: random.Random, now: str) -> Host:
    root = _root_disk(host)
    cache = int(root.size_bytes * rng.uniform(*IMAGE_CACHE_FAULT_RANGE))
    used = int(root.size_bytes * rng.uniform(*ROOT_USED_FAULT_RANGE))
    host = replace_disk(host, "/", used_bytes=used)
    host = replace(host, image_cache_bytes=cache)
    started = next((machine for machine in host.machines if machine.state == "started"), None)
    if started is None:
        app, mid = f"app-{rng.randrange(400):04d}", None
    else:
        app, mid = started.app, started.id
        host = replace(
            host,
            machines=tuple(
                replace(machine, state="pending") if machine.id == mid else machine
                for machine in host.machines
            ),
        )
    digest = f"{rng.getrandbits(48):012x}"
    entries = [
        (
            "agent",
            now,
            f"image pull failed for {app}: "
            f"write /var/lib/images/sha256-{digest}: no space left on device",
        )
    ]
    if mid is not None:
        entries.append(("agent", now, f"machine {mid} stuck in pending: image unpack failed"))
    return append_logs(host, with_noise(rng, now, entries))


def _host_agent_wedged(host: Host, rng: random.Random, now: str) -> Host:
    age = rng.randint(*HEARTBEAT_FAULT_RANGE)
    host = replace(host, agent_heartbeat_s=age)
    entries = [
        ("agent", now, f"error: heartbeat overdue, last sent {age}s ago; control loop blocked")
    ]
    if host.machines:
        entries.append(
            ("agent", now, f"machine {host.machines[0].id} start request timeout after 30s")
        )
    else:
        entries.append(("agent", now, "machine create request timeout after 30s"))
    return append_logs(host, with_noise(rng, now, entries))


def _state_lag(host: Host, rng: random.Random, now: str) -> Host:
    lag = rng.randint(*STATE_LAG_FAULT_RANGE)
    host = replace(host, state_lag_s=lag)
    app = host.machines[0].app if host.machines else f"app-{rng.randrange(400):04d}"
    entries = [
        ("state", now, f"state replica {lag}s behind the cluster; last applied change {lag}s ago"),
        ("proxy", now, f"routing error: app {app} not found in local state"),
    ]
    return append_logs(host, with_noise(rng, now, entries))


def _wireguard_peer_stale(host: Host, rng: random.Random, now: str) -> Host:
    peer = f"gw-{host.region}-1"
    age = rng.randint(*HANDSHAKE_FAULT_RANGE)
    host = set_wg_peer(host, peer, age)
    addr = f"fdaa:0:{rng.randrange(1, 0xFFFF):x}::2"
    entries = [
        ("wireguard", now, f"peer {peer}: handshake failed, last handshake {age}s ago"),
        ("app", now, f"dial tcp [{addr}]:5432: i/o timeout"),
    ]
    return append_logs(host, with_noise(rng, now, entries))


def _host_hardware_fault(host: Host, rng: random.Random, now: str) -> Host:
    errors = rng.randint(*HW_ERRORS_RANGE)
    host = replace(host, hw_errors=errors)
    cpu = rng.randrange(64)
    bank = rng.randrange(4, 24)
    status = rng.getrandbits(64)
    entries = [
        (
            "kernel",
            now,
            f"mce: [Hardware Error]: CPU {cpu}: Machine Check: 0 Bank {bank}: {status:016x}",
        ),
        ("kernel", now, f"mce: [Hardware Error]: {errors} machine check events logged"),
    ]
    return append_logs(host, with_noise(rng, now, entries))


PLATFORM_TRANSFORMS: dict[str, Transform] = {
    "image_cache_full": _image_cache_full,
    "host_agent_wedged": _host_agent_wedged,
    "state_lag": _state_lag,
    "wireguard_peer_stale": _wireguard_peer_stale,
    "host_hardware_fault": _host_hardware_fault,
}
