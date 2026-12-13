# Incident 511: bad_release/oom on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/oom on web: web v30 (full rollout, 76 machines): cache of 900 MB on a 256 MB machine; then OTEL_SAMPLE_RATE=0.25, FEATURE_NEW_CHECKOUT=on on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v6, v7, v8, v9, v12, v13, v16, v17, v20, v23, v24, v25, v28, v29
- red herring: harmless release api v25: RATE_LIMIT_RPS=500, FEATURE_SEARCH_V2=on

## Alert

Alert 10:58:03Z, app swarm-lab-REDACTED: health checks failing: web 70 of 70 machines failing (ewr 23, iad 24, ord 23); api 0 of 12 machines failing; partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 23, iad 24, ord 23, release v31: stopped; http warning (the machine hasn't started) [70 machine(s)]
- S2: api in ewr 4, iad 4, ord 4, release v25: healthy [12 machine(s)]
- S3: web in ewr 2, iad 2, ord 2, release v31: stopped on purpose (standby) [6 machine(s)]
- S4: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts


Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: Release web v30 set CACHE_MB from 16 to 900 on 76 web machines that only have 256 MB of memory, so every web machine is stopped (crash-looping/OOM at startup) and cannot start; the api and partner groups are healthy, so the fault is the web release itself. Rolling web back to the last release before
- plan: rollback_release on S1 to v29
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v29 | 0000000000000b | yes | no | 0 | verified: started; http passing (ok) |

## Outcome

- status: **partially_resolved** after 1 round(s); unhealthy machines before 70, after the soak 69
- grade: outcome WRONG, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 1 agents, 12 LLM calls, 53,905 tokens, 12 s
