"""Frozen domain model shared by every incident-swarm module (SPEC "model.py")."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Disk:
    """A filesystem mounted on a host."""

    mount: str
    size_bytes: int
    used_bytes: int
    inodes_total: int
    inodes_used: int
    errors: int = 0
    volume: str | None = None


@dataclass(frozen=True)
class Process:
    pid: int
    name: str
    deleted_open_bytes: int = 0
    deleted_path: str | None = None


@dataclass(frozen=True)
class LogLine:
    host: str
    source: str
    lineno: int
    ts: str
    text: str

    @property
    def evidence_id(self) -> str:
        return f"{self.host}/{self.source}#{self.lineno}"


@dataclass(frozen=True)
class Machine:
    """A customer micro-VM; ``volume`` is the id of the host-local volume it uses, if any."""

    id: str
    app: str
    state: str  # "started", "stopped" or "pending"
    volume: str | None = None


@dataclass(frozen=True)
class Host:
    name: str
    region: str
    role: str
    disks: tuple[Disk, ...]
    processes: tuple[Process, ...]
    services: tuple[tuple[str, str], ...]
    mtu: int
    path_mtu: int
    config_version: str
    previous_config_version: str | None
    cert_days_left: int
    logs: tuple[LogLine, ...]
    # Platform layer (SPEC_PLATFORM.md). The defaults describe a healthy host without machines.
    machines: tuple[Machine, ...] = ()
    agent_heartbeat_s: int = 5  # seconds since the host agent's last heartbeat
    state_lag_s: int = 0  # how far the host's state replica is behind the cluster, in seconds
    wg_peers: tuple[tuple[str, int], ...] = ()  # (gateway, seconds since its last handshake)
    image_cache_bytes: int = 0  # machine images cached on the root filesystem (part of its usage)
    hw_errors: int = 0  # hardware errors (machine checks) since boot
    placement: bool = True  # whether new machines may be placed on this host


@dataclass(frozen=True)
class Fleet:
    hosts: tuple[Host, ...]
    bad_config_versions: frozenset[str] = frozenset()
    # name -> position: built on the first lookup, shared by with_host copies (same positions)
    _positions: dict[str, int] | None = field(default=None, init=False, compare=False, repr=False)

    def host(self, name: str) -> Host:
        position = self._index().get(name)
        if position is None:
            raise KeyError(name)
        return self.hosts[position]

    def with_host(self, host: Host) -> Fleet:
        """A copy with ``host`` in place of the host of the same name."""
        index = self._index()
        position = index.get(host.name)
        if position is None:
            raise KeyError(host.name)
        hosts = self.hosts[:position] + (host,) + self.hosts[position + 1 :]
        updated = Fleet(hosts=hosts, bad_config_versions=self.bad_config_versions)
        object.__setattr__(updated, "_positions", index)  # every name keeps its position
        return updated

    def _index(self) -> dict[str, int]:
        """Position of each name's first occurrence; a cache, not part of the value."""
        if self._positions is None:
            positions: dict[str, int] = {}
            for position, host in enumerate(self.hosts):
                positions.setdefault(host.name, position)
            object.__setattr__(self, "_positions", positions)
        return self._positions  # type: ignore[return-value]

    def names(self) -> tuple[str, ...]:
        return tuple(host.name for host in self.hosts)


@dataclass(frozen=True)
class Ticket:
    id: str
    title: str
    description: str
    hint_hosts: tuple[str, ...] = ()
    region: str | None = None


@dataclass(frozen=True)
class GroundTruth:
    kind: str
    hosts: tuple[str, ...]
    action: str


@dataclass(frozen=True)
class EvidenceRef:
    id: str
    quote: str


@dataclass(frozen=True)
class Finding:
    host: str
    kind: str
    hypothesis: str
    confidence: float
    evidence: tuple[EvidenceRef, ...]
    details: tuple[tuple[str, str], ...] = ()

    def detail(self, key: str, default: str | None = None) -> str | None:
        for detail_key, value in self.details:
            if detail_key == key:
                return value
        return default


@dataclass(frozen=True)
class ActionProposal:
    action: str
    host: str
    params: tuple[tuple[str, str], ...] = ()
    reason: str = ""
    evidence_ids: tuple[str, ...] = ()

    def param(self, key: str, default: str | None = None) -> str | None:
        for param_key, value in self.params:
            if param_key == key:
                return value
        return default


@dataclass(frozen=True)
class ActionResult:
    proposal: ActionProposal
    level: str
    approved: bool | None
    executed: bool
    verified: bool
    rolled_back: bool
    reason: str
    followup: str = ""  # what a person still has to do after a verified action ("" = nothing)
