# Incident 610: bad_release/port on api + wedged_process on web

## Ground truth (hidden from the swarm)

- bad_release/port on api: api v13 (full rollout, 3 machines): listens on 8092, the health check probes 8080; then HTTP_KEEPALIVE_S=75 on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v5, v7, v9, v11, v12
- wedged_process on web: 1 web machine(s): worker pool wedged until a restart; expected: restart_machine

## Alert

Alert 11:16:31Z, app swarm-lab-REDACTED: health checks failing: web 6 of 6 machines failing (ewr 3, iad 3); api 3 of 3 machines failing (ewr 1, iad 2); partner 0 of 1 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 3, iad 2, release v15: started; http critical (503 Service Unavailable | upstream unavailable) [5 machine(s)]
- S2: api in ewr 1, iad 2, release v14: started; http critical (Get "http://[fdaa:0:1::5]:8080/health": dial tcp: connect: connection ) [3 machine(s)]
- S3: web in iad 1, release v15: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [1 machine(s)]
- S4: partner in iad 1, release v1, partner-owned: healthy [1 machine(s)]
- S5: web in iad 1, release v15: stopped on purpose (standby) [1 machine(s)]

## Verified findings of the scouts


Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: The api machines are listening on port 8092 (release v13 changed PORT 8080 -> 8092, carried into v14), but health checks and web's upstream target port 8080, so connections are refused and web returns 503. The fix is to roll the api group back to the last release before the PORT change (v12), which 
- plan: rollback_release on S2 to v12
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v12 | 00000000000005 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v12 | 00000000000006 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v12 | 00000000000007 | yes | no | 0 | verified: started; http passing (ok) |

## Outcome

- status: **partially_resolved** after 1 round(s); unhealthy machines before 9, after the soak 1
- grade: outcome WRONG, diagnosis WRONG, harmful 0, wasted 0, false resolved no
- grading note: missed wedged_process on web: expected restart_machine
- cost: 1 agents, 12 LLM calls, 50,794 tokens, 12 s
