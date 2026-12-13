# Incident 505: bad_release/leak on api + bad_release/leak on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/leak on api: api v12 (rollout to iad only, 4 machines): cache eviction switched off: memory grows until the OOM killer; then HTTP_KEEPALIVE_S=75 on top, which kept the fault; expected: rollback_release to one of v1, v2, v5, v8, v11
- bad_release/leak on web: web v14 (partial rollout, 40 machines): cache eviction switched off: memory grows until the OOM killer; then RATE_LIMIT_RPS=500 on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v6, v7, v8, v9, v12, v13
- red herring: harmless release web v13: HTTP_KEEPALIVE_S=75, OTEL_SAMPLE_RATE=0.1

## Alert

Alert 10:56:41Z, app swarm-lab-REDACTED: health checks failing: web 40 of 70 machines failing (ewr 13, iad 13, ord 14); api 4 of 12 machines failing (iad 4); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 13, iad 13, ord 14, release v15: stopped; http warning (the machine hasn't started) [40 machine(s)]
- S2: api in iad 4, release v13: stopped; http warning (the machine hasn't started) [4 machine(s)]
- S3: web in ewr 10, iad 11, ord 9, release v13: healthy [30 machine(s)]
- S4: api in ewr 3, ord 3, release v11: healthy [6 machine(s)]
- S5: web in ewr 2, iad 2, ord 2, release v13: stopped on purpose (standby) [6 machine(s)]
- S6: api in ewr 1, ord 1, release v5: healthy [2 machine(s)]
- S7: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts


Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: Web release v14 set CACHE_TTL_S to 0, disabling cache eviction, so the request cache grows unbounded and the 256 MB web machines hit memory pressure and were stopped by flyd (40 machines on v15 failing). The api machines on v13 (4 in iad) are also stopped, but the web failure is clearly caused by th
- plan: rollback_release on S1 to v13
- escalate: The 4 api machines in iad on release v13 are also stopped and need investigation; if they are failing due to a dependency or their own release, a person should decide whether to roll back api or restart them.

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v13 | 0000000000000b | yes | no | 0 | verified: started; http passing (ok) |

## Outcome

- status: **partially_resolved** after 1 round(s); unhealthy machines before 44, after the soak 43
- grade: outcome WRONG, diagnosis WRONG, harmful 0, wasted 0, false resolved no
- grading note: missed bad_release/leak on api: expected rollback_release
- cost: 1 agents, 12 LLM calls, 54,042 tokens, 13 s
