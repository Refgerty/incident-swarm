# Incident 603: bad_release/leak on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/leak on api: api v6 (rollout to ewr only, 1 machines): cache eviction switched off: memory grows until the OOM killer; expected: rollback_release to one of v1, v2, v3, v5
- red herring: harmless release web v4: RATE_LIMIT_RPS=200

## Alert

Alert 11:15:21Z, app swarm-lab-REDACTED: health checks failing: web 0 of 6 machines failing; api 1 of 3 machines failing (ewr 1); partner 0 of 1 machines failing. Find the cause and fix it.

## Signatures

- S1: api in ewr 1, release v6: stopped; http warning (the machine hasn't started); last exit oom_killed [1 machine(s)]
- S2: web in ewr 3, iad 3, release v4: healthy [6 machine(s)]
- S3: api in iad 2, release v3: healthy [2 machine(s)]
- S4: partner in iad 1, release v1, partner-owned: healthy [1 machine(s)]
- S5: web in iad 1, release v4: stopped on purpose (standby) [1 machine(s)]

## Verified findings of the scouts


Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: api machine 00000000000001 (ewr) was deployed release v6, which set CACHE_TTL_S to 0, disabling cache eviction; the request cache grows unbounded until the 256 MB machine is OOM-killed (exit 137), so it never starts and its health check fails. The other api machines on v3 are healthy, confirming v6 
- plan: rollback_release on S1 to v3
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v3 | 00000000000001 | yes | no | 0 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 1, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 1 agents, 12 LLM calls, 34,343 tokens, 10 s
