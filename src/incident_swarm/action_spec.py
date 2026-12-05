"""Action catalog types and shared helpers (SPEC_PLATFORM.md section 5)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from .model import Fleet, Host

RISK_REVERSIBLE = "reversible"
RISK_IRREVERSIBLE = "irreversible"
RISK_CUSTOMER_DATA = "customer_data"
UNKNOWN_HOST_FALLBACK_TS = "1970-01-01T00:00:00Z"

Verdict = tuple[bool, str]
Precheck = Callable[[Fleet, str, Mapping[str, str]], Verdict]
Apply = Callable[[Fleet, str, Mapping[str, str]], Fleet]
Followup = Callable[[Fleet, str, Mapping[str, str]], str]


@dataclass(frozen=True)
class ActionSpec:
    """One remediation from the fixed action catalog."""

    name: str
    risk: str
    params: tuple[str, ...]
    fixes: str
    description: str
    precheck: Precheck
    apply: Apply
    followup: Followup | None = None


def lookup_host(fleet: Fleet, host: str) -> Host | None:
    try:
        return fleet.host(host)
    except KeyError:
        return None


def latest_ts(host: Host) -> str:
    return max((line.ts for line in host.logs), default=UNKNOWN_HOST_FALLBACK_TS)
