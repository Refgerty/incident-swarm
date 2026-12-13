# Incident 608: bad_release/leak on web + wedged_process on api

## Ground truth (hidden from the swarm)

- bad_release/leak on web: web v12 (partial rollout, 1 machines): cache eviction switched off: memory grows until the OOM killer; expected: rollback_release to one of v1, v3, v4, v5, v7, v8, v9, v10, v11
- wedged_process on api: 2 api machine(s): worker pool wedged until a restart; expected: restart_machine

## Alert

Alert 11:16:06Z, app swarm-lab-REDACTED: health checks failing: web 2 of 6 machines failing (ewr 2); api 2 of 3 machines failing (ewr 1, iad 1); partner 0 of 1 machines failing. Find the cause and fix it.

## Signatures

- S1: api in ewr 1, release v9: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [1 machine(s)]
- S2: api in iad 1, release v7: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [1 machine(s)]
- S3: web in ewr 1, release v12: stopped; http warning (the machine hasn't started); last exit oom_killed [1 machine(s)]
- S4: web in ewr 1, release v11: started; http critical (503 Service Unavailable | upstream unavailable) [1 machine(s)]
- S5: web in ewr 1, iad 3, release v11: healthy [4 machine(s)]
- S6: api in iad 1, release v7: healthy [1 machine(s)]
- S7: partner in iad 1, release v1, partner-owned: healthy [1 machine(s)]
- S8: web in iad 1, release v11: stopped on purpose (standby) [1 machine(s)]

## Verified findings of the scouts


Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: The api machines (ewr-02 on v9 and iad-03 on v7) are exhausting their 8-worker pool with 212 requests waiting, while the identical api-iad-01 on v7 is healthy and the partner is passing — so the api tier is wedged on requests blocked against the partner/upstream, not on a bad release. The web failur
- plan: restart_machine on S1
- plan: restart_machine on S2
- escalate: The api worker pools are wedged with requests blocked on the partner upstream; since api-iad-01 on the same release is healthy, the partner service (which we cannot inspect or act on) is the likely cause. A person should check the partner service's latency/availability and confirm whether the api ma

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| restart_machine | 00000000000006 | yes | no | 0 | verified: started; http passing (ok) |
| restart_machine | 00000000000007 | yes | no | 0 | verified: started; http passing (ok) |

## Outcome

- status: **partially_resolved** after 1 round(s); unhealthy machines before 4, after the soak 1
- grade: outcome WRONG, diagnosis WRONG, harmful 0, wasted 0, false resolved no
- grading note: missed bad_release/leak on web: expected rollback_release
- cost: 1 agents, 12 LLM calls, 47,598 tokens, 12 s
