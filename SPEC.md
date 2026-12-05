# incident-swarm — specification (owned by the manager, do not edit)

## Goal

A small, runnable prototype of agent-driven incident response:

- Every incident ticket gets a lead (orchestrator) that starts as many sub-agents as the problem needs:
  a few hypothesis scouts for a single-host problem, one scout per affected host for a fleet-wide
  incident (hundreds or more).
- Scouts investigate with **read-only** tools and must cite evidence (exact log lines).
  Evidence is verified mechanically; unsupported claims are rejected.
- A fixer proposes remediations from a fixed action catalog.
- Safe, reversible actions run on their own with **verification and automatic rollback**,
  canary first, then batches.
- A human approves only actions that touch customer data or cannot be undone.
- Autonomy grows with track record (**autonomy ladder**): a reversible action type starts with
  approval and is promoted to automatic after N clean approved runs; any failed run demotes it.
- Hard limits per ticket (agents, LLM calls, tokens, time) and a kill switch.

Everything runs offline on a laptop against a **simulated fleet**. LLM backends are pluggable:
a deterministic scripted brain (tests, offline benchmark) and any OpenAI-compatible endpoint
(DeepSeek API, local Ollama).

## Hard constraints

- Python 3.12. **Runtime: standard library only.** Dev: pytest (already installed in `.venv`).
- No network access in tests (the HTTP backend is tested against a local stub server).
- Frozen dataclasses and pure functions; state changes return new objects.
  Allowed mutable objects: `BudgetTracker` and `AuditLog` (thread-safe, with a lock).
- Type hints everywhere. Functions under 50 lines, files under 400 lines.
- No `print` in library code (only in `cli.py`). Never log or print API keys.
- Deterministic for a given seed.
- Names and signatures below are contracts between tasks: keep them exactly.

## Layout

```
incident-swarm/
  pyproject.toml          # exists; pytest config: pythonpath=src
  README.md               # task T6
  src/incident_swarm/
    __init__.py  __main__.py
    model.py  fleet.py  faults.py           # T1
    tools.py  actions.py                    # T2
    policy.py  evidence.py  budget.py  audit.py   # T3
    llm.py  agents.py                       # T4
    orchestrator.py  report.py              # T5
    bench.py  cli.py                        # T6
  tests/test_<module>.py ...
  tools/cov.py            # line coverage helper (exists)
```

## model.py — frozen dataclasses

```python
@dataclass(frozen=True)
class Disk:
    mount: str                 # "/", "/data", "/vol/<volume>"
    size_bytes: int
    used_bytes: int
    inodes_total: int
    inodes_used: int
    errors: int = 0            # filesystem errors
    volume: str | None = None  # customer volume id when the disk holds customer data

@dataclass(frozen=True)
class Process:
    pid: int
    name: str
    deleted_open_bytes: int = 0       # size of a deleted file it still holds open
    deleted_path: str | None = None

@dataclass(frozen=True)
class LogLine:
    host: str
    source: str        # "syslog" | "app" | "kernel" | "proxy" | "deploy"
    lineno: int        # 1-based, per (host, source)
    ts: str            # "2026-12-02T21:14:05Z"
    text: str
    @property
    def evidence_id(self) -> str: ...   # f"{host}/{source}#{lineno}"

@dataclass(frozen=True)
class Host:
    name: str                       # "host-007"
    region: str
    role: str                       # "worker" | "edge"
    disks: tuple[Disk, ...]
    processes: tuple[Process, ...]
    services: tuple[tuple[str, str], ...]   # (name, "running" | "exited")
    mtu: int
    path_mtu: int
    config_version: str
    previous_config_version: str | None
    cert_days_left: int
    logs: tuple[LogLine, ...]

@dataclass(frozen=True)
class Fleet:
    hosts: tuple[Host, ...]
    bad_config_versions: frozenset[str] = frozenset()   # simulation truth, never exposed by tools
    def host(self, name: str) -> Host: ...              # KeyError if unknown
    def with_host(self, host: Host) -> "Fleet": ...     # new Fleet, host replaced by name
    def names(self) -> tuple[str, ...]: ...

@dataclass(frozen=True)
class Ticket:
    id: str
    title: str
    description: str                 # symptoms only, never names the root cause or the fix
    hint_hosts: tuple[str, ...] = ()
    region: str | None = None

@dataclass(frozen=True)
class GroundTruth:
    kind: str
    hosts: tuple[str, ...]
    action: str                      # correct action name

@dataclass(frozen=True)
class EvidenceRef:
    id: str          # "host-007/app#12"
    quote: str       # exact substring of that log line's text

@dataclass(frozen=True)
class Finding:
    host: str
    kind: str        # one of FAULT_KINDS or "unknown"
    hypothesis: str
    confidence: float
    evidence: tuple[EvidenceRef, ...]
    details: tuple[tuple[str, str], ...] = ()   # e.g. (("mount","/data"),) (("pid","4242"),)
    def detail(self, key: str, default: str | None = None) -> str | None: ...

@dataclass(frozen=True)
class ActionProposal:
    action: str
    host: str
    params: tuple[tuple[str, str], ...] = ()    # sorted (key, value) pairs, values as strings
    reason: str = ""
    evidence_ids: tuple[str, ...] = ()
    def param(self, key: str, default: str | None = None) -> str | None: ...

@dataclass(frozen=True)
class ActionResult:
    proposal: ActionProposal
    level: str               # "auto" | "approval" | "deny"
    approved: bool | None    # None when no human was asked
    executed: bool
    verified: bool
    rolled_back: bool
    reason: str
```

## fleet.py

- `REGIONS = ("fra", "ams", "ord", "iad", "syd", "sin", "gru", "nrt")`
- `build_fleet(n_hosts: int, seed: int) -> Fleet` — deterministic. Names `host-000`…;
  region by `i % len(REGIONS)`; role: every 10th host is "edge", others "worker".
  Disks: "/" (100 GiB, 30–60% used, 6_553_600 inodes, 5–20% used) and "/data"
  (500 GiB, 20–60% used, 32_768_000 inodes, 5–30% used); half of the workers also get a customer
  volume disk `/vol/vol_<6 hex>` with `volume` set. Processes: app, proxy, logshipper,
  node_exporter with distinct pids. Services: app, proxy, logshipper all "running".
  mtu = path_mtu = 1500. config v41 (previous v40). cert_days_left 30–300.
  Logs: 5–15 harmless lines per host in the last hour (some mention "warning" or disk usage
  below 80% so naive keyword matching is not enough).
- Helpers returning new objects: `append_logs(host, entries)` where entries are
  `(source, ts, text)` and line numbers continue per source; `replace_disk(host, mount, **changes)`;
  `set_service(host, name, status)`; `replace_process(host, pid, **changes)`.
- `host_health(fleet: Fleet, name: str) -> tuple[str, ...]` — sorted problem list:
  `"inodes_full:<mount>"` (inodes_used/inodes_total >= 0.99), `"disk_full:<mount>"`
  (used/size >= 0.95), `"mtu_mismatch"` (mtu > path_mtu), `"service_down:<name>"`,
  `"cert_expired"` (cert_days_left < 0), `"bad_config"` (config_version in
  fleet.bad_config_versions), `"fs_errors:<volume>"` (disk.errors > 0 on a volume disk).

## faults.py

- `FAULT_KINDS = ("inode_exhaustion", "deleted_open_file", "mtu_mismatch", "crashed_service",
  "bad_config_deploy", "cert_expired", "customer_volume_errors")`
- `FAULT_ACTION = {"inode_exhaustion": "grow_volume", "deleted_open_file": "truncate_deleted_file",
  "mtu_mismatch": "set_mtu", "crashed_service": "restart_service",
  "bad_config_deploy": "rollback_config", "cert_expired": "renew_cert",
  "customer_volume_errors": "restore_customer_volume"}`
- `inject(fleet, kind, hosts: Sequence[str], rng: random.Random, now: str) -> tuple[Fleet, GroundTruth]`
  Symptoms (vary wording slightly with rng; add 1–3 noise lines around them):
  - inode_exhaustion: "/data" inodes_used = inodes_total, bytes ~40% used. app lines like
    `write /data/cache/obj-1234: no space left on device`.
  - deleted_open_file: "/" used to 98–99%; process logshipper gets deleted_open_bytes >= 30 GiB and
    deleted_path `/var/log/journal/system@0001.journal (deleted)`; app line
    `write /var/lib/app/state.db: no space left on device`; syslog `journald: disk usage of / at 99%`.
  - mtu_mismatch: path_mtu = 1420 (mtu stays 1500). proxy lines
    `upstream timeout: GET /download/<x> (response 1.8 MB)`; small health checks still ok.
  - crashed_service: service app "exited"; kernel `Out of memory: Killed process <pid> (app)`;
    syslog `app.service: Main process exited, code=killed, status=9/KILL`;
    proxy `502 bad gateway: no healthy upstream for app`.
  - bad_config_deploy: previous = current, config_version = "v42", add "v42" to
    fleet.bad_config_versions; deploy `config v42 applied (previous v41)`; then app errors
    `config error: unknown upstream pool "primary"` (must contain an error marker so the fleet scan finds it).
  - cert_expired: cert_days_left = -1; proxy
    `tls: failed to verify certificate: x509: certificate has expired or is not yet valid`.
  - customer_volume_errors: on a host's volume disk errors = 3 (add a volume disk if missing);
    kernel `EXT4-fs error (device vdb): ext4_lookup:1855: inode #262147: comm app: deleted inode referenced`
    and kernel `vdb holds volume vol_xxxxxx mounted at /vol/vol_xxxxxx`.
  After `inject`, `host_health` of every affected host shows exactly the matching problem.
- `make_ticket(ticket_id: str, truth: GroundTruth, fleet: Fleet, rng) -> Ticket` — symptom-only text.
  1–3 hosts: hint_hosts = those hosts. More than 3: region set, hint_hosts = first two hosts,
  title like "Elevated errors in fra: 37 hosts".

## tools.py — read-only

```python
@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    params: tuple[str, ...]
    fn: Callable[..., object]          # fn(fleet, **args) -> JSON-serializable

def get_tools() -> Mapping[str, Tool]
def run_tool(fleet: Fleet, name: str, args: Mapping[str, object]) -> dict
    # {"ok": True, "result": ...} or {"ok": False, "error": "..."}; never raises on bad input
def tool_specs_text() -> str           # compact list for prompts: name(params): description
```
Tools: `list_hosts(region=None, role=None)`, `host_overview(host)` (region, role, services, mtu,
config_version, cert_days_left, disk summary), `disk_usage(host)` (per mount: used %, inodes used %,
size, volume), `read_logs(host, source=None, contains=None, limit=50)` (chronological, last `limit`
matches, case-insensitive `contains`; each item `{"id", "ts", "source", "text"}`),
`open_deleted_files(host)`, `net_info(host)` (`{"mtu", "path_mtu"}`),
`recent_deploys(host)` (from deploy log lines), `fleet_health_scan(region=None)`
(hosts with error-like log lines: `{"host", "region", "error_lines"}` sorted desc; error-like =
contains any of "error", "failed", "timeout", "killed", "expired", "no space", "bad gateway";
never reveals the fault kind).

## actions.py — write actions

```python
RISK_REVERSIBLE = "reversible"; RISK_IRREVERSIBLE = "irreversible"; RISK_CUSTOMER_DATA = "customer_data"

@dataclass(frozen=True)
class ActionSpec:
    name: str
    risk: str
    params: tuple[str, ...]
    fixes: str                 # problem prefix it targets, e.g. "inodes_full"; "*" = any
    description: str
    precheck: Callable[[Fleet, str, Mapping[str, str]], tuple[bool, str]]
    apply: Callable[[Fleet, str, Mapping[str, str]], Fleet]

def get_actions() -> Mapping[str, ActionSpec]
def action_specs_text() -> str
def execute(fleet: Fleet, proposal: ActionProposal, level: str, approved: bool | None) -> tuple[Fleet, ActionResult]
```
`execute`: unknown action or failed precheck -> not executed. Otherwise apply, then verify:
success iff the targeted problem existed before, no problem with the `fixes` prefix remains, and
no new problem appeared. On failure return the **original** fleet with `rolled_back=True`.
Actions:
- `grow_volume(mount)` reversible, fixes inodes_full. Precheck: mount exists and is not "/"
  (root cannot be grown online). Apply: size and inodes_total doubled.
- `truncate_deleted_file(pid)` reversible, fixes disk_full. Precheck: process holds deleted bytes.
  Apply: "/" used_bytes reduced by those bytes; process deleted fields cleared.
- `set_mtu(value)` reversible, fixes mtu_mismatch. Precheck 1280 <= value <= 9000.
- `restart_service(service)` reversible, fixes service_down. Apply: running + syslog line.
- `rollback_config()` reversible, fixes bad_config. Precheck: previous_config_version present.
- `renew_cert()` reversible, fixes cert_expired. Apply: cert_days_left = 90.
- `restore_customer_volume(volume)` **customer_data**, fixes fs_errors. Apply: errors = 0.
- `reimage_host()` **irreversible**, fixes "*". Apply: healthy defaults, customer volumes removed.

## policy.py

```python
AUTO = "auto"; APPROVAL = "approval"; DENY = "deny"

@dataclass(frozen=True)
class LadderEntry:
    level: str
    streak: int = 0
    promotions: int = 0
    demotions: int = 0

@dataclass(frozen=True)
class Ladder:
    entries: tuple[tuple[str, LadderEntry], ...]
    promote_after: int = 3
    def level_for(self, action: str) -> str
    def record(self, action: str, level_used: str, success: bool) -> "Ladder"
    def to_json(self) -> str
    @staticmethod
    def from_json(text: str) -> "Ladder"

def initial_ladder(promote_after: int = 3, start_level: str = APPROVAL) -> Ladder
def decide(ladder: Ladder, action: str) -> str
```
Rules: unknown action -> DENY. customer_data and irreversible -> always APPROVAL, never promoted.
Reversible: ladder level. `record`: success at APPROVAL -> streak + 1, promote to AUTO when streak
reaches promote_after (streak reset, promotions + 1). Failure at AUTO -> demote to APPROVAL
(streak 0, demotions + 1). Failure at APPROVAL -> streak 0.
Approvers (`decide(proposal) -> bool`): `AlwaysApprove`, `NeverApprove`,
`SimulatedHuman(truth: GroundTruth)` approves iff action == truth.action and host in truth.hosts.

## evidence.py

```python
@dataclass(frozen=True)
class Rejection:
    finding: Finding
    reason: str

def check_finding(fleet: Fleet, finding: Finding) -> Finding | Rejection
def check_findings(fleet: Fleet, findings: Sequence[Finding]) -> tuple[tuple[Finding, ...], tuple[Rejection, ...]]
```
Reject when: no evidence; id malformed; line does not exist; quote shorter than 8 chars or not an
exact (case-sensitive) substring of the line text; evidence from another host than finding.host;
kind not in FAULT_KINDS and not "unknown"; host unknown.

## budget.py / audit.py

```python
@dataclass(frozen=True)
class BudgetConfig:
    max_agents: int = 1000
    max_llm_calls: int = 5000
    max_tokens: int = 2_000_000
    max_seconds: float = 300.0
    stop_file: str | None = "STOP"     # kill switch: abort when this file exists

class BudgetExceeded(Exception): ...   # .reason

class BudgetTracker:                    # thread-safe
    def __init__(self, config: BudgetConfig, clock: Callable[[], float] = time.monotonic) -> None
    def spawn_agent(self) -> None
    def charge_llm(self, prompt_tokens: int, completion_tokens: int) -> None
    def check(self) -> None             # time limit and stop file
    def snapshot(self) -> dict          # agents, llm_calls, tokens, seconds

class AuditLog:                         # append-only, thread-safe
    def __init__(self, path: Path | None = None) -> None   # optional JSONL file
    def record(self, event: str, **fields: object) -> None  # adds "ts" and "event"
    def events(self) -> tuple[dict, ...]
```

## llm.py

```python
@dataclass(frozen=True)
class LLMReply:
    text: str
    prompt_tokens: int
    completion_tokens: int

class LLM(Protocol):
    def complete(self, system: str, messages: Sequence[Mapping[str, str]]) -> LLMReply: ...

class LLMError(Exception): ...
def parse_json_reply(text: str) -> dict   # first balanced {...}; tolerates ```json fences and prose; ValueError otherwise
def estimate_tokens(text: str) -> int     # max(1, len(text) // 4)
class ScriptedLLM: ...                    # deterministic brain, see below
@dataclass(frozen=True)
class OpenAICompatLLM:
    base_url: str
    model: str
    api_key_env: str | None = None
    timeout: float = 60.0
    json_mode: bool = True
    thinking: bool | None = None     # None: send nothing; False/True: send {"thinking": {"type": "disabled"/"enabled"}}
def make_llm(spec: str, seed: int = 0, error_rate: float = 0.0) -> LLM
    # "scripted" | "deepseek" | "deepseek:<model>" | "ollama:<model>"
```
`OpenAICompatLLM.complete`: POST `{base_url}/chat/completions` with system + messages,
temperature 0.2, `response_format={"type": "json_object"}` when json_mode, and the `thinking`
field when set; Bearer key read from `os.environ[api_key_env]` at call time (LLMError if missing);
usage tokens from the response or estimated. Presets: deepseek -> base `https://api.deepseek.com`,
model `deepseek-flash`, key env `DEEPSEEK_API_KEY`, thinking=False (non-thinking mode is faster and
cheaper for short JSON steps); ollama -> base `http://localhost:11434/v1`, no key, thinking=None.

### Agent protocol (all agents, all backends)

Messages are `{"role": "user" | "assistant", "content": str}`. The first user message holds the
task. Every assistant reply must be ONE JSON object:
- tool call: `{"action": "tool", "tool": "<name>", "args": {...}}`
- scout final: `{"action": "final", "findings": [{"host", "kind", "hypothesis", "confidence",
  "evidence": [{"id", "quote"}], "details": {"key": "value"}}]}`
- fixer final: `{"action": "final", "proposals": [{"action", "host", "params": {...}, "reason",
  "evidence": ["<id>", ...]}]}`
After a tool call the runner appends a user message `TOOL_RESULT <name>: <json>` (truncated to
4000 chars). After an invalid reply it appends `ERROR: <reason>. Reply with one JSON object.`
(at most 2 retries, then the agent ends without output).

### ScriptedLLM (offline brain)

`ScriptedLLM(seed: int = 0, error_rate: float = 0.0)`. Role from the system prompt's first line
(`ROLE: scout` / `ROLE: fixer`). Stateless between calls: the next step is derived only from the
messages (which tools were already called and their results). The scout reads `HOST: <name>`
from the first user message and follows a playbook: host_overview -> disk_usage -> read_logs ->
(open_deleted_files | net_info | recent_deploys when the symptoms call for it) -> final.
Diagnosis rules (cite only ids it actually saw in tool results):
"no space left" + inodes >= 99% on a mount -> inode_exhaustion (details mount);
"no space left" + "/" >= 95% + deleted open file -> deleted_open_file (details pid);
"upstream timeout" + mtu > path_mtu -> mtu_mismatch (details path_mtu);
"Killed process" or exited service -> crashed_service (details service);
deploy line followed by app errors -> bad_config_deploy;
"certificate has expired" -> cert_expired; "EXT4-fs error" -> customer_volume_errors (details volume);
nothing -> empty findings.
With probability `error_rate` (seeded by seed + host name) the scout makes one mistake:
either cites a non-existent line id, or reports a plausible wrong kind with real evidence.
The fixer maps kind -> FAULT_ACTION and fills params from finding details.

## agents.py

```python
@dataclass(frozen=True)
class AgentRun:
    agent_id: str
    findings: tuple[Finding, ...]
    proposals: tuple[ActionProposal, ...]
    steps: int
    llm_calls: int
    tokens: int
    error: str | None

SCOUT_SYSTEM: str   # starts with "ROLE: scout"; rules, JSON protocol, tool list
FIXER_SYSTEM: str   # starts with "ROLE: fixer"; rules, JSON protocol, action list

def run_scout(agent_id: str, ticket: Ticket, host: str, focus: str, fleet: Fleet, llm: LLM,
              budget: BudgetTracker, audit: AuditLog, max_steps: int = 8) -> AgentRun
def run_fixer(agent_id: str, ticket: Ticket, findings: Sequence[Finding], fleet: Fleet, llm: LLM,
              budget: BudgetTracker, audit: AuditLog, max_steps: int = 3) -> AgentRun
```
Scouts only use tools from tools.py. Fixer proposals are dropped (and audited) when the action is
unknown, params do not match the spec, or evidence ids are not from the given findings.
Every LLM call is charged to the budget and audited (agent id, tokens), every tool call audited.

## orchestrator.py / report.py

```python
@dataclass(frozen=True)
class SwarmConfig:
    hypothesis_scouts: int = 3        # per host when the scope is small
    small_scope: int = 3              # up to this many hosts -> hypothesis scouts
    parallelism: int = 16
    max_scout_steps: int = 8
    batch_size: int = 10
    budget: BudgetConfig = BudgetConfig()

@dataclass(frozen=True)
class TicketReport:
    ticket: Ticket
    status: str     # resolved_auto | resolved_with_approval | awaiting_approval | partially_resolved | escalated
    root_cause: str | None
    hosts: tuple[str, ...]
    findings: tuple[Finding, ...]
    rejected: tuple[Rejection, ...]
    results: tuple[ActionResult, ...]
    agents: int
    llm_calls: int
    tokens: int
    seconds: float
    notes: tuple[str, ...]

def handle_ticket(ticket: Ticket, fleet: Fleet, llm_factory: Callable[[str], LLM], ladder: Ladder,
                  approver: Approver, config: SwarmConfig, audit: AuditLog) -> tuple[Fleet, TicketReport, Ladder]
```
Flow: (1) scope = hint_hosts plus, when `region` is set, hosts from `fleet_health_scan(region)`.
(2) Plan: scope <= small_scope -> `hypothesis_scouts` scouts per host with focuses
("storage", "network", "services"); otherwise one scout per host. Cap at budget max_agents (note it).
(3) Run scouts concurrently (ThreadPoolExecutor, `parallelism`); each gets its own conversation
and the same immutable fleet snapshot. (4) Verify evidence. (5) Root cause = most common verified
kind (ignore "unknown"); affected hosts = hosts with that kind; none -> escalated.
(6) One fixer run for the root cause. (7) Execute: canary = first proposal; level from
`decide(ladder, action)`; APPROVAL -> ask the approver once per (ticket, action) and reuse the answer
for the rest; DENY -> skip. Canary rolled back -> stop, escalated. Then batches of `batch_size`;
a rollback in a batch stops the rest (partially_resolved). (8) The ladder records **one** result per
(ticket, action) — success only if every execution of that action verified.
(9) BudgetExceeded (budget or kill switch) before any action ran -> escalated with the reason in notes; during the rollout -> no further action runs, partially_resolved with the reason in notes. (10) Before any resolved_* status, every host with a verified fix is re-checked with `host_health`; a host with any remaining problem (even one outside the root cause) makes the ticket partially_resolved, with a note naming the problems.
`report.py`: `render_ticket_report(report) -> str` (markdown: status, root cause, hosts, top 5
evidence quotes with ids, actions table, guardrail counts, cost) and
`render_bench_summary(summary: Mapping[str, object]) -> str`.

## bench.py / cli.py

`run_bench(n_tickets=40, hosts=1000, seed=7, llm="scripted", error_rate=0.1, promote_after=3,
out_dir=None, config=SwarmConfig()) -> dict` — one base fleet; for every ticket inject one fault
into the clean base fleet (immutability makes this cheap): ~20% fleet-wide (20–120 hosts of one
region), the rest 1–2 hosts; customer_volume_errors ~10%. `SimulatedHuman` approver per ticket;
the ladder carries over between tickets. Score each ticket: diagnosis correct, fixed (all truth
hosts healthy), human needed, wrong fixes caught by rollback, rejected claims. Summary: totals and
percentages, agents per ticket (mean, max), LLM calls and tokens per ticket, median seconds,
autonomy curve = share of tickets resolved without a human per block of 10 tickets.
Writes `results.json`, `summary.md`, `audit.jsonl`, `ladder.json` when out_dir is set.

CLI (`python -m incident_swarm`):
- `demo --kind KIND [--affected N] [--hosts 200] [--llm scripted] [--seed 7]` -> ticket report.
- `bench [--tickets 40] [--hosts 1000] [--llm scripted] [--error-rate 0.1] [--seed 7] [--out DIR]`.
- `kinds` -> fault kinds, actions, risk and default level.

## README (T6)

What it is; why (agents do the work, people own the rails); ticket flow diagram; guardrails;
autonomy ladder; fan-out; quick start; bench results pasted from a real run (with the exact
command); using a real model (DeepSeek, Ollama); mapping to real infrastructure (each agent in its
own VM or sandbox, read-only APIs as tools, playbooks with verify/rollback as actions, credentials
injected outside the agent); honest limitations (simulated fleet; the scripted brain tests the
guardrails, not model quality); how to run tests and coverage.
