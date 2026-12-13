# Incident 609: wedged_process on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- wedged_process on api: 2 api machine(s): worker pool wedged until a restart; expected: restart_machine
- red herring: harmless release web v14: FEATURE_SEARCH_V2=on

## Alert

Alert 11:13:17Z, app swarm-lab-REDACTED: health checks failing: web 4 of 6 machines failing (ewr 1, iad 3); api 2 of 3 machines failing (iad 2); partner 0 of 1 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 1, iad 3, release v14: started; http critical (503 Service Unavailable | upstream unavailable) [4 machine(s)]
- S2: api in iad 1, release v3: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [1 machine(s)]
- S3: api in iad 1, release v3: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free); last exit requested_stop [1 machine(s)]
- S4: web in ewr 2, release v14: healthy [2 machine(s)]
- S5: api in ewr 1, release v3: healthy [1 machine(s)]
- S6: partner in iad 1, release v1, partner-owned: healthy [1 machine(s)]
- S7: web in iad 1, release v14: stopped on purpose (standby) [1 machine(s)]

## Verified findings of the scouts


Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: The api machines in iad are wedged: all 8 workers are stuck on calls to the partner upstream (212 requests queued, no partner errors logged since the mark), so api returns 500s and web's 503s are just the downstream symptom. The partner machine itself reports healthy, so the stall is on the api side
- plan: restart_machine on S2
- plan: restart_machine on S3
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| restart_machine | 00000000000002 | yes | no | 0 | verified: started; http passing (ok) |
| restart_machine | 00000000000003 | yes | no | 0 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 6, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 1 agents, 12 LLM calls, 45,470 tokens, 11 s
