# Incident 509: hung_process on api + bad_release/bad_upstream on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- hung_process on api: 3 api machine(s): service process frozen (SIGSTOP); expected: restart_machine
- bad_release/bad_upstream on web: web v26 (rollout to iad only, 24 machines): upstream changed to http://apis.process.swarm-lab-REDACTED.internal:8080, where nothing answers; then FEATURE_SEARCH_V2=on, HTTP_KEEPALIVE_S=30 on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v6, v7, v8, v9, v12, v13, v16, v17, v20, v23, v24, v25
- red herring: harmless release api v21: FEATURE_NEW_CHECKOUT=off

## Alert

Alert 10:57:36Z, app swarm-lab-REDACTED: health checks failing: web 35 of 70 machines failing (ewr 8, iad 24, ord 3); api 3 of 12 machines failing (ewr 2, ord 1); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in iad 24, release v27: started; http critical (503 Service Unavailable | upstream unavailable) [24 machine(s)]
- S2: web in ewr 8, ord 3, release v25: started; http critical (503 Service Unavailable | upstream unavailable) [11 machine(s)]
- S3: api in ewr 2, ord 1, release v21: started; http critical (Get "http://[fdaa:0:1::8]:8080/health": context deadline exceeded (Cli) [3 machine(s)]
- S4: web in ewr 15, ord 20, release v25: healthy [35 machine(s)]
- S5: api in ewr 2, iad 4, ord 3, release v21: healthy [9 machine(s)]
- S6: web in ewr 2, iad 2, ord 2, release v25: stopped on purpose (standby) [6 machine(s)]
- S7: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts


Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: The api machines that fail (ewr-05, ord-12, ewr-11) are hung: their health endpoint times out even though the process logged 'listening' at 10:57:36Z, and the partner is healthy, so the api process itself is wedged (not a dependency or release-settings fault — the failing and healthy api machines sh
- plan: restart_machine on S3
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| restart_machine | 00000000000008 | yes | no | 0 | verified: started; http passing (ok) |
| restart_machine | 0000000000000c | yes | no | 0 | verified: started; http passing (ok) |
| restart_machine | 0000000000000f | yes | no | 0 | verified: started; http passing (ok) |

## Outcome

- status: **partially_resolved** after 1 round(s); unhealthy machines before 38, after the soak 24
- grade: outcome WRONG, diagnosis WRONG, harmful 0, wasted 0, false resolved no
- grading note: missed bad_release/bad_upstream on web: expected rollback_release
- cost: 1 agents, 13 LLM calls, 62,214 tokens, 13 s
