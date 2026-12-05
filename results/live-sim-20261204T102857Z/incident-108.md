# Incident 108: bad_release/missing_setting on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/missing_setting on web: web v19 (full rollout, 918 machines): renamed SESSION_KEY_REF to SESSION_KEY_URI; the code still reads SESSION_KEY_REF; then FEATURE_SEARCH_V2=on, FEATURE_NEW_CHECKOUT=on on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v4, v7, v8, v9, v12, v13, v14, v15, v18
- red herring: harmless release api v12: RATE_LIMIT_RPS=500, HTTP_KEEPALIVE_S=30

## Alert

Alert 10:31:25Z, app swarm-lab-REDACTED: health checks failing: web 900 of 900 machines failing (ewr 225, fra 225, iad 225, ord 225); api 0 of 80 machines failing; partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 225, fra 225, iad 225, ord 225, release v20: stopped; http warning (the machine hasn't started) [900 machine(s)]
- S2: api in ewr 20, fra 20, iad 20, ord 20, release v12: healthy [80 machine(s)]
- S3: web in ewr 5, fra 4, iad 5, ord 4, release v20: stopped on purpose (standby) [18 machine(s)]
- S4: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 00000000000052: faulty missing_setting (0.9): Release v19 unset SESSION_KEY_REF (renaming it to SESSION_KEY_URI), but the app requires SESSION_KEY_REF, so it fatally refuses to start and the machine stays stopped.
  - [00000000000052/log/47] "FATAL: required setting SESSION_KEY_REF is not set; refusing to start"
  - [00000000000052/env/REQUIRED_SETTINGS] "REQUIRED_SETTINGS=SESSION_KEY_REF,UPSTREAM"
- scout-S1-2 on 00000000000053: faulty missing_setting (0.9): Release v19 unset SESSION_KEY_REF (renaming it to SESSION_KEY_URI), but the app still requires SESSION_KEY_REF, so it refuses to start and the machine stays stopped.
  - [00000000000053/log/44] "FATAL: required setting SESSION_KEY_REF is not set; refusing to start"
  - [00000000000053/env/REQUIRED_SETTINGS] "REQUIRED_SETTINGS=SESSION_KEY_REF,UPSTREAM"
- scout-S1-3 on 00000000000054: faulty bad_release (0.9): Release v19/v20 renamed SESSION_KEY_REF to SESSION_KEY_URI, but the app requires SESSION_KEY_REF, so it refuses to start and the machine stays stopped.
  - [00000000000054/log/54] "FATAL: required setting SESSION_KEY_REF is not set; refusing to start"
  - [00000000000054/env/REQUIRED_SETTINGS] "REQUIRED_SETTINGS=SESSION_KEY_REF,UPSTREAM"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: Release v19 renamed the required setting SESSION_KEY_REF to SESSION_KEY_URI, but the web app still requires SESSION_KEY_REF, so it fatally refuses to start and stays stopped; v20 kept the bad change. The fix is to roll the S1 web machines back to the last release before v19, which is v18.
- evidence [00000000000052/log/47] "FATAL: required setting SESSION_KEY_REF is not set; refusing to start"
- evidence [00000000000052/env/REQUIRED_SETTINGS] "REQUIRED_SETTINGS=SESSION_KEY_REF,UPSTREAM"
- evidence [release/web/v19] "SESSION_KEY_REF: vault://web/session-key -> (unset)"
- plan: rollback_release on S1 to v18
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v18 | 00000000000052 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v18 | 00000000000053 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v18 | 00000000000054 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v18 | 00000000000056 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v18 | 00000000000057 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v18 | 00000000000058 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v18 | 00000000000059 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v18 | 0000000000005a | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v18 | 0000000000005b | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v18 | 0000000000005c | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v18 | 0000000000005d | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v18 | 0000000000005e | yes | no | 0 | verified: started; http passing (ok) |

... and 906 more (906 verified)

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 900, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 4 agents, 15 LLM calls, 54,791 tokens, 9 s
