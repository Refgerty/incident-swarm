# Incident 608: bad_release/leak on web + wedged_process on api

## Ground truth (hidden from the swarm)

- bad_release/leak on web: web v12 (partial rollout, 1 machines): cache eviction switched off: memory grows until the OOM killer; expected: rollback_release to one of v1, v3, v4, v5, v7, v8, v9, v10, v11
- wedged_process on api: 2 api machine(s): worker pool wedged until a restart; expected: restart_machine

## Alert

Alert 11:12:58Z, app swarm-lab-REDACTED: health checks failing: web 4 of 6 machines failing (ewr 2, iad 2); api 2 of 3 machines failing (ewr 1, iad 1); partner 0 of 1 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 1, iad 1, release v11: started; http critical (503 Service Unavailable | upstream unavailable) [2 machine(s)]
- S2: api in ewr 1, release v9: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [1 machine(s)]
- S3: api in iad 1, release v3: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [1 machine(s)]
- S4: web in ewr 1, release v12: stopped; http warning (the machine hasn't started); last exit oom_killed [1 machine(s)]
- S5: web in iad 1, release v9: started; http critical (503 Service Unavailable | upstream unavailable) [1 machine(s)]
- S6: api in iad 1, release v3: healthy [1 machine(s)]
- S7: partner in iad 1, release v1, partner-owned: healthy [1 machine(s)]
- S8: web in ewr 1, release v9: healthy [1 machine(s)]
- S9: web in iad 1, release v11: healthy [1 machine(s)]
- S10: web in iad 1, release v11: stopped on purpose (standby) [1 machine(s)]

## Verified findings of the scouts


Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: The api machines are exhausting their 8-worker pool (0 free, 212 requests waiting) because requests to the partner upstream hang, and the partner's own machine reports healthy but its logs are not visible to us, so the partner is the likely cause. Web machines fail with 503 upstream unavailable as a
- escalate: The api worker pools are exhausted waiting on the partner service (partner.process.swarm-lab-REDACTED.internal), which we do not own and cannot inspect; a person must contact the partner team to investigate the hanging upstream. Separately, web machine 00000000000004 is stopped after an oom_killed exit o

## Rollout

No actions ran.

## Outcome

- status: **escalated** after 1 round(s); unhealthy machines before 6, after the soak 7
- grade: outcome WRONG, diagnosis WRONG, harmful 0, wasted 0, false resolved no
- grading note: missed bad_release/leak on web: expected rollback_release
- grading note: missed wedged_process on api: expected restart_machine
- cost: 1 agents, 12 LLM calls, 48,044 tokens, 13 s
