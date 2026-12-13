# Incident 506: wedged_process on api + bad_release/leak on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- wedged_process on api: 2 api machine(s): worker pool wedged until a restart; expected: restart_machine
- bad_release/leak on web: web v18 (partial rollout, 19 machines): cache eviction switched off: memory grows until the OOM killer; then RATE_LIMIT_RPS=200 on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v6, v7, v8, v9, v12, v13, v16, v17
- red herring: harmless release web v17: FEATURE_SEARCH_V2=on, OTEL_SAMPLE_RATE=0.25

## Alert

Alert 10:56:55Z, app swarm-lab-REDACTED: health checks failing: web 35 of 70 machines failing (ewr 14, iad 11, ord 10); api 2 of 12 machines failing (ewr 1, ord 1); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 8, iad 7, ord 4, release v19: stopped; http warning (the machine hasn't started) [19 machine(s)]
- S2: web in ewr 6, iad 4, ord 6, release v17: started; http critical (503 Service Unavailable | upstream unavailable) [16 machine(s)]
- S3: api in ewr 1, ord 1, release v5: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [2 machine(s)]
- S4: web in ewr 9, iad 13, ord 13, release v17: healthy [35 machine(s)]
- S5: api in ewr 3, ord 3, release v11: healthy [6 machine(s)]
- S6: web in ewr 2, iad 2, ord 2, release v17: stopped on purpose (standby) [6 machine(s)]
- S7: api in iad 4, release v14: healthy [4 machine(s)]
- S8: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts


Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: Two independent faults: web machines on release v19 (19 machines) are stopped because v19 set RATE_LIMIT_RPS=200 on top of v18's CACHE_TTL_S=0 (eviction disabled), causing unbounded cache growth and memory pressure that wedged them; separately, api machines on release v5 (2 machines) have exhausted 
- plan: rollback_release on S1 to v17
- plan: rollback_release on S3 to v11
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v17 | 00000000000011 | yes | no | 0 | verified: started; http passing (ok) |
- blocked: rollback_release to v11 on 00000000000003: v11 is newer than v5; only roll back to an earlier release
- blocked: rollback_release to v11 on 0000000000000e: v11 is newer than v5; only roll back to an earlier release

## Outcome

- status: **partially_resolved** after 1 round(s); unhealthy machines before 37, after the soak 23
- grade: outcome WRONG, diagnosis WRONG, harmful 0, wasted 0, false resolved no
- grading note: missed wedged_process on api: expected restart_machine
- cost: 1 agents, 12 LLM calls, 53,175 tokens, 14 s
