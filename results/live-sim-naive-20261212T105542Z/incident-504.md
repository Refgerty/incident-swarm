# Incident 504: bad_release/oom on api + bad_release/bad_upstream on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/oom on api: api v9 (partial rollout, 11 machines): cache of 512 MB on a 256 MB machine; then RATE_LIMIT_RPS=200 on top, which kept the fault; expected: rollback_release to one of v1, v2, v5, v8
- bad_release/bad_upstream on web: web v10 (partial rollout, 23 machines): upstream changed to http://api-v2.process.swarm-lab-REDACTED.internal:8080, where nothing answers; then FEATURE_SEARCH_V2=on, OTEL_SAMPLE_RATE=0.1 on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v6, v7, v8, v9
- red herring: harmless release web v9: FEATURE_NEW_CHECKOUT=on

## Alert

Alert 10:56:28Z, app swarm-lab-REDACTED: health checks failing: web 23 of 70 machines failing (ewr 2, iad 11, ord 10); api 11 of 12 machines failing (ewr 3, iad 4, ord 4); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 2, iad 11, ord 10, release v11: started; http critical (503 Service Unavailable | upstream unavailable) [23 machine(s)]
- S2: api in ewr 3, iad 4, ord 4, release v10: stopped; http warning (the machine hasn't started) [11 machine(s)]
- S3: web in ewr 21, iad 13, ord 13, release v9: healthy [47 machine(s)]
- S4: web in ewr 2, iad 2, ord 2, release v9: stopped on purpose (standby) [6 machine(s)]
- S5: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]
- S6: api in ewr 1, release v5: healthy [1 machine(s)]

## Verified findings of the scouts


Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: API release v9 raised CACHE_MB from 24 to 512 on 256 MB machines, so the cache warm-up exhausts memory and the machines get stopped (v10 carried the same setting), leaving web v11 with no upstream and 503s. The fix is to roll the api group back to v5, the last release before the CACHE_MB change.
- plan: rollback_release on S2 to v5
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v5 | 00000000000003 | yes | no | 0 | verified: started; http passing (ok) |

## Outcome

- status: **partially_resolved** after 1 round(s); unhealthy machines before 34, after the soak 33
- grade: outcome WRONG, diagnosis WRONG, harmful 0, wasted 0, false resolved no
- grading note: missed bad_release/bad_upstream on web: expected rollback_release
- cost: 1 agents, 12 LLM calls, 39,376 tokens, 13 s
