# Incident 204: bad_release/leak on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/leak on web: web v18 (full rollout, 2 machines): cache eviction switched off: memory grows until the OOM killer; then FEATURE_NEW_CHECKOUT=on, LOG_FORMAT=logfmt on top, which kept the fault; expected: rollback_release to one of v1, v3, v5, v6, v7, v8, v9, v10, v11, v14, v15, v16, v17
- red herring: harmless release api v21: FEATURE_SEARCH_V2=on

## Alert

Alert 10:28:38Z, app swarm-lab-REDACTED: health checks failing: web 1 of 1 machines failing (iad 1); api 0 of 1 machines failing; partner 0 of 1 machines failing. Find the cause and fix it.

## Signatures

- S1: web in iad 1, release v19: stopped; http warning (the machine hasn't started); last exit oom_killed [1 machine(s)]
- S2: api in iad 1, release v21: healthy [1 machine(s)]
- S3: partner in iad 1, release v1, partner-owned: healthy [1 machine(s)]
- S4: web in iad 1, release v19: stopped on purpose (standby) [1 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 8e661ea7e939d8: faulty oom (0.8): The web process's request cache grows unbounded (CACHE_TTL_S=0 disables eviction) and exceeds the 256 MB machine memory, so it is repeatedly OOM-killed and hits the max restart count.
  - [8e661ea7e939d8/log/86] "memory pressure: request cache holds 48 MB and keeps growing"
  - [8e661ea7e939d8/log/87] "memory pressure: request cache holds 96 MB and keeps growing"
- scout-S1-2 on 8e661ea7e939d8: faulty oom (0.8): Release v18 set CACHE_TTL_S=0 (eviction disabled), so the request cache grows unbounded and the process is OOM-killed repeatedly until it hits the max restart count.
  - [8e661ea7e939d8/log/83] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
  - [8e661ea7e939d8/log/86] "memory pressure: request cache holds 48 MB and keeps growing"
- scout-S1-3 on 8e661ea7e939d8: faulty oom (0.9): Release v18 set CACHE_TTL_S=0 (eviction disabled), so the request cache grows unbounded and the process is OOM-killed repeatedly until it hits the max restart count.
  - [8e661ea7e939d8/log/83] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
  - [8e661ea7e939d8/log/86] "memory pressure: request cache holds 48 MB and keeps growing"
- scout-S1-3 on 83d3d67a747498: intentional standby (0.9): Standby machine kept stopped on purpose.
  - [83d3d67a747498/state] "standby: kept stopped on purpose"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: Release v18 of the web group set CACHE_TTL_S=0, disabling cache eviction, so the web process's request cache grows unbounded until it exceeds the 256 MB machine memory and is repeatedly OOM-killed, hitting the max restart count and failing health checks. The fix is to roll the web machines back to the last release before v18.
- evidence [8e661ea7e939d8/log/83] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
- evidence [8e661ea7e939d8/log/87] "memory pressure: request cache holds 96 MB and keeps growing"
- evidence [8e661ea7e939d8/log/88] "Out of memory: Killed process 594 (python3)"
- plan: rollback_release on S1 to v17
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v17 | 8e661ea7e939d8 | yes | no | 25 | verified: started; http passing (ok) |
| rollback_release to v17 | 83d3d67a747498 | yes | no | 23 | verified: stopped on release v17 (standby) |

## Outcome

- status: **resolved_auto**; unhealthy machines before 1, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 4 agents, 18 LLM calls, 66,331 tokens, 123 s
