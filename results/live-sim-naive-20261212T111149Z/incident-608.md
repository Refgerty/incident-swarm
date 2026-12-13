# Incident 608: bad_release/leak on web + wedged_process on api

## Ground truth (hidden from the swarm)

- bad_release/leak on web: web v12 (partial rollout, 1 machines): cache eviction switched off: memory grows until the OOM killer; expected: rollback_release to one of v1, v3, v4, v5, v7, v8, v9, v10, v11
- wedged_process on api: 2 api machine(s): worker pool wedged until a restart; expected: restart_machine

## Alert

Alert 11:13:00Z, app swarm-lab-REDACTED: health checks failing: web 4 of 6 machines failing (ewr 2, iad 2); api 2 of 3 machines failing (ewr 1, iad 1); partner 0 of 1 machines failing. Find the cause and fix it.

## Signatures

- S1: api in ewr 1, iad 1, release v3: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [2 machine(s)]
- S2: web in ewr 1, iad 1, release v11: started; http critical (503 Service Unavailable | upstream unavailable) [2 machine(s)]
- S3: web in ewr 1, release v12: stopped; http warning (the machine hasn't started); last exit oom_killed [1 machine(s)]
- S4: web in iad 1, release v9: started; http critical (503 Service Unavailable | upstream unavailable) [1 machine(s)]
- S5: api in iad 1, release v3: healthy [1 machine(s)]
- S6: partner in iad 1, release v1, partner-owned: healthy [1 machine(s)]
- S7: web in ewr 1, release v9: healthy [1 machine(s)]
- S8: web in iad 1, release v11: healthy [1 machine(s)]
- S9: web in iad 1, release v11: stopped on purpose (standby) [1 machine(s)]

## Verified findings of the scouts


Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: The api machines are returning 500 because their worker pool is exhausted (0 of 8 free, 212 queued) — the api v3 release is the current state on all api machines and the failing ones show the same settings as the healthy one, so the exhaustion comes from upstream load/partner behavior rather than a 
- plan: restart_machine on S1
- plan: start_machine on S3
- escalate: api worker pools are exhausted (0/8 free, 212 queued) on v3 with no config difference from the healthy api machine; a person should investigate the api worker/queue saturation and the partner call latency, and confirm whether web machine 00000000000008 (OOM-killed on v12) should be rolled back to v1

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| restart_machine | 00000000000003 | yes | no | 0 | verified: started; http passing (ok) |
| restart_machine | 00000000000006 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000008 | no | no | 5 | not verified after 5 s: stopped; http warning (the machine hasn't started); undo failed: P |

## Outcome

- status: **partially_resolved** after 1 round(s); unhealthy machines before 6, after the soak 1
- grade: outcome WRONG, diagnosis WRONG, harmful 0, wasted 1, false resolved no
- grading note: missed bad_release/leak on web: expected rollback_release
- cost: 1 agents, 12 LLM calls, 40,785 tokens, 17 s
- note: rollout stopped at the web canary: start_machine on 00000000000008: not verified after 5 s: stopped; http warning (the machine hasn't started); undo failed: POST /apps/swarm-lab-REDACTED/machines/00000000000008/stop: HTTP 412 machine not in started state (it is stopped)
