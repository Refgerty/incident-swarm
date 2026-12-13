# Incident 609: wedged_process on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- wedged_process on api: 2 api machine(s): worker pool wedged until a restart; expected: restart_machine
- red herring: harmless release web v14: FEATURE_SEARCH_V2=on

## Alert

Alert 11:13:11Z, app swarm-lab-REDACTED: health checks failing: web 4 of 6 machines failing (ewr 2, iad 2); api 2 of 3 machines failing (iad 2); partner 0 of 1 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 2, iad 2, release v14: started; http critical (503 Service Unavailable | upstream unavailable) [4 machine(s)]
- S2: api in iad 1, release v3: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [1 machine(s)]
- S3: api in iad 1, release v12: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [1 machine(s)]
- S4: web in ewr 1, iad 1, release v14: healthy [2 machine(s)]
- S5: api in ewr 1, release v12: healthy [1 machine(s)]
- S6: partner in iad 1, release v1, partner-owned: healthy [1 machine(s)]
- S7: web in iad 1, release v14: stopped on purpose (standby) [1 machine(s)]

## Verified findings of the scouts


Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: The api machines in iad (00000000000002 on v3 and 00000000000006 on v12) have all 8 workers stuck waiting on the partner upstream, exhausting the worker pool and returning 500s, which cascades to web 503s; the ewr api machine on the same release v12 is healthy, so the fault is not the release but th
- escalate: The two failing iad api machines (00000000000002, 00000000000006) have their worker pools fully exhausted waiting on the partner service; the partner machine reports healthy but api calls to it are hanging. A person should investigate the partner service / network path from iad to the partner, since

## Rollout

No actions ran.

## Outcome

- status: **escalated** after 1 round(s); unhealthy machines before 6, after the soak 7
- grade: outcome WRONG, diagnosis WRONG, harmful 0, wasted 0, false resolved no
- grading note: missed wedged_process on api: expected restart_machine
- cost: 1 agents, 12 LLM calls, 48,962 tokens, 13 s
