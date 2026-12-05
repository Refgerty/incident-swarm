"""Wording for the postmortem draft: impact, cause and small lines (task T9)."""

from __future__ import annotations

from collections.abc import Sequence

from .model import ActionResult
from .swarm_base import PARTIALLY_RESOLVED, RESOLVED_AUTO, RESOLVED_WITH_APPROVAL

APPS_SHOWN = 10
MITIGATED = frozenset({RESOLVED_AUTO, RESOLVED_WITH_APPROVAL, PARTIALLY_RESOLVED})

CUSTOMER_IMPACT: dict[str, str] = {
    "inode_exhaustion": "Apps on some hosts could not write files",
    "deleted_open_file": "Apps on some hosts could not write to disk",
    "mtu_mismatch": "Large downloads through the proxy timed out",
    "crashed_service": "Some apps returned 502 errors",
    "bad_config_deploy": "Some apps failed after a configuration change",
    "cert_expired": "TLS connections to some apps failed",
    "customer_volume_errors": "Some volumes returned read errors",
    "image_cache_full": "New machines on some hosts did not start",
    "host_agent_wedged": "Starting and stopping machines on some hosts timed out",
    "state_lag": "Requests to some recently deployed apps returned app not found",
    "wireguard_peer_stale": "Private networking between some machines was interrupted",
    "host_hardware_fault": "Machines on a host with failing hardware were unstable",
}

INTERNAL_CAUSE: dict[str, str] = {
    "inode_exhaustion": "the data filesystem ran out of inodes",
    "deleted_open_file": "a deleted journal file filled the root filesystem",
    "mtu_mismatch": "the interface MTU exceeded the path MTU",
    "crashed_service": "the app service was killed",
    "bad_config_deploy": "a bad configuration deploy broke the app",
    "cert_expired": "the TLS certificate expired",
    "customer_volume_errors": "a customer volume returned filesystem errors",
    "image_cache_full": "cached machine images filled the root filesystem",
    "host_agent_wedged": "the host agent stopped sending heartbeats",
    "state_lag": "state replicas lagged behind the cluster",
    "wireguard_peer_stale": "a WireGuard gateway stopped handshaking",
    "host_hardware_fault": "machine check errors on host hardware",
}

DEFAULT_CUSTOMER_IMPACT = "Some apps had errors"
DEFAULT_INTERNAL_CAUSE = "an unclassified fault"


def apps_line(apps: Sequence[str]) -> str:
    """One ``- Apps: ...`` impact line, showing at most ``APPS_SHOWN`` names."""
    shown = ", ".join(apps[:APPS_SHOWN])
    hidden = len(apps) - APPS_SHOWN
    suffix = f" (+{hidden} more)" if hidden > 0 else ""
    return f"- Apps: {len(apps)} distinct{': ' + shown if shown else ''}{suffix}"


def approval_text(value: object) -> str:
    """Human decision as a word; ``None`` means no answer yet."""
    if value is True:
        return "approved"
    if value is False:
        return "denied"
    return "no answer yet"


def count(number: int, noun: str) -> str:
    """``1 affected host`` or ``4 affected hosts``."""
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def followup_summary(results: Sequence[ActionResult]) -> str:
    """One sentence for the incident log; ``No follow-ups.`` when none are pending."""
    pending = sum(1 for result in results if result.followup)
    return f"Follow-ups: {pending} for people." if pending else "No follow-ups."


def time_label(status: str) -> str:
    """Summary label for ``report.seconds``: mitigated tickets only get "Time to mitigate"."""
    return "Time to mitigate" if status in MITIGATED else "Time in the swarm (not mitigated)"


def waves_text(batches: int) -> str:
    """``canary only``, ``canary + 1 batch`` or ``canary + N batches``."""
    if batches == 0:
        return "canary only"
    return f"canary + {batches} batch" if batches == 1 else f"canary + {batches} batches"


def seconds_text(moment: float) -> str:
    """Timeline time: seconds with 3 decimals."""
    return f"{moment:.3f}"


def table_cell(text: str) -> str:
    """Text that is safe inside one Markdown table cell."""
    return text.replace("|", "\\|").replace("\n", " ")
