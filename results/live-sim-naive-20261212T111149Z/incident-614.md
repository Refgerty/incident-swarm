# Incident 614: bad_release/missing_setting on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/missing_setting on web: web v22 (rollout to iad only, 3 machines): renamed SESSION_KEY_REF to SESSION_KEY_URI; the code still reads SESSION_KEY_REF; expected: rollback_release to one of v1, v3, v4, v5, v7, v8, v9, v10, v11, v13, v14, v15, v16, v17, v18, v19, v21
- red herring: harmless release api v16: OTEL_SAMPLE_RATE=0.1

## Alert

Alert 11:14:11Z, app swarm-lab-REDACTED: health checks failing: web 3 of 6 machines failing (iad 3); api 0 of 3 machines failing; partner 0 of 1 machines failing. Find the cause and fix it.

## Signatures

- S1: web in iad 3, release v22: stopped; http warning (the machine hasn't started); last exit exit_code=78 [3 machine(s)]
- S2: api in ewr 1, iad 2, release v16: healthy [3 machine(s)]
- S3: web in ewr 3, release v19: healthy [3 machine(s)]
- S4: partner in iad 1, release v1, partner-owned: healthy [1 machine(s)]
- S5: web in iad 1, release v21: stopped on purpose (standby) [1 machine(s)]

## Verified findings of the scouts


Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: Release v22 renamed the required setting SESSION_KEY_REF to SESSION_KEY_URI on the 3 iad web machines, so the app refuses to start (exit 78) because REQUIRED_SETTINGS still lists SESSION_KEY_REF. Rolling back to v21 restores the correct setting name and lets the machines start.
- plan: rollback_release on S1 to v21
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v21 | 00000000000004 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v21 | 00000000000007 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v21 | 00000000000009 | yes | no | 0 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 3, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 1 agents, 6 LLM calls, 13,246 tokens, 5 s
