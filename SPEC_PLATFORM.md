# SPEC addendum: the platform layer (owned by the manager, do not edit)

SPEC.md still holds. This file adds the layer a hosting platform actually runs on: customer
machines (micro-VMs), the host agent that starts and stops them, a state replica that tells the
proxies where apps run, WireGuard peers of the private network, a machine image cache on the root
filesystem, and hardware errors. It adds five fault kinds that platform teams see every week, the
tools that find them and the actions that fix them. Where this file and SPEC.md disagree, this
file wins. Every existing name, signature and behaviour stays unless this file changes it.

Hard constraints of SPEC.md apply: standard library only, frozen dataclasses, pure functions,
functions under 50 lines, **files under 400 lines**, deterministic for a seed, type hints.

## 1. Model (model.py, done by the manager; do not change it)

- `Machine(id: str, app: str, state: str, volume: str | None = None)`; state is `"started"`,
  `"stopped"` or `"pending"`.
- `Host` gained fields with defaults: `machines=()`, `agent_heartbeat_s=5`, `state_lag_s=0`,
  `wg_peers=()` (tuples `(gateway, seconds since its last handshake)`), `image_cache_bytes=0`,
  `hw_errors=0`, `placement=True`.
- `ActionResult` gained `followup: str = ""`: what a person still has to do after a verified
  action.

## 2. Fleet (fleet.py)

New constants:

```
APP_POOL = 400
MACHINES_PER_WORKER = (4, 12)
STOPPED_SHARE = 0.15
HEARTBEAT_RANGE = (1, 15)
STATE_LAG_RANGE = (0, 5)
HANDSHAKE_RANGE = (5, 120)
IMAGE_CACHE_RANGE = (0.05, 0.20)   # share of the "/" filesystem size
AGENT_STALE_S = 60
STATE_LAG_S = 30
WG_STALE_S = 180
```

`build_fleet(n_hosts, seed)`:

- The existing stream `random.Random(seed)` and everything drawn from it stay **exactly** as now
  (same calls, same order). Existing values (disks, processes, certificates, logs ...) must not
  change: see the fingerprint test in section 7.
- Platform values come from a second, separate stream `random.Random(f"{seed}|platform")`. Draw
  them host by host in index order, after the host's existing fields are built, in this order:
  machines, heartbeat, state lag, peers, image cache.
- Machines: edge hosts (`role == "edge"`) have none. A worker gets
  `randint(*MACHINES_PER_WORKER)` machines. Machine `k` (from 0): id `f"m-{index:04d}-{k:02d}"`
  (`index` is the host index), app `f"app-{rng.randrange(APP_POOL):04d}"`, state `"stopped"` if
  `rng.random() < STOPPED_SHARE` else `"started"`, volume: for `k == 0` the id of the host's
  customer volume disk (a disk with `volume` set) when it has one, else `None`.
- `agent_heartbeat_s = randint(*HEARTBEAT_RANGE)`, `state_lag_s = randint(*STATE_LAG_RANGE)`.
- `wg_peers`: three gateways sorted by name, `f"gw-{region}-1"`, `f"gw-{region}-2"` and
  `f"gw-{next_region}-1"` with `next_region = REGIONS[(REGIONS.index(region) + 1) % len(REGIONS)]`;
  each with `randint(*HANDSHAKE_RANGE)` seconds.
- `image_cache_bytes = int(ROOT_SIZE * uniform(*IMAGE_CACHE_RANGE))`. It is part of the "/" usage
  (always below it, because "/" starts at least 30% used).
- `hw_errors = 0`, `placement = True`.

New helper:

```python
def set_wg_peer(host: Host, peer: str, age_s: int) -> Host:
    """A copy of ``host`` with the handshake age of ``peer`` set; added when missing; sorted by name."""
```

`host_health` additions. The result stays sorted:

- `agent_heartbeat_s > AGENT_STALE_S` gives `"agent_stale"`.
- `state_lag_s > STATE_LAG_S` gives `"state_lag"`.
- Each peer with `age > WG_STALE_S` gives `f"wg_peer_stale:{peer}"`.
- `hw_errors > 0 and placement` gives `"hw_fault"`. A drained host (placement off) is
  quarantined, so it does not count.

A freshly built fleet has no problem on any host.

## 3. Faults (faults.py, platform_faults.py, fault_noise.py)

Move `_NOISE_LINES`, `_noise_entry` and `_with_noise` from faults.py, unchanged, into the new
module `fault_noise.py` as `NOISE_LINES`, `noise_entry` and `with_noise`. faults.py imports them.
The random calls and their order must not change.

`FAULT_KINDS` gets five kinds appended in this order. The existing seven keep their positions.

| kind | action (FAULT_ACTION) | health problem after injection |
|---|---|---|
| `image_cache_full` | `reclaim_images` | `disk_full:/` |
| `host_agent_wedged` | `restart_host_agent` | `agent_stale` |
| `state_lag` | `resync_state` | `state_lag` |
| `wireguard_peer_stale` | `reset_wireguard_peer` | `wg_peer_stale:gw-<host region>-1` |
| `host_hardware_fault` | `drain_host` | `hw_fault` |

The transforms live in `platform_faults.py` as `PLATFORM_TRANSFORMS: dict[str, transform]`. Each
transform is a `(host, rng, now) -> Host` function. The symptoms live there as
`PLATFORM_SYMPTOMS`. faults.py merges both into `_TRANSFORMS` and `_SYMPTOMS`.

Each transform builds its `entries` (`(source, now, text)` tuples) and returns
`append_logs(host, with_noise(rng, now, entries))`. Draw from `rng` exactly in the order written.
Constants:

```
IMAGE_CACHE_FAULT_RANGE = (0.62, 0.70)   # share of the "/" size
ROOT_USED_FAULT_RANGE = (0.96, 0.99)
HEARTBEAT_FAULT_RANGE = (600, 1800)
STATE_LAG_FAULT_RANGE = (300, 900)
HANDSHAKE_FAULT_RANGE = (900, 3600)
HW_ERRORS_RANGE = (3, 12)
```

**image_cache_full**

1. `cache = int(root.size_bytes * uniform(*IMAGE_CACHE_FAULT_RANGE))`, then
   `used = int(root.size_bytes * uniform(*ROOT_USED_FAULT_RANGE))`.
2. Set the "/" disk `used_bytes = used` and `image_cache_bytes = cache`.
3. The first machine with state `"started"` becomes `"pending"`; `app` and `mid` are its app and
   id. Without such a machine: `app = f"app-{rng.randrange(400):04d}"` and there is no `mid`.
4. `digest = f"{rng.getrandbits(48):012x}"`.
5. Entries:
   - `("agent", f"image pull failed for {app}: write /var/lib/images/sha256-{digest}: no space left on device")`;
   - only with a `mid`: `("agent", f"machine {mid} stuck in pending: image unpack failed")`.

**host_agent_wedged**

1. `age = randint(*HEARTBEAT_FAULT_RANGE)`; set `agent_heartbeat_s = age`.
2. Entries:
   - `("agent", f"error: heartbeat overdue, last sent {age}s ago; control loop blocked")`;
   - then `("agent", f"machine {mid} start request timeout after 30s")` for the first machine
     (any state), or `("agent", "machine create request timeout after 30s")` when there is none.

**state_lag**

1. `lag = randint(*STATE_LAG_FAULT_RANGE)`; set `state_lag_s = lag`.
2. `app` is the first machine's app, else `f"app-{rng.randrange(400):04d}"`.
3. Entries:
   - `("state", f"state replica {lag}s behind the cluster; last applied change {lag}s ago")`;
   - `("proxy", f"routing error: app {app} not found in local state")`.

**wireguard_peer_stale**

1. `peer = f"gw-{host.region}-1"`; `age = randint(*HANDSHAKE_FAULT_RANGE)`;
   `host = set_wg_peer(host, peer, age)`.
2. `addr = f"fdaa:0:{rng.randrange(1, 0xffff):x}::2"`.
3. Entries:
   - `("wireguard", f"peer {peer}: handshake failed, last handshake {age}s ago")`;
   - `("app", f"dial tcp [{addr}]:5432: i/o timeout")`.
4. All hosts of a region share the stale peer, as in a real gateway incident.

**host_hardware_fault**

1. `errors = randint(*HW_ERRORS_RANGE)`; set `hw_errors = errors`.
2. `cpu = rng.randrange(64)`, `bank = rng.randrange(4, 24)`, `status = rng.getrandbits(64)`.
3. Entries:
   - `("kernel", f"mce: [Hardware Error]: CPU {cpu}: Machine Check: 0 Bank {bank}: {status:016x}")`;
   - `("kernel", f"mce: [Hardware Error]: {errors} machine check events logged")`.

Every new fault's log lines contain at least one `tools.ERROR_MARKERS` marker, so
`fleet_health_scan` ranks the host. The `app` lines contain neither "error" nor "failed": the
existing bad-config rule must not match them.

Symptoms (`PLATFORM_SYMPTOMS`, two each; never name the kind, the cause or the action):

- image_cache_full:
  - "New machines on the host stay pending and image pulls fail."
  - "Machine creates fail during the image pull; the root filesystem is nearly full."
- host_agent_wedged:
  - "Machine start and stop requests to the host time out."
  - "Machines on the host do not react to API calls; the host looks stuck."
- state_lag:
  - "Requests to recently deployed apps fail with app not found."
  - "The proxy answers app not found for apps that exist."
- wireguard_peer_stale:
  - "Apps on the host cannot reach their databases over the private network."
  - "Private network connections from the host time out while public traffic works."
- host_hardware_fault:
  - "The host logs hardware errors and its machines are unstable."
  - "Machines on the host crash; the kernel reports machine check errors."

## 4. Tools (tools.py)

- `host_overview` adds:
  - `"agent_heartbeat_s"`, `"state_lag_s"`, `"hw_errors"`, `"placement"`;
  - `"machines": {"started": n, "stopped": n, "pending": n, "with_volume": n}`.
- `disk_usage` adds `"image_cache_bytes"` and `"image_cache_pct"`: the percentage of the "/" disk
  size, same rounding as `used_pct`, 0.0 without a "/" disk.
- `net_info` adds `"wg_peers": [{"peer": name, "last_handshake_s": age}, ...]` in host order.
  `mtu` and `path_mtu` stay.
- New tool `list_machines(host)` returns `{"host": name, "count": n, "machines": [{"id", "app",
  "state", "volume"}, ...]}` in host order. Description: "List the machines (micro-VMs) on one
  host with their app, state and volume."
- Update the descriptions of host_overview, disk_usage and net_info so they name the new fields.
  `ERROR_MARKERS` stays as it is.

## 5. Actions (action_spec.py, platform_actions.py, actions.py)

actions.py is close to 400 lines, so split it as follows.

**action_spec.py** gets these, moved unchanged from actions.py:
- `RISK_*`, `Verdict`, `Precheck`, `Apply`, `ActionSpec`;
- the helpers `_lookup` and `_latest_ts`, renamed `lookup_host` and `latest_ts`.

actions.py re-imports them, so `from incident_swarm.actions import RISK_REVERSIBLE, ActionSpec`
keeps working.

`ActionSpec` gains `followup: Followup | None = None`, where
`Followup = Callable[[Fleet, str, Mapping[str, str]], str]`. In `_verify`, a verified result gets
`followup = spec.followup(applied, host, params)` when the spec has one. Refused or rolled-back
results keep `""`.

**platform_actions.py** has the five actions' precheck, apply and followup functions and exports
`PLATFORM_SPECS: tuple[ActionSpec, ...]`. actions.py appends them to its catalog. Constants:
`IMAGE_CACHE_KEEP_RATIO = 0.04`, `FRESH_HEARTBEAT_S = 1`, `FRESH_HANDSHAKE_S = 1`.

Every apply appends one log line with `latest_ts(host)`. Every precheck first checks that the
host exists (`unknown host: ...`).

| action | risk | params | fixes | description |
|---|---|---|---|---|
| reclaim_images | reversible | () | `disk_full` | Delete cached machine images that no machine on the host uses; frees space on /. |
| restart_host_agent | reversible | () | `agent_stale` | Restart the host agent that starts and stops machines. |
| resync_state | reversible | () | `state_lag` | Rebuild the host's state replica from a cluster snapshot. |
| reset_wireguard_peer | reversible | ("peer",) | `wg_peer_stale` | Reset one WireGuard peer of the host so it handshakes again. |
| drain_host | reversible | () | `hw_fault` | Stop placing machines on the host and move its machines without volumes away; machines with local volumes stay for a person. |

**reclaim_images**
- Let `keep = int(root.size_bytes * IMAGE_CACHE_KEEP_RATIO)`.
- Precheck: there is a "/" disk and `image_cache_bytes > keep`, else
  `(False, "image cache is already small")`.
- Apply:
  - `freed = cache - keep`;
  - "/" `used_bytes = max(0, used - freed)`; `image_cache_bytes = keep`;
  - every `"pending"` machine becomes `"started"`;
  - log `("agent", f"images reclaimed: {freed // GIB} GiB freed")`.

**restart_host_agent**
- Apply: `agent_heartbeat_s = FRESH_HEARTBEAT_S`; log `("agent", "agent restarted; heartbeat resumed")`.

**resync_state**
- Apply: `state_lag_s = 0`; log `("state", "state replica resynced from a cluster snapshot")`.

**reset_wireguard_peer**
- Precheck: `peer` is given and is one of the host's peers, else
  `(False, f"host {host} has no WireGuard peer {peer!r}")`.
- Apply: `set_wg_peer(host, peer, FRESH_HANDSHAKE_S)`; log `("wireguard", f"peer {peer}: handshake complete")`.

**drain_host**
- Precheck: `placement` is on, else `(False, f"host {host} is already drained")`.
- Apply:
  - `placement = False`;
  - keep only the machines with a volume;
  - log `("agent", f"drain: placement off, {moved} machines moved, {kept} with volumes stay")`.
- Followup:
  - always `f"repair {host} ({hw_errors} hardware errors), then turn placement back on"`;
  - when machines stay, add `f"; {n} machine(s) with local volumes stay on {host}: {ids}; move
    them together with their owners"`. `ids` is comma-joined in host order.

**reimage_host** (existing) also resets the platform state:
- `agent_heartbeat_s = FRESH_HEARTBEAT_S`;
- `state_lag_s = 0`;
- every peer age to `FRESH_HANDSHAKE_S`;
- `image_cache_bytes = 0`;
- `machines = ()`.

`hw_errors` and `placement` stay, because a reinstall does not repair hardware. Its description
becomes "Reinstall the host with healthy defaults; drops its customer volumes and machines."

## 6. Brain, prompts and benchmark (task T8, not T7)

These come in a later task: scripted diagnosis rules, prompt runbook, bench mix and end-to-end
demos. Do not touch scripted.py, scripted_diagnosis.py, prompts.py, bench.py, orchestrator.py,
cli.py or report.py in T7.

## 7. Fingerprint test (T7)

The core fields of a built fleet must stay byte-identical to the values from before this
addendum. Add this test to tests/test_fleet.py:

```python
import hashlib, json
from dataclasses import asdict

CORE = ("name", "region", "role", "disks", "processes", "services", "mtu", "path_mtu",
        "config_version", "previous_config_version", "cert_days_left", "logs")
FINGERPRINTS = {
    (300, 7): "1bd3bc57d0514a51918a364774d4160fe4429d3b3223029ca7fa93db3b0893da",
    (1000, 7): "55b170005ac3da84cd2dfe5b0f666785d38676207f2ff68177b39b95216630ef",
    (50, 3): "9a23005aa5aabe33e75b64187fe1e3d9d30bb5a30138293359be739cef066730",
}

def _fingerprint(n, seed):
    rows = [{k: asdict(h)[k] for k in CORE} for h in build_fleet(n, seed).hosts]
    return hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()
```

with one parametrized test asserting `_fingerprint(n, seed) == FINGERPRINTS[(n, seed)]`.
