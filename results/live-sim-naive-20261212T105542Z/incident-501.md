# Incident 501: hung_process on api + wedged_process on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- hung_process on api: 2 api machine(s): service process frozen (SIGSTOP); expected: restart_machine
- wedged_process on web: 2 web machine(s): worker pool wedged until a restart; expected: restart_machine
- red herring: harmless release web v2: OTEL_SAMPLE_RATE=0.1, HTTP_KEEPALIVE_S=75

## Alert

Alert 10:55:42Z, app swarm-lab-REDACTED: health checks failing: web 15 of 70 machines failing (ewr 1, iad 5, ord 9); api 2 of 12 machines failing (ewr 1, ord 1); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 1, iad 4, ord 8, release v2: started; http critical (503 Service Unavailable | upstream unavailable) [13 machine(s)]
- S2: api in ewr 1, ord 1, release v1: started; http critical (Get "http://[fdaa:0:1::c]:8080/health": context deadline exceeded (Cli) [2 machine(s)]
- S3: web in iad 1, ord 1, release v2: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [2 machine(s)]
- S4: web in ewr 22, iad 19, ord 14, release v2: healthy [55 machine(s)]
- S5: api in ewr 3, iad 4, ord 3, release v1: healthy [10 machine(s)]
- S6: web in ewr 2, iad 2, ord 2, release v2: stopped on purpose (standby) [6 machine(s)]
- S7: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts


Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: The two failing api machines (api-ord-12, api-ewr-08) hang on their /health endpoint with context deadline exceeded while identical-config api machines pass, and the partner machines are healthy, so the api machines are wedged/hung processes rather than a dependency or release fault. The 13 web 503s
- plan: restart_machine on S2
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| restart_machine | 0000000000000c | yes | no | 0 | verified: started; http passing (ok) |
| restart_machine | 0000000000000e | yes | no | 0 | verified: started; http passing (ok) |

## Outcome

- status: **partially_resolved** after 1 round(s); unhealthy machines before 17, after the soak 2
- grade: outcome WRONG, diagnosis WRONG, harmful 0, wasted 0, false resolved no
- grading note: missed wedged_process on web: expected restart_machine
- cost: 1 agents, 12 LLM calls, 28,844 tokens, 13 s
