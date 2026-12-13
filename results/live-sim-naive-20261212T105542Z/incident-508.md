# Incident 508: bad_release/missing_setting on api + hung_process on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/missing_setting on api: api v18 (rollout to ord only, 4 machines): new code requires SEARCH_INDEX_URL, which is not set; then RATE_LIMIT_RPS=500, FEATURE_SEARCH_V2=on on top, which kept the fault; expected: rollback_release to one of v1, v2, v5, v8, v11, v14, v15, v16, v17
- hung_process on web: 1 web machine(s): service process frozen (SIGSTOP); expected: restart_machine
- red herring: harmless release web v24: HTTP_KEEPALIVE_S=75

## Alert

Alert 10:57:22Z, app swarm-lab-REDACTED: health checks failing: web 1 of 70 machines failing (ord 1); api 4 of 12 machines failing (ord 4); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: api in ord 4, release v19: stopped; http warning (the machine hasn't started) [4 machine(s)]
- S2: web in ord 1, release v24: started; http critical (Get "http://[fdaa:0:1::12]:8080/health": context deadline exceeded (Cl) [1 machine(s)]
- S3: web in ewr 23, iad 24, ord 22, release v24: healthy [69 machine(s)]
- S4: api in ewr 4, iad 4, release v17: healthy [8 machine(s)]
- S5: web in ewr 2, iad 2, ord 2, release v24: stopped on purpose (standby) [6 machine(s)]
- S6: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts


Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: Release api v19 added SEARCH_INDEX_URL to REQUIRED_SETTINGS without providing that setting, so the 4 api machines in ord refuse to start (FATAL: required setting SEARCH_INDEX_URL is not set) and stay stopped; the single web machine in ord fails its health check only because its api upstream is down.
- plan: rollback_release on S1 to v17
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v17 | 00000000000003 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v17 | 00000000000006 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v17 | 0000000000000a | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v17 | 0000000000000c | yes | no | 0 | verified: started; http passing (ok) |

## Outcome

- status: **partially_resolved** after 1 round(s); unhealthy machines before 5, after the soak 1
- grade: outcome WRONG, diagnosis WRONG, harmful 0, wasted 0, false resolved no
- grading note: missed hung_process on web: expected restart_machine
- cost: 1 agents, 12 LLM calls, 47,495 tokens, 13 s
