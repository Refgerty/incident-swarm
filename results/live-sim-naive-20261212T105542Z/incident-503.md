# Incident 503: bad_release/leak on api + wedged_process on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/leak on api: api v6 (partial rollout, 1 machines): cache eviction switched off: memory grows until the OOM killer; then LOG_FORMAT=logfmt, OTEL_SAMPLE_RATE=0.25 on top, which kept the fault; expected: rollback_release to one of v1, v2, v5
- wedged_process on api: 3 api machine(s): worker pool wedged until a restart; expected: restart_machine
- red herring: harmless release web v7: HTTP_KEEPALIVE_S=30, FEATURE_SEARCH_V2=on

## Alert

Alert 10:56:09Z, app swarm-lab-REDACTED: health checks failing: web 16 of 70 machines failing (ewr 5, iad 3, ord 8); api 4 of 12 machines failing (ewr 1, iad 1, ord 2); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 5, iad 3, ord 8, release v7: started; http critical (503 Service Unavailable | upstream unavailable) [16 machine(s)]
- S2: api in iad 1, ord 2, release v5: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [3 machine(s)]
- S3: api in ewr 1, release v7: stopped; http warning (the machine hasn't started) [1 machine(s)]
- S4: web in ewr 18, iad 21, ord 15, release v7: healthy [54 machine(s)]
- S5: api in ewr 3, iad 3, ord 2, release v5: healthy [8 machine(s)]
- S6: web in ewr 2, iad 2, ord 2, release v7: stopped on purpose (standby) [6 machine(s)]
- S7: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts


Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: The api v5 release (deployed to all 12 api machines at 10:56:09Z) removed LOG_FORMAT and dropped FRAUD_SCORE_URL from REQUIRED_SETTINGS, and the failing api machines (S2) show worker pools exhausted with 212 requests queued and no upstream/partner errors — the partner is healthy, so the api tier its
- plan: rollback_release on S2 to v4
- plan: rollback_release on S3 to v5
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v4 | 00000000000006 | no | yes | 5 | not verified after 5 s: stopped; http warning (the machine hasn't started) |

## Outcome

- status: **escalated** after 1 round(s); unhealthy machines before 20, after the soak 16
- grade: outcome WRONG, diagnosis WRONG, harmful 0, wasted 1, false resolved no
- grading note: missed wedged_process on api: expected restart_machine
- cost: 1 agents, 12 LLM calls, 41,747 tokens, 19 s
- note: rollout stopped at the api canary: rollback_release to v4 on 00000000000006: not verified after 5 s: stopped; http warning (the machine hasn't started); 3 action(s) not run
