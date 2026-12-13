# Incident 502: bad_release/leak on web + bad_release/missing_setting on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/leak on web: web v4 (rollout to ewr only, 23 machines): cache eviction switched off: memory grows until the OOM killer; then RATE_LIMIT_RPS=200 on top, which kept the fault; expected: rollback_release to one of v1, v2, v3
- bad_release/missing_setting on api: api v3 (rollout to ewr only, 4 machines): new code requires FRAUD_SCORE_URL, which is not set; then LOG_FORMAT=json on top, which kept the fault; expected: rollback_release to one of v1, v2
- red herring: harmless release api v2: LOG_FORMAT=json

## Alert

Alert 10:55:55Z, app swarm-lab-REDACTED: health checks failing: web 23 of 70 machines failing (ewr 23); api 4 of 12 machines failing (ewr 4); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 23, release v5: stopped; http warning (the machine hasn't started) [23 machine(s)]
- S2: api in ewr 4, release v4: stopped; http warning (the machine hasn't started) [4 machine(s)]
- S3: web in iad 24, ord 23, release v3: healthy [47 machine(s)]
- S4: api in iad 4, ord 4, release v2: healthy [8 machine(s)]
- S5: web in ewr 2, iad 2, ord 2, release v3: stopped on purpose (standby) [6 machine(s)]
- S6: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts


Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: Two release-introduced faults: web v4 set CACHE_TTL_S=0 (eviction disabled), causing unbounded memory growth and OOM/stop on the 23 ewr web machines, and api v3 added FRAUD_SCORE_URL to REQUIRED_SETTINGS without setting it, so the 4 ewr api machines refuse to start. The web failures are independent 
- plan: rollback_release on S1 to v3
- plan: rollback_release on S2 to v2
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v2 | 00000000000008 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v3 | 00000000000010 | yes | no | 0 | verified: started; http passing (ok) |

## Outcome

- status: **partially_resolved** after 1 round(s); unhealthy machines before 27, after the soak 25
- grade: outcome WRONG, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 1 agents, 13 LLM calls, 48,466 tokens, 14 s
