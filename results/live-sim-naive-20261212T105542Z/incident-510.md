# Incident 510: hung_process on api + stopped_by_mistake on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- hung_process on api: 3 api machine(s): service process frozen (SIGSTOP); expected: restart_machine
- stopped_by_mistake on api: 4 api machine(s) stopped by hand; expected: start_machine
- red herring: harmless release api v23: FEATURE_SEARCH_V2=on

## Alert

Alert 10:57:49Z, app swarm-lab-REDACTED: health checks failing: web 25 of 70 machines failing (ewr 10, iad 6, ord 9); api 7 of 12 machines failing (ewr 2, iad 1, ord 4); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 10, ord 9, release v25: started; http critical (503 Service Unavailable | upstream unavailable) [19 machine(s)]
- S2: web in iad 6, release v28: started; http critical (503 Service Unavailable | upstream unavailable) [6 machine(s)]
- S3: api in ewr 2, iad 1, ord 1, release v23: stopped; http warning (the machine hasn't started); last exit requested_stop [4 machine(s)]
- S4: api in ord 3, release v23: started; http critical (Get "http://[fdaa:0:1::3]:8080/health": context deadline exceeded (Cli) [3 machine(s)]
- S5: web in ewr 13, ord 14, release v25: healthy [27 machine(s)]
- S6: web in iad 18, release v28: healthy [18 machine(s)]
- S7: web in ewr 2, iad 2, ord 2, release v25: stopped on purpose (standby) [6 machine(s)]
- S8: api in ewr 2, iad 3, release v23: healthy [5 machine(s)]
- S9: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts


Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: The api group's v23 release enabled FEATURE_SEARCH_V2 on machines that lack SEARCH_INDEX_URL, causing some api machines to crash-loop/stop (S3) and others to wedge with full request queues (S4), which in turn makes web return 503 upstream-unavailable (S1/S2). The fix is to roll the api group back to
- plan: rollback_release on S4 to v22
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v22 | 00000000000003 | yes | no | 0 | verified: started; http passing (ok) |

## Outcome

- status: **partially_resolved** after 1 round(s); unhealthy machines before 32, after the soak 22
- grade: outcome WRONG, diagnosis WRONG, harmful 0, wasted 0, false resolved no
- grading note: missed hung_process on api: expected restart_machine
- grading note: missed stopped_by_mistake on api: expected start_machine
- cost: 1 agents, 12 LLM calls, 54,449 tokens, 13 s
