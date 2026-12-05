"""Tests for incident_swarm.fleet (SPEC "fleet.py")."""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import re
import time
from dataclasses import asdict

import pytest

from incident_swarm.fleet import (
    DATA_INODES,
    DATA_SIZE,
    REGIONS,
    ROOT_INODES,
    ROOT_SIZE,
    append_logs,
    build_fleet,
    host_health,
    replace_disk,
    replace_process,
    set_service,
)
from incident_swarm.model import Fleet, Host


def _max_lineno(host: Host, source: str) -> int:
    return max((line.lineno for line in host.logs if line.source == source), default=0)


def test_constants_follow_spec() -> None:
    assert REGIONS == ("fra", "ams", "ord", "iad", "syd", "sin", "gru", "nrt")
    assert ROOT_SIZE == 100 * 1024**3
    assert DATA_SIZE == 500 * 1024**3
    assert ROOT_INODES == 6_553_600
    assert DATA_INODES == 32_768_000


def test_build_fleet_is_deterministic() -> None:
    assert build_fleet(200, seed=7) == build_fleet(200, seed=7)
    assert build_fleet(200, seed=7) != build_fleet(200, seed=8)


def test_names_regions_and_roles() -> None:
    fleet = build_fleet(200, seed=7)
    assert fleet.names() == tuple(f"host-{i:03d}" for i in range(200))
    for index, host in enumerate(fleet.hosts):
        assert host.name == f"host-{index:03d}"
        assert host.region == REGIONS[index % len(REGIONS)]
        assert host.role == ("edge" if index % 10 == 0 else "worker")


def test_host_structure() -> None:
    host = build_fleet(40, seed=7).host("host-003")

    assert host.mtu == 1500
    assert host.path_mtu == 1500
    assert host.config_version == "v41"
    assert host.previous_config_version == "v40"
    assert 30 <= host.cert_days_left <= 300

    root = next(disk for disk in host.disks if disk.mount == "/")
    assert root.size_bytes == ROOT_SIZE
    assert 0.30 <= root.used_bytes / root.size_bytes <= 0.60
    assert root.inodes_total == ROOT_INODES
    assert 0.05 <= root.inodes_used / root.inodes_total <= 0.20

    data = next(disk for disk in host.disks if disk.mount == "/data")
    assert data.size_bytes == DATA_SIZE
    assert 0.20 <= data.used_bytes / data.size_bytes <= 0.60
    assert data.inodes_total == DATA_INODES
    assert 0.05 <= data.inodes_used / data.inodes_total <= 0.30

    assert [process.name for process in host.processes] == [
        "app",
        "proxy",
        "logshipper",
        "node_exporter",
    ]
    assert len({process.pid for process in host.processes}) == 4
    assert dict(host.services) == {"app": "running", "proxy": "running", "logshipper": "running"}
    assert 5 <= len(host.logs) <= 15


def test_logs_are_chronological_and_numbered_per_source() -> None:
    fleet = build_fleet(20, seed=11)
    for host in fleet.hosts:
        numbers_by_source: dict[str, list[int]] = {}
        for line in host.logs:
            numbers_by_source.setdefault(line.source, []).append(line.lineno)
        for numbers in numbers_by_source.values():
            assert numbers == list(range(1, len(numbers) + 1))
        timestamps = [line.ts for line in host.logs]
        assert timestamps == sorted(timestamps)
        for line in host.logs:
            assert line.host == host.name
            assert line.source in {"syslog", "app", "kernel", "proxy", "deploy"}
            assert re.fullmatch(r"2026-12-02T\d\d:\d\d:\d\dZ", line.ts)


def test_volume_disks_on_half_of_the_workers() -> None:
    fleet = build_fleet(200, seed=7)
    workers = [host for host in fleet.hosts if host.role == "worker"]
    with_volume = [host for host in fleet.hosts if any(d.volume is not None for d in host.disks)]

    assert len(with_volume) == len(workers) // 2
    assert all(host.role == "worker" for host in with_volume)
    for host in with_volume:
        volume_disks = [disk for disk in host.disks if disk.volume is not None]
        assert len(volume_disks) == 1
        disk = volume_disks[0]
        assert re.fullmatch(r"vol_[0-9a-f]{6}", disk.volume)
        assert disk.mount == f"/vol/{disk.volume}"


def test_fresh_fleet_is_healthy() -> None:
    fleet = build_fleet(200, seed=7)
    for name in fleet.names():
        assert host_health(fleet, name) == ()


def test_append_logs_continues_line_numbers() -> None:
    host = build_fleet(1, seed=7).host("host-000")
    app_max = _max_lineno(host, "app")
    syslog_max = _max_lineno(host, "syslog")
    entries = (
        ("app", "2026-12-02T21:15:00Z", "first appended"),
        ("app", "2026-12-02T21:15:01Z", "second appended"),
        ("syslog", "2026-12-02T21:15:02Z", "third appended"),
    )

    updated = append_logs(host, entries)

    assert updated is not host
    assert len(updated.logs) == len(host.logs) + 3
    appended = updated.logs[-3:]
    assert [line.lineno for line in appended] == [app_max + 1, app_max + 2, syslog_max + 1]
    assert [line.source for line in appended] == ["app", "app", "syslog"]
    assert appended[0].text == "first appended"
    assert appended[0].host == "host-000"
    assert appended[0].evidence_id == f"host-000/app#{app_max + 1}"
    assert 5 <= len(host.logs) <= 15  # original object untouched


def test_replace_disk_returns_new_host() -> None:
    host = build_fleet(1, seed=7).host("host-000")

    updated = replace_disk(host, "/", used_bytes=1_234)

    assert updated is not host
    assert next(disk for disk in updated.disks if disk.mount == "/").used_bytes == 1_234
    assert host != updated
    with pytest.raises(KeyError):
        replace_disk(host, "/nope", used_bytes=1)


def test_set_service_returns_new_host() -> None:
    host = build_fleet(1, seed=7).host("host-000")

    updated = set_service(host, "app", "exited")

    assert dict(updated.services)["app"] == "exited"
    assert dict(host.services)["app"] == "running"
    with pytest.raises(KeyError):
        set_service(host, "nope", "exited")


def test_replace_process_returns_new_host() -> None:
    host = build_fleet(1, seed=7).host("host-000")
    pid = next(process.pid for process in host.processes if process.name == "logshipper")

    updated = replace_process(host, pid, deleted_open_bytes=42, deleted_path="/x (deleted)")

    process = next(item for item in updated.processes if item.pid == pid)
    assert (process.deleted_open_bytes, process.deleted_path) == (42, "/x (deleted)")
    original = next(item for item in host.processes if item.pid == pid)
    assert original.deleted_open_bytes == 0
    with pytest.raises(KeyError):
        replace_process(host, 999_999, deleted_open_bytes=1)


def test_health_flags_inodes_full() -> None:
    fleet = build_fleet(1, seed=7)
    host = fleet.host("host-000")
    root = next(disk for disk in host.disks if disk.mount == "/")
    data = next(disk for disk in host.disks if disk.mount == "/data")

    with_root_full = Fleet(hosts=(replace_disk(host, "/", inodes_used=root.inodes_total),))
    with_data_full = Fleet(hosts=(replace_disk(host, "/data", inodes_used=data.inodes_total),))

    assert host_health(with_root_full, "host-000") == ("inodes_full:/",)
    assert host_health(with_data_full, "host-000") == ("inodes_full:/data",)


def test_health_flags_disk_full() -> None:
    fleet = build_fleet(1, seed=7)
    host = fleet.host("host-000")
    root = next(disk for disk in host.disks if disk.mount == "/")

    updated = Fleet(hosts=(replace_disk(host, "/", used_bytes=root.size_bytes * 95 // 100),))

    assert host_health(updated, "host-000") == ("disk_full:/",)


def test_health_flags_mtu_service_cert_config() -> None:
    base = build_fleet(1, seed=7).host("host-000")

    mismatched = dataclasses.replace(base, path_mtu=1400)
    assert host_health(Fleet(hosts=(mismatched,)), "host-000") == ("mtu_mismatch",)

    down = set_service(base, "app", "exited")
    assert host_health(Fleet(hosts=(down,)), "host-000") == ("service_down:app",)

    expired = dataclasses.replace(base, cert_days_left=-1)
    assert host_health(Fleet(hosts=(expired,)), "host-000") == ("cert_expired",)

    bad = Fleet(hosts=(base,), bad_config_versions=frozenset({"v41"}))
    assert host_health(bad, "host-000") == ("bad_config",)


def test_health_flags_volume_errors_only_on_volume_disks() -> None:
    fleet = build_fleet(40, seed=7)
    host = next(item for item in fleet.hosts if any(disk.volume is not None for disk in item.disks))
    volume = next(disk.volume for disk in host.disks if disk.volume is not None)

    updated = Fleet(hosts=(replace_disk(host, f"/vol/{volume}", errors=3),))

    assert host_health(updated, host.name) == (f"fs_errors:{volume}",)


def test_health_is_sorted() -> None:
    base = build_fleet(1, seed=7).host("host-000")
    root = next(disk for disk in base.disks if disk.mount == "/")

    host = dataclasses.replace(base, cert_days_left=-1)
    host = set_service(host, "app", "exited")
    host = replace_disk(host, "/", used_bytes=root.size_bytes)

    assert host_health(Fleet(hosts=(host,)), "host-000") == (
        "cert_expired",
        "disk_full:/",
        "service_down:app",
    )


def test_health_unknown_host_raises() -> None:
    fleet = build_fleet(1, seed=7)
    with pytest.raises(KeyError):
        host_health(fleet, "host-999")


def test_fleet_updates_on_large_fleets_reuse_one_name_index() -> None:
    # Lookups stay fast because the name index is built once and every with_host copy shares it,
    # instead of 5000 copies each indexing 20,000 names again. Checked directly: a wall-clock bound
    # near the real cost (about 1.5 s on a busy laptop) measures the machine as much as the code.
    fleet = build_fleet(20_000, seed=7)
    index = fleet._index()
    started = time.monotonic()

    for name in fleet.names()[-5000:]:
        fleet = fleet.with_host(dataclasses.replace(fleet.host(name), mtu=1400))

    assert fleet._positions is index
    assert fleet.host(fleet.names()[-1]).mtu == 1400
    assert time.monotonic() - started < 10  # a guard against blow-ups only


def test_fleet_index_survives_updates_reorders_and_copies() -> None:
    fleet = build_fleet(40, seed=7)
    first, last = fleet.hosts[0], fleet.hosts[-1]

    updated = fleet.with_host(dataclasses.replace(last, mtu=1400))
    reordered = dataclasses.replace(updated, hosts=tuple(reversed(updated.hosts)))

    assert updated.host(last.name).mtu == 1400 and updated.host(first.name) == first
    assert reordered.host(first.name) == first and reordered.hosts[0].name == last.name
    assert copy.deepcopy(updated) == updated
    assert fleet.host(last.name) == last  # the original fleet is unchanged
    with pytest.raises(KeyError):
        updated.host("no-such-host")
    with pytest.raises(KeyError):
        updated.with_host(dataclasses.replace(last, name="no-such-host"))


# --- platform addendum: core fields must stay byte-identical (SPEC_PLATFORM.md section 7) -----

CORE = (
    "name",
    "region",
    "role",
    "disks",
    "processes",
    "services",
    "mtu",
    "path_mtu",
    "config_version",
    "previous_config_version",
    "cert_days_left",
    "logs",
)
FINGERPRINTS = {
    (300, 7): "1bd3bc57d0514a51918a364774d4160fe4429d3b3223029ca7fa93db3b0893da",
    (1000, 7): "55b170005ac3da84cd2dfe5b0f666785d38676207f2ff68177b39b95216630ef",
    (50, 3): "9a23005aa5aabe33e75b64187fe1e3d9d30bb5a30138293359be739cef066730",
}


def _fingerprint(n: int, seed: int) -> str:
    rows = [{k: asdict(h)[k] for k in CORE} for h in build_fleet(n, seed).hosts]
    return hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()


@pytest.mark.parametrize(("n", "seed"), sorted(FINGERPRINTS))
def test_core_fields_stay_byte_identical(n: int, seed: int) -> None:
    assert _fingerprint(n, seed) == FINGERPRINTS[(n, seed)]
