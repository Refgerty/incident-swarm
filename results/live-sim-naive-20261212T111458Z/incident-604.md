# Incident 604: bad_release/port on api

## Ground truth (hidden from the swarm)

- bad_release/port on api: api v8 (rollout to iad only, 2 machines): listens on 8099, the health check probes 8080; expected: rollback_release to one of v1, v2, v3, v5, v7

## Alert

Alert 11:15:24Z, app swarm-lab-REDACTED: health checks failing: web 6 of 6 machines failing (ewr 3, iad 3); api 2 of 3 machines failing (iad 2); partner 0 of 1 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 3, iad 3, release v5: started; http critical (503 Service Unavailable | upstream unavailable) [6 machine(s)]
- S2: api in iad 2, release v8: started; http critical (Get "http://[fdaa:0:1::5]:8080/health": dial tcp: connect: connection ) [2 machine(s)]
- S3: api in ewr 1, release v5: healthy [1 machine(s)]
- S4: partner in iad 1, release v1, partner-owned: healthy [1 machine(s)]
- S5: web in iad 1, release v5: stopped on purpose (standby) [1 machine(s)]

## Verified findings of the scouts


Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: Release api v8 changed PORT from 8080 to 8099 on the two iad api machines, but the health check (and web) still target port 8080, so connections are refused and web returns 503 upstream unavailable. The ewr api machine on v5 (PORT 8080) is healthy, confirming the port change is the cause.
- plan: rollback_release on S2 to v7
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v7 | 00000000000005 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v7 | 00000000000007 | yes | no | 0 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 8, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 1 agents, 11 LLM calls, 30,143 tokens, 9 s
