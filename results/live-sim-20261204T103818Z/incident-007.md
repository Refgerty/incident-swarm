# Incident 7: bad_release/port on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/port on web: web v13 (full rollout, 918 machines): listens on 8099, the health check probes 8080; then LOG_FORMAT=json, FEATURE_NEW_CHECKOUT=on on top, which kept the fault; expected: rollback_release to one of v1, v3, v4, v6, v9, v10, v11, v12
- red herring: harmless release api v9: FEATURE_NEW_CHECKOUT=on

## Alert

Alert 10:40:02Z, app swarm-lab-REDACTED: health checks failing: web 900 of 900 machines failing (ewr 225, fra 225, iad 225, ord 225); api 0 of 80 machines failing; partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 225, fra 225, iad 225, ord 225, release v14: started; http critical (Get "http://[fdaa:0:1::51]:8080/health": dial tcp: connect: connection) [900 machine(s)]
- S2: api in ewr 20, fra 20, iad 20, ord 20, release v9: healthy [80 machine(s)]
- S3: web in ewr 5, fra 4, iad 5, ord 4, release v14: stopped on purpose (standby) [18 machine(s)]
- S4: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 00000000000051: faulty wrong_port (0.9): Release v13 changed PORT from 8080 to 8099, so the app now listens on 8099 while the health check still probes port 8080, causing connection refused.
  - [release/web/v13] "PORT: 8080 -> 8099"
  - [00000000000051/log/94] "listening on [::]:8099"
- scout-S1-2 on 00000000000053: faulty wrong_port (0.9): Release v13 changed PORT from 8080 to 8099, so the app listens on 8099 while the health check dials 8080, giving connection refused.
  - [release/web/v13] "PORT: 8080 -> 8099"
  - [00000000000053/log/99] "web v14: listening on [::]:8099"
- scout-S1-3 on 00000000000054: faulty wrong_port (0.9): Release v13 changed PORT from 8080 to 8099, so the app listens on 8099 while the health check still probes port 8080, causing connection refused.
  - [00000000000054/log/94] "listening on [::]:8099"
  - [00000000000054/check/http] "dial tcp: connect: connection refused"
- scout-S1-3 on 00000000000051: faulty wrong_port (0.8): Same v13 PORT change to 8099 makes the app listen on 8099 while health checks target 8080.
  - [00000000000051/check/http] "dial tcp: connect: connection refused"
  - [00000000000051/env/PORT] "setting PORT=8099"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: Release v13 of the web group changed PORT from 8080 to 8099, so the app listens on 8099 while the health check still probes 8080, causing connection refused on all 900 web machines; v14 kept the bad change. The fix is to roll the web machines back to the last release before v13, i.e. v12.
- evidence [release/web/v13] "PORT: 8080 -> 8099"
- evidence [00000000000051/log/94] "listening on [::]:8099"
- evidence [00000000000051/check/http] "dial tcp: connect: connection refused"
- plan: rollback_release on S1 to v12
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v12 | 00000000000051 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v12 | 00000000000053 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v12 | 00000000000054 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v12 | 00000000000055 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v12 | 00000000000057 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v12 | 00000000000058 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v12 | 00000000000059 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v12 | 0000000000005a | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v12 | 0000000000005b | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v12 | 0000000000005c | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v12 | 0000000000005d | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v12 | 0000000000005e | yes | no | 0 | verified: started; http passing (ok) |

... and 906 more (906 verified)

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 900, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 4 agents, 11 LLM calls, 36,530 tokens, 9 s
