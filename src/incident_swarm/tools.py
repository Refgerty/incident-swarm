"""Read-only investigation tools used by scouts (SPEC "tools.py").

Every tool is a pure function of the immutable ``Fleet``: it returns a
JSON-serializable value and never changes the fleet. ``run_tool`` is the safe
entry point — bad input becomes ``{"ok": False, "error": ...}``, never an
exception.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from .model import Fleet, Host

ERROR_MARKERS: tuple[str, ...] = (
    "error",
    "failed",
    "timeout",
    "killed",
    "expired",
    "no space",
    "bad gateway",
)
DEFAULT_LOG_LIMIT = 50


class ToolInputError(ValueError):
    """Invalid tool arguments; ``run_tool`` turns it into an error result."""


@dataclass(frozen=True)
class Tool:
    """One read-only tool exposed to scouts."""

    name: str
    description: str
    params: tuple[str, ...]
    fn: Callable[..., object]


def _str_arg(args: Mapping[str, object], key: str) -> str | None:
    value = args.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ToolInputError(f"{key} must be a string")
    return value


def _limit_arg(args: Mapping[str, object]) -> int:
    value = args.get("limit")
    if value is None:
        return DEFAULT_LOG_LIMIT
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolInputError("limit must be an integer")
    if value < 1:
        raise ToolInputError("limit must be at least 1")
    return value


def _host_arg(fleet: Fleet, args: Mapping[str, object]) -> Host:
    name = _str_arg(args, "host")
    if name is None:
        raise ToolInputError("host is required")
    try:
        return fleet.host(name)
    except KeyError:
        raise ToolInputError(f"unknown host: {name}") from None


def _pct(part: int, total: int) -> float:
    if total <= 0:
        return 0.0
    return round(100.0 * part / total, 1)


def _disk_rows(host: Host) -> list[dict[str, object]]:
    return [
        {
            "mount": disk.mount,
            "used_pct": _pct(disk.used_bytes, disk.size_bytes),
            "inodes_pct": _pct(disk.inodes_used, disk.inodes_total),
            "size_bytes": disk.size_bytes,
            "used_bytes": disk.used_bytes,
            "errors": disk.errors,
            "volume": disk.volume,
        }
        for disk in host.disks
    ]


def _list_hosts(fleet: Fleet, **args: object) -> dict[str, object]:
    region = _str_arg(args, "region")
    role = _str_arg(args, "role")
    names = [
        host.name
        for host in fleet.hosts
        if (region is None or host.region == region) and (role is None or host.role == role)
    ]
    return {"count": len(names), "hosts": names}


def _host_overview(fleet: Fleet, **args: object) -> dict[str, object]:
    host = _host_arg(fleet, args)
    return {
        "host": host.name,
        "region": host.region,
        "role": host.role,
        "services": dict(host.services),
        "mtu": host.mtu,
        "config_version": host.config_version,
        "cert_days_left": host.cert_days_left,
        "agent_heartbeat_s": host.agent_heartbeat_s,
        "state_lag_s": host.state_lag_s,
        "hw_errors": host.hw_errors,
        "placement": host.placement,
        "machines": {
            "started": sum(1 for machine in host.machines if machine.state == "started"),
            "stopped": sum(1 for machine in host.machines if machine.state == "stopped"),
            "pending": sum(1 for machine in host.machines if machine.state == "pending"),
            "with_volume": sum(1 for machine in host.machines if machine.volume is not None),
        },
        "disks": _disk_rows(host),
    }


def _image_cache_pct(host: Host) -> float:
    root = next((disk for disk in host.disks if disk.mount == "/"), None)
    return 0.0 if root is None else _pct(host.image_cache_bytes, root.size_bytes)


def _disk_usage(fleet: Fleet, **args: object) -> dict[str, object]:
    host = _host_arg(fleet, args)
    return {
        "host": host.name,
        "image_cache_bytes": host.image_cache_bytes,
        "image_cache_pct": _image_cache_pct(host),
        "disks": _disk_rows(host),
    }


def _read_logs(fleet: Fleet, **args: object) -> dict[str, object]:
    host = _host_arg(fleet, args)
    source = _str_arg(args, "source")
    contains = _str_arg(args, "contains")
    limit = _limit_arg(args)
    needle = contains.lower() if contains is not None else None
    matches = [
        line
        for line in host.logs
        if (source is None or line.source == source)
        and (needle is None or needle in line.text.lower())
    ]
    kept = sorted(matches, key=lambda line: line.ts)[-limit:]
    return {
        "host": host.name,
        "count": len(kept),
        "lines": [
            {"id": line.evidence_id, "ts": line.ts, "source": line.source, "text": line.text}
            for line in kept
        ],
    }


def _open_deleted_files(fleet: Fleet, **args: object) -> dict[str, object]:
    host = _host_arg(fleet, args)
    files = [
        {
            "pid": process.pid,
            "name": process.name,
            "deleted_bytes": process.deleted_open_bytes,
            "path": process.deleted_path,
        }
        for process in host.processes
        if process.deleted_open_bytes > 0
    ]
    return {"host": host.name, "files": files}


def _net_info(fleet: Fleet, **args: object) -> dict[str, object]:
    host = _host_arg(fleet, args)
    return {
        "mtu": host.mtu,
        "path_mtu": host.path_mtu,
        "wg_peers": [
            {"peer": peer, "last_handshake_s": age_s} for peer, age_s in host.wg_peers
        ],
    }


def _list_machines(fleet: Fleet, **args: object) -> dict[str, object]:
    host = _host_arg(fleet, args)
    return {
        "host": host.name,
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


def _recent_deploys(fleet: Fleet, **args: object) -> dict[str, object]:
    host = _host_arg(fleet, args)
    deploys = sorted(
        (line for line in host.logs if line.source == "deploy"),
        key=lambda line: line.ts,
    )
    return {
        "host": host.name,
        "deploys": [
            {"id": line.evidence_id, "ts": line.ts, "text": line.text} for line in deploys
        ],
    }


def _is_error_line(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in ERROR_MARKERS)


def _fleet_health_scan(fleet: Fleet, **args: object) -> list[dict[str, object]]:
    region = _str_arg(args, "region")
    rows: list[tuple[int, str, str]] = []
    for host in fleet.hosts:
        if region is not None and host.region != region:
            continue
        error_lines = sum(1 for line in host.logs if _is_error_line(line.text))
        if error_lines:
            rows.append((error_lines, host.region, host.name))
    rows.sort(key=lambda row: (-row[0], row[2]))
    return [
        {"host": name, "region": host_region, "error_lines": count}
        for count, host_region, name in rows
    ]


_TOOLS: Mapping[str, Tool] = MappingProxyType(
    {
        "list_hosts": Tool(
            name="list_hosts",
            description="List host names, optionally filtered by region or role.",
            params=("region", "role"),
            fn=_list_hosts,
        ),
        "host_overview": Tool(
            name="host_overview",
            description=(
                "Show region, role, services, MTU, config version, certificate days, agent "
                "heartbeat, state lag, hardware errors, placement, machine counts and a disk "
                "summary for one host."
            ),
            params=("host",),
            fn=_host_overview,
        ),
        "disk_usage": Tool(
            name="disk_usage",
            description=(
                "Show used and inode percentages, size and volume per mount, plus the machine "
                "image cache size and its share of /."
            ),
            params=("host",),
            fn=_disk_usage,
        ),
        "read_logs": Tool(
            name="read_logs",
            description=(
                "Read a host's log lines chronologically; optional source and case-insensitive "
                "contains filters, last N matches."
            ),
            params=("host", "source", "contains", "limit"),
            fn=_read_logs,
        ),
        "open_deleted_files": Tool(
            name="open_deleted_files",
            description="List processes that keep a deleted file open and the bytes they hold.",
            params=("host",),
            fn=_open_deleted_files,
        ),
        "net_info": Tool(
            name="net_info",
            description=(
                "Show the host MTU, the path MTU and the WireGuard peers with their handshake ages."
            ),
            params=("host",),
            fn=_net_info,
        ),
        "recent_deploys": Tool(
            name="recent_deploys",
            description="Show the deploy log lines of a host.",
            params=("host",),
            fn=_recent_deploys,
        ),
        "list_machines": Tool(
            name="list_machines",
            description="List the machines (micro-VMs) on one host with their app, state and volume.",
            params=("host",),
            fn=_list_machines,
        ),
        "fleet_health_scan": Tool(
            name="fleet_health_scan",
            description=(
                "Rank hosts by the number of error-like log lines, optionally within one region."
            ),
            params=("region",),
            fn=_fleet_health_scan,
        ),
    }
)


def get_tools() -> Mapping[str, Tool]:
    """Return the read-only tool catalog."""
    return _TOOLS


def tool_specs_text() -> str:
    """Compact ``name(params): description`` list for prompts."""
    return "\n".join(
        f"{tool.name}({', '.join(tool.params)}): {tool.description}"
        for tool in sorted(_TOOLS.values(), key=lambda item: item.name)
    )


def run_tool(fleet: Fleet, name: str, args: Mapping[str, object]) -> dict[str, object]:
    """Run one tool; return ``{"ok": True, "result": ...}`` or ``{"ok": False, "error": ...}``."""
    if not isinstance(name, str):
        return {"ok": False, "error": "tool name must be a string"}
    tool = _TOOLS.get(name)
    if tool is None:
        return {"ok": False, "error": f"unknown tool: {name}"}
    if not isinstance(args, Mapping):
        return {"ok": False, "error": "tool arguments must be a mapping"}
    unexpected = sorted(set(args) - set(tool.params))
    if unexpected:
        return {"ok": False, "error": f"unexpected argument(s): {', '.join(unexpected)}"}
    try:
        result = tool.fn(fleet, **args)
    except ToolInputError as exc:
        return {"ok": False, "error": str(exc)}
    except (KeyError, TypeError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "result": result}
