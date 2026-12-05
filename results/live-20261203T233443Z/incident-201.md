# Incident 201: bad_release/leak on api + bad_release/oom on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/leak on api: api v13 (full rollout, 1 machines): cache eviction switched off: memory grows until the OOM killer; then FEATURE_SEARCH_V2=on on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v4, v5, v6, v9, v10, v12
- bad_release/oom on web: web v12 (full rollout, 1 machines): cache of 900 MB on a 256 MB machine; then OTEL_SAMPLE_RATE=0.1 on top, which kept the fault; expected: rollback_release to one of v1, v3, v5, v6, v7, v8, v9, v10, v11
- red herring: harmless release web v11: HTTP_KEEPALIVE_S=75, LOG_FORMAT=logfmt

## Alert

Alert 23:52:20Z, app swarm-lab-REDACTED: health checks failing: web 1 of 1 machines failing (iad 1); api 1 of 1 machines failing (iad 1); partner 0 of 1 machines failing. Find the cause and fix it.

## Signatures

- S1: api in iad 1, release v14: stopped; http warning (the machine hasn't started); last exit oom_killed [1 machine(s)]
- S2: web in iad 1, release v13: stopped; http warning (the machine hasn't started); last exit oom_killed [1 machine(s)]
- S3: partner in iad 1, release v1, partner-owned: healthy [1 machine(s)]
- S4: web in iad 1, release v11: stopped on purpose (standby) [1 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 8d97914fe1e758: faulty oom (0.8): The api process is repeatedly OOM-killed because its request cache grows unbounded (CACHE_TTL_S=0 disables eviction) and exceeds the 256 MB machine memory, hitting the max restart count.
  - [8d97914fe1e758/log/60] "memory pressure: request cache holds 48 MB and keeps growing"
  - [8d97914fe1e758/log/85] "warming cache: 24 MB, entries expire after 0 s (eviction disabled)"
- scout-S1-2 on 8d97914fe1e758: faulty bad_release (0.8): Release v13 set CACHE_TTL_S=0, disabling cache eviction so the request cache grows unbounded until the 256 MB machine is OOM-killed repeatedly.
  - [release/api/v13] "CACHE_TTL_S: 300 -> 0"
  - [8d97914fe1e758/log/85] "warming cache: 24 MB, entries expire after 0 s (eviction disabled)"
- scout-S1-3 on 8d97914fe1e758: faulty oom (0.8): The api machine is repeatedly OOM-killed because its request cache grows unbounded (CACHE_TTL_S=0 disables eviction) and exceeds the 256 MB memory limit, so it never stays up and its http health check fails.
  - [8d97914fe1e758/log/85] "warming cache: 24 MB, entries expire after 0 s (eviction disabled)"
  - [8d97914fe1e758/log/88] "memory pressure: request cache holds 48 MB and keeps growing"
- scout-S2-1 on 8e661ea7e939d8: faulty oom (0.9): Release v12 raised CACHE_MB from 16 to 900 on a 256 MB machine, so warming the cache immediately exhausts memory and the process is OOM-killed on every restart until the max restart count is hit.
  - [8e661ea7e939d8/log/63] "warming cache: 900 MB, entries expire after 300 s"
  - [8e661ea7e939d8/log/65] "Out of memory: Killed process 595 (python3)"
- scout-S2-2 on 8e661ea7e939d8: faulty oom (0.9): Release v12 raised CACHE_MB from 16 to 900 on a 256 MB machine, so cache warming immediately exhausts memory and the process is OOM-killed on every start until the restart limit is hit.
  - [8e661ea7e939d8/log/63] "warming cache: 900 MB, entries expire after 300 s"
  - [8e661ea7e939d8/log/65] "Out of memory: Killed process 595 (python3)"
- scout-S2-3 on 8e661ea7e939d8: faulty oom (0.9): Release v12 raised CACHE_MB from 16 to 900 on a 256 MB machine, so warming the cache immediately OOM-kills the process on every start until the restart limit is hit.
  - [8e661ea7e939d8/log/63] "warming cache: 900 MB, entries expire after 300 s"
  - [8e661ea7e939d8/log/65] "Out of memory: Killed process 595 (python3)"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: Both web and api are OOM-killed by bad releases that grew the request cache beyond the 256 MB machine: web's v12 raised CACHE_MB to 900, and api's v13 set CACHE_TTL_S=0 disabling eviction. The partner is healthy and only a dependency, so fixing the two releases' machines resolves the cascade.
- evidence [8e661ea7e939d8/log/63] "warming cache: 900 MB, entries expire after 300 s"
- evidence [8e661ea7e939d8/log/65] "Out of memory: Killed process 595 (python3)"
- evidence [8d97914fe1e758/log/85] "warming cache: 24 MB, entries expire after 0 s (eviction disabled)"
- evidence [8d97914fe1e758/log/89] "Out of memory: Killed process 598 (python3)"
- plan: rollback_release on S2 to v11
- plan: rollback_release on S1 to v12
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v12 | 8d97914fe1e758 | yes | no | 25 | verified: started; http passing (ok) |
| rollback_release to v11 | 8e661ea7e939d8 | yes | no | 25 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto**; unhealthy machines before 2, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 31 LLM calls, 115,037 tokens, 257 s
