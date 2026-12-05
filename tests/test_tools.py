"""Tests for incident_swarm.tools (SPEC "tools.py")."""

from __future__ import annotations

import dataclasses
import json
import random
from typing import Any

from incident_swarm.faults import FAULT_ACTION, FAULT_KINDS, inject
from incident_swarm.fleet import build_fleet
from incident_swarm.model import Fleet, LogLine
from incident_swarm.tools import Tool, get_tools, run_tool, tool_specs_text

NOW = "2026-12-02T21:14:05Z"

TOOL_NAMES = {
    "list_hosts",
    "host_overview",
    "disk_usage",
    "read_logs",
    "open_deleted_files",
    "net_info",
    "recent_deploys",
    "list_machines",
    "fleet_health_scan",
}

HOST_TOOLS = TOOL_NAMES - {"list_hosts", "fleet_health_scan"}


def _fleet() -> Fleet:
    return build_fleet(40, seed=7)


def _injected(kind: str, hosts: tuple[str, ...] = ("host-003",)) -> Fleet:
    fleet, _ = inject(_fleet(), kind, hosts, random.Random(1), NOW)
    return fleet


def _ok(answer: dict[str, Any]) -> Any:
    assert answer["ok"] is True, answer
    return answer["result"]


def _error(answer: dict[str, Any]) -> str:
    assert answer["ok"] is False, answer
    error = answer["error"]
    assert isinstance(error, str) and error
    return error


def _line_by_id(fleet: Fleet, host_name: str, evidence_id: str) -> LogLine | None:
    return next(
        (line for line in fleet.host(host_name).logs if line.evidence_id == evidence_id),
        None,
    )


def test_get_tools_exposes_nine_read_only_tools() -> None:
    tools = get_tools()

    assert set(tools) == TOOL_NAMES
    for tool in tools.values():
        assert isinstance(tool, Tool)
        assert tool.description
        assert all(isinstance(param, str) for param in tool.params)
        assert callable(tool.fn)

    lines = tool_specs_text().splitlines()
    assert len(lines) == len(TOOL_NAMES)
    for name in TOOL_NAMES:
        assert any(line.startswith(f"{name}(") for line in lines)


def test_run_tool_reports_bad_input_without_raising() -> None:
    fleet = _fleet()

    _error(run_tool(fleet, "launch_missiles", {}))
    _error(run_tool(fleet, "list_hosts", {"bogus": "x"}))
    _error(run_tool(fleet, "list_hosts", {"region": 5}))
    _error(run_tool(fleet, "list_hosts", []))  # type: ignore[arg-type]
    _error(run_tool(fleet, "read_logs", {"host": "host-003", "limit": "many"}))
    _error(run_tool(fleet, "read_logs", {"host": "host-003", "limit": True}))
    _error(run_tool(fleet, "read_logs", {"host": "host-003", "limit": 0}))
    _error(run_tool(fleet, "read_logs", {"host": "host-003", "source": 3}))
    _error(run_tool(fleet, "host_overview", {}))
    _error(run_tool(fleet, "host_overview", {"host": 7}))
    for name in HOST_TOOLS:
        _error(run_tool(fleet, name, {"host": "host-999"}))


def test_no_tool_changes_the_fleet() -> None:
    base = _fleet()
    fleet = _injected("deleted_open_file")
    snapshot = fleet

    for name in TOOL_NAMES:
        if name == "list_hosts":
            run_tool(fleet, name, {})
        elif name == "fleet_health_scan":
            run_tool(fleet, name, {"region": "fra"})
        else:
            run_tool(fleet, name, {"host": "host-003"})
        assert fleet == snapshot
        assert base == build_fleet(40, seed=7)


def test_list_hosts_filters_by_region_and_role() -> None:
    fleet = _fleet()

    every = _ok(run_tool(fleet, "list_hosts", {}))
    assert every["count"] == 40
    assert every["hosts"] == list(fleet.names())

    fra = _ok(run_tool(fleet, "list_hosts", {"region": "fra"}))
    expected_fra = [host.name for host in fleet.hosts if host.region == "fra"]
    assert fra == {"count": len(expected_fra), "hosts": expected_fra}
    assert len(expected_fra) == 5

    edges = _ok(run_tool(fleet, "list_hosts", {"role": "edge"}))
    assert edges["hosts"] == ["host-000", "host-010", "host-020", "host-030"]

    both = _ok(run_tool(fleet, "list_hosts", {"region": "fra", "role": "worker"}))
    assert set(both["hosts"]) == {"host-008", "host-016", "host-024", "host-032"}

    assert _ok(run_tool(fleet, "list_hosts", {"region": "zzz"})) == {"count": 0, "hosts": []}


def test_host_overview_describes_the_host() -> None:
    fleet = _fleet()
    host = fleet.host("host-003")

    overview = _ok(run_tool(fleet, "host_overview", {"host": "host-003"}))

    assert overview["host"] == "host-003"
    assert overview["region"] == host.region == "iad"
    assert overview["role"] == "worker"
    assert overview["services"] == {
        "app": "running",
        "proxy": "running",
        "logshipper": "running",
    }
    assert overview["mtu"] == 1500
    assert overview["config_version"] == "v41"
    assert overview["cert_days_left"] == host.cert_days_left

    assert [disk["mount"] for disk in overview["disks"]] == [
        disk.mount for disk in host.disks
    ]
    root_row = overview["disks"][0]
    root = host.disks[0]
    assert root_row["used_pct"] == round(100 * root.used_bytes / root.size_bytes, 1)
    assert root_row["inodes_pct"] == round(100 * root.inodes_used / root.inodes_total, 1)
    assert root_row["size_bytes"] == root.size_bytes
    assert root_row["volume"] is None

    assert overview["agent_heartbeat_s"] == host.agent_heartbeat_s
    assert overview["state_lag_s"] == host.state_lag_s
    assert overview["hw_errors"] == host.hw_errors == 0
    assert overview["placement"] is host.placement is True
    assert overview["machines"] == {
        "started": sum(machine.state == "started" for machine in host.machines),
        "stopped": sum(machine.state == "stopped" for machine in host.machines),
        "pending": sum(machine.state == "pending" for machine in host.machines),
        "with_volume": sum(machine.volume is not None for machine in host.machines),
    }


def test_disk_usage_reports_percentages_for_every_mount() -> None:
    fleet = _injected("inode_exhaustion")
    host = fleet.host("host-003")

    usage = _ok(run_tool(fleet, "disk_usage", {"host": "host-003"}))

    assert usage["host"] == "host-003"
    assert [disk["mount"] for disk in usage["disks"]] == [disk.mount for disk in host.disks]
    data = next(disk for disk in usage["disks"] if disk["mount"] == "/data")
    assert data["inodes_pct"] == 100.0
    assert data["used_pct"] < 60.0
    for row in usage["disks"]:
        assert 0.0 <= row["used_pct"] <= 100.0
        assert 0.0 <= row["inodes_pct"] <= 100.0

    root = next(disk for disk in host.disks if disk.mount == "/")
    assert usage["image_cache_bytes"] == host.image_cache_bytes
    assert usage["image_cache_pct"] == round(
        100 * host.image_cache_bytes / root.size_bytes, 1
    )


def test_disk_usage_without_a_root_disk_reports_zero_image_cache_pct() -> None:
    host = _fleet().host("host-003")
    without_root = dataclasses.replace(
        host, disks=tuple(disk for disk in host.disks if disk.mount != "/")
    )

    usage = _ok(run_tool(Fleet(hosts=(without_root,)), "disk_usage", {"host": "host-003"}))

    assert usage["image_cache_pct"] == 0.0
    assert usage["image_cache_bytes"] == host.image_cache_bytes


def test_read_logs_filters_case_insensitively_and_keeps_last_matches() -> None:
    fleet = _injected("inode_exhaustion")

    matches = _ok(
        run_tool(fleet, "read_logs", {"host": "host-003", "contains": "NO SPACE LEFT"})
    )
    assert matches["count"] >= 1
    for item in matches["lines"]:
        assert "no space left" in item["text"].lower()
        line = _line_by_id(fleet, "host-003", item["id"])
        assert line is not None
        assert line.text == item["text"]
        assert line.ts == item["ts"]
        assert line.source == item["source"]
    timestamps = [item["ts"] for item in matches["lines"]]
    assert timestamps == sorted(timestamps)

    limited = _ok(
        run_tool(
            fleet,
            "read_logs",
            {"host": "host-003", "contains": "no space left", "limit": 1},
        )
    )
    assert limited["count"] == 1
    assert limited["lines"][0]["id"] == matches["lines"][-1]["id"]

    app_only = _ok(
        run_tool(fleet, "read_logs", {"host": "host-003", "source": "app", "limit": 100})
    )
    assert {item["source"] for item in app_only["lines"]} == {"app"}

    none = _ok(
        run_tool(fleet, "read_logs", {"host": "host-003", "contains": "needle-not-there"})
    )
    assert none == {"host": "host-003", "count": 0, "lines": []}

    unknown_source = _ok(
        run_tool(fleet, "read_logs", {"host": "host-003", "source": "nope"})
    )
    assert unknown_source["lines"] == []


def test_open_deleted_files_reports_only_deleted_handles() -> None:
    healthy = _fleet()
    assert _ok(run_tool(healthy, "open_deleted_files", {"host": "host-003"})) == {
        "host": "host-003",
        "files": [],
    }

    fleet = _injected("deleted_open_file")
    result = _ok(run_tool(fleet, "open_deleted_files", {"host": "host-003"}))

    assert result["host"] == "host-003"
    assert len(result["files"]) == 1
    entry = result["files"][0]
    shipper = next(
        process for process in fleet.host("host-003").processes if process.name == "logshipper"
    )
    assert entry["pid"] == shipper.pid
    assert entry["name"] == "logshipper"
    assert entry["deleted_bytes"] >= 30 * 1024**3
    assert entry["path"].endswith("(deleted)")


def test_net_info_shows_mtu_and_path_mtu() -> None:
    fleet = _injected("mtu_mismatch")

    peers = [
        {"peer": name, "last_handshake_s": age}
        for name, age in fleet.host("host-003").wg_peers
    ]
    healthy = _fleet()
    healthy_peers = [
        {"peer": name, "last_handshake_s": age}
        for name, age in healthy.host("host-003").wg_peers
    ]

    assert _ok(run_tool(fleet, "net_info", {"host": "host-003"})) == {
        "mtu": 1500,
        "path_mtu": 1420,
        "wg_peers": peers,
    }
    assert _ok(run_tool(healthy, "net_info", {"host": "host-003"})) == {
        "mtu": 1500,
        "path_mtu": 1500,
        "wg_peers": healthy_peers,
    }


def test_recent_deploys_reads_deploy_lines() -> None:
    fleet = _injected("bad_config_deploy")

    result = _ok(run_tool(fleet, "recent_deploys", {"host": "host-003"}))

    assert result["host"] == "host-003"
    assert any("v42" in item["text"] for item in result["deploys"])
    for item in result["deploys"]:
        line = _line_by_id(fleet, "host-003", item["id"])
        assert line is not None
        assert line.source == "deploy"


def test_fleet_health_scan_lists_injected_hosts_first_and_hides_causes() -> None:
    fleet = _injected("crashed_service", ("host-003", "host-008"))

    rows = _ok(run_tool(fleet, "fleet_health_scan", {}))

    assert [row["host"] for row in rows[:2]] == ["host-003", "host-008"]
    assert all(set(row) == {"host", "region", "error_lines"} for row in rows)
    counts = [row["error_lines"] for row in rows]
    assert counts == sorted(counts, reverse=True)
    assert all(count > 0 for count in counts)

    serialized = json.dumps(rows).lower()
    for label in (*FAULT_KINDS, *FAULT_ACTION.values()):
        assert label.lower() not in serialized

    fra = _ok(run_tool(fleet, "fleet_health_scan", {"region": "fra"}))
    assert fra
    assert all(row["region"] == "fra" for row in fra)
    assert "host-008" in [row["host"] for row in fra]
    assert "host-003" not in [row["host"] for row in fra]


def test_every_tool_result_is_json_serializable() -> None:
    fleet = _injected("customer_volume_errors")
    calls = {
        "list_hosts": {},
        "host_overview": {"host": "host-003"},
        "disk_usage": {"host": "host-003"},
        "read_logs": {"host": "host-003"},
        "open_deleted_files": {"host": "host-003"},
        "net_info": {"host": "host-003"},
        "recent_deploys": {"host": "host-003"},
        "list_machines": {"host": "host-003"},
        "fleet_health_scan": {},
    }

    for name, args in calls.items():
        answer = run_tool(fleet, name, args)
        json.dumps(answer)
        _ok(answer)

    json.dumps(run_tool(fleet, "launch_missiles", {}))


def test_list_machines_lists_every_machine_in_host_order() -> None:
    fleet = _fleet()
    host = fleet.host("host-003")

    result = _ok(run_tool(fleet, "list_machines", {"host": "host-003"}))

    assert result == {
        "host": "host-003",
        "count": len(host.machines),
        "machines": [
            {
                "id": machine.id,
                "app": machine.app,
                "state": machine.state,
                "volume": machine.volume,
            }
            for machine in host.machines
        ],
    }
    assert result["count"] == len(result["machines"]) >= 4
    assert get_tools()["list_machines"].description == (
        "List the machines (micro-VMs) on one host with their app, state and volume."
    )


def test_list_machines_reports_bad_host_inputs() -> None:
    fleet = _fleet()
    _error(run_tool(fleet, "list_machines", {"host": "host-999"}))
    _error(run_tool(fleet, "list_machines", {}))
    _error(run_tool(fleet, "list_machines", {"host": 3}))
