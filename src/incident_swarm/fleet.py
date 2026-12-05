"""Deterministic simulated fleet and host helpers (SPEC "fleet.py")."""

from __future__ import annotations

import random
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Sequence

from .model import Disk, Fleet, Host, LogLine, Machine, Process

REGIONS: tuple[str, ...] = ("fra", "ams", "ord", "iad", "syd", "sin", "gru", "nrt")

GIB = 1024**3
ROOT_SIZE = 100 * GIB
DATA_SIZE = 500 * GIB
ROOT_INODES = 6_553_600
DATA_INODES = 32_768_000

ROOT_USED_RANGE = (0.30, 0.60)
ROOT_INODE_RANGE = (0.05, 0.20)
DATA_USED_RANGE = (0.20, 0.60)
DATA_INODE_RANGE = (0.05, 0.30)
CERT_DAYS_RANGE = (30, 300)
LOG_LINES_RANGE = (5, 15)

INODES_FULL_RATIO = 0.99
DISK_FULL_RATIO = 0.95

APP_POOL = 400
MACHINES_PER_WORKER = (4, 12)
STOPPED_SHARE = 0.15
HEARTBEAT_RANGE = (1, 15)
STATE_LAG_RANGE = (0, 5)
HANDSHAKE_RANGE = (5, 120)
IMAGE_CACHE_RANGE = (0.05, 0.20)
AGENT_STALE_S = 60
STATE_LAG_S = 30
WG_STALE_S = 180

PROCESS_NAMES = ("app", "proxy", "logshipper", "node_exporter")
SERVICE_NAMES = ("app", "proxy", "logshipper")

EDGE_EVERY = 10
BASE_TIME = datetime(2026, 12, 2, 21, 14, 5)

_HARMLESS_LOGS: tuple[tuple[str, str], ...] = (
    ("syslog", "systemd[1]: Started daily apt upgrade."),
    ("syslog", "cron[{pid}]: job nightly-backup finished in {n}s"),
    ("syslog", "warning: disk usage {pct}% on /data"),
    ("syslog", "systemd[1]: logrotate.service: Succeeded."),
    ("app", "GET /health 200 {ms}ms"),
    ("app", "warning: slow query took {ms} ms"),
    ("app", "cache warm complete: {n} entries"),
    ("app", "scheduled compaction finished"),
    ("kernel", "TCP: request_sock_TCP: Possible SYN flooding on port 443. Sending cookies."),
    ("proxy", "GET /static/app.js 200 {ms}ms"),
    ("proxy", "upstream app healthy: 4/4 backends"),
    ("deploy", "no configuration changes to apply"),
)


def build_fleet(n_hosts: int, seed: int) -> Fleet:
    rng = random.Random(seed)
    volume_hosts = _volume_host_indexes(n_hosts, rng)
    hosts = tuple(_build_host(index, rng, volume_hosts) for index in range(n_hosts))
    platform_rng = random.Random(f"{seed}|platform")
    hosts = tuple(
        _with_platform(host, index, platform_rng) for index, host in enumerate(hosts)
    )
    return Fleet(hosts=hosts)


def _with_platform(host: Host, index: int, rng: random.Random) -> Host:
    """Add the platform-layer fields; draws in the order fixed by SPEC_PLATFORM.md."""
    machines = _build_machines(host, index, rng)
    heartbeat = rng.randint(*HEARTBEAT_RANGE)
    lag = rng.randint(*STATE_LAG_RANGE)
    peers = _build_peers(host.region, rng)
    cache = int(ROOT_SIZE * rng.uniform(*IMAGE_CACHE_RANGE))
    return replace(
        host,
        machines=machines,
        agent_heartbeat_s=heartbeat,
        state_lag_s=lag,
        wg_peers=peers,
        image_cache_bytes=cache,
    )


def _build_machines(host: Host, index: int, rng: random.Random) -> tuple[Machine, ...]:
    if host.role == "edge":
        return ()
    count = rng.randint(*MACHINES_PER_WORKER)
    volume = next((disk.volume for disk in host.disks if disk.volume is not None), None)
    machines: list[Machine] = []
    for position in range(count):
        app = f"app-{rng.randrange(APP_POOL):04d}"
        state = "stopped" if rng.random() < STOPPED_SHARE else "started"
        machines.append(
            Machine(
                id=f"m-{index:04d}-{position:02d}",
                app=app,
                state=state,
                volume=volume if position == 0 else None,
            )
        )
    return tuple(machines)


def _build_peers(region: str, rng: random.Random) -> tuple[tuple[str, int], ...]:
    next_region = REGIONS[(REGIONS.index(region) + 1) % len(REGIONS)]
    names = (f"gw-{region}-1", f"gw-{region}-2", f"gw-{next_region}-1")
    peers = tuple((name, rng.randint(*HANDSHAKE_RANGE)) for name in names)
    return tuple(sorted(peers, key=lambda item: item[0]))


def _volume_host_indexes(n_hosts: int, rng: random.Random) -> set[int]:
    workers = [index for index in range(n_hosts) if index % EDGE_EVERY != 0]
    return set(rng.sample(workers, len(workers) // 2))


def _build_host(index: int, rng: random.Random, volume_hosts: set[int]) -> Host:
    name = f"host-{index:03d}"
    disks = [
        _make_disk("/", ROOT_SIZE, ROOT_INODES, ROOT_USED_RANGE, ROOT_INODE_RANGE, rng),
        _make_disk("/data", DATA_SIZE, DATA_INODES, DATA_USED_RANGE, DATA_INODE_RANGE, rng),
    ]
    if index in volume_hosts:
        volume = f"vol_{index:06x}"
        disks.append(
            _make_disk(
                f"/vol/{volume}",
                DATA_SIZE,
                DATA_INODES,
                DATA_USED_RANGE,
                DATA_INODE_RANGE,
                rng,
                volume=volume,
            )
        )
    pids = rng.sample(range(400, 60_000), len(PROCESS_NAMES))
    return Host(
        name=name,
        region=REGIONS[index % len(REGIONS)],
        role="edge" if index % EDGE_EVERY == 0 else "worker",
        disks=tuple(disks),
        processes=tuple(Process(pid=pid, name=name_) for pid, name_ in zip(pids, PROCESS_NAMES)),
        services=tuple((service, "running") for service in SERVICE_NAMES),
        mtu=1500,
        path_mtu=1500,
        config_version="v41",
        previous_config_version="v40",
        cert_days_left=rng.randint(*CERT_DAYS_RANGE),
        logs=_build_logs(name, rng),
    )


def _make_disk(
    mount: str,
    size_bytes: int,
    inodes_total: int,
    used_range: tuple[float, float],
    inode_range: tuple[float, float],
    rng: random.Random,
    volume: str | None = None,
    errors: int = 0,
) -> Disk:
    return Disk(
        mount=mount,
        size_bytes=size_bytes,
        used_bytes=int(size_bytes * rng.uniform(*used_range)),
        inodes_total=inodes_total,
        inodes_used=int(inodes_total * rng.uniform(*inode_range)),
        errors=errors,
        volume=volume,
    )


def _build_logs(name: str, rng: random.Random) -> tuple[LogLine, ...]:
    count = rng.randint(*LOG_LINES_RANGE)
    entries: list[tuple[int, str, str]] = []
    for _ in range(count):
        source, template = _HARMLESS_LOGS[rng.randrange(len(_HARMLESS_LOGS))]
        text = template.format(
            pid=rng.randint(100, 9999),
            n=rng.randint(1, 999),
            pct=rng.randint(10, 79),
            ms=rng.randint(1, 400),
        )
        entries.append((rng.randint(0, 59), source, text))
    entries.sort(key=lambda entry: entry[0], reverse=True)
    counters: dict[str, int] = {}
    lines: list[LogLine] = []
    for offset, source, text in entries:
        lineno = counters.get(source, 0) + 1
        counters[source] = lineno
        lines.append(LogLine(host=name, source=source, lineno=lineno, ts=_format_ts(offset), text=text))
    return tuple(lines)


def _format_ts(minutes_ago: int) -> str:
    moment = BASE_TIME - timedelta(minutes=minutes_ago)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def append_logs(host: Host, entries: Sequence[tuple[str, str, str]]) -> Host:
    """Return a copy of ``host`` with ``(source, ts, text)`` lines appended."""
    next_lineno: dict[str, int] = {}
    for line in host.logs:
        next_lineno[line.source] = max(next_lineno.get(line.source, 0), line.lineno)
    added: list[LogLine] = []
    for source, ts, text in entries:
        lineno = next_lineno.get(source, 0) + 1
        next_lineno[source] = lineno
        added.append(LogLine(host=host.name, source=source, lineno=lineno, ts=ts, text=text))
    return replace(host, logs=host.logs + tuple(added))


def replace_disk(host: Host, mount: str, **changes: object) -> Host:
    disks: list[Disk] = []
    found = False
    for disk in host.disks:
        if disk.mount == mount:
            disks.append(replace(disk, **changes))
            found = True
        else:
            disks.append(disk)
    if not found:
        raise KeyError(f"unknown mount {mount!r} on {host.name}")
    return replace(host, disks=tuple(disks))


def set_service(host: Host, name: str, status: str) -> Host:
    if not any(service == name for service, _ in host.services):
        raise KeyError(f"unknown service {name!r} on {host.name}")
    services = tuple((service, status if service == name else state) for service, state in host.services)
    return replace(host, services=services)


def set_wg_peer(host: Host, peer: str, age_s: int) -> Host:
    """A copy of ``host`` with the handshake age of ``peer`` set; added when missing; sorted by name."""
    ages = dict(host.wg_peers)
    ages[peer] = age_s
    return replace(host, wg_peers=tuple(sorted(ages.items(), key=lambda item: item[0])))


def replace_process(host: Host, pid: int, **changes: object) -> Host:
    processes: list[Process] = []
    found = False
    for process in host.processes:
        if process.pid == pid:
            processes.append(replace(process, **changes))
            found = True
        else:
            processes.append(process)
    if not found:
        raise KeyError(f"unknown pid {pid} on {host.name}")
    return replace(host, processes=tuple(processes))


def host_health(fleet: Fleet, name: str) -> tuple[str, ...]:
    """Sorted list of structural problems for one host (empty when healthy)."""
    host = fleet.host(name)
    problems: list[str] = []
    for disk in host.disks:
        if disk.inodes_used / disk.inodes_total >= INODES_FULL_RATIO:
            problems.append(f"inodes_full:{disk.mount}")
        if disk.used_bytes / disk.size_bytes >= DISK_FULL_RATIO:
            problems.append(f"disk_full:{disk.mount}")
        if disk.errors > 0 and disk.volume is not None:
            problems.append(f"fs_errors:{disk.volume}")
    if host.mtu > host.path_mtu:
        problems.append("mtu_mismatch")
    for service, status in host.services:
        if status != "running":
            problems.append(f"service_down:{service}")
    if host.cert_days_left < 0:
        problems.append("cert_expired")
    if host.config_version in fleet.bad_config_versions:
        problems.append("bad_config")
    if host.agent_heartbeat_s > AGENT_STALE_S:
        problems.append("agent_stale")
    if host.state_lag_s > STATE_LAG_S:
        problems.append("state_lag")
    for peer, age_s in host.wg_peers:
        if age_s > WG_STALE_S:
            problems.append(f"wg_peer_stale:{peer}")
    if host.hw_errors > 0 and host.placement:
        problems.append("hw_fault")
    return tuple(sorted(problems))
