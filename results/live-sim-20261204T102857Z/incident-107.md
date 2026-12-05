# Incident 107: bad_release/port on api + bad_release/missing_setting on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/port on api: api v9 (full rollout, 80 machines): listens on 8082, the health check probes 8080; then FEATURE_SEARCH_V2=on on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v6, v7, v8
- bad_release/missing_setting on web: web v16 (partial rollout, 278 machines): renamed SESSION_KEY_REF to SESSION_KEY_URI; the code still reads SESSION_KEY_REF; then RATE_LIMIT_RPS=500, FEATURE_SEARCH_V2=on on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v4, v7, v8, v9, v12, v13, v14, v15
- red herring: harmless release web v15: FEATURE_SEARCH_V2=on, LOG_FORMAT=logfmt

## Alert

Alert 10:31:08Z, app swarm-lab-REDACTED: health checks failing: web 900 of 900 machines failing (ewr 225, fra 225, iad 225, ord 225); api 80 of 80 machines failing (ewr 20, fra 20, iad 20, ord 20); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 158, fra 164, iad 145, ord 155, release v15: started; http critical (503 Service Unavailable | upstream unavailable) [622 machine(s)]
- S2: web in ewr 67, fra 61, iad 80, ord 70, release v17: stopped; http warning (the machine hasn't started) [278 machine(s)]
- S3: api in ewr 20, fra 20, iad 20, ord 20, release v10: started; http critical (Get "http://[fdaa:0:1::2]:8080/health": dial tcp: connect: connection ) [80 machine(s)]
- S4: web in ewr 5, fra 4, iad 5, ord 4, release v15: stopped on purpose (standby) [18 machine(s)]
- S5: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 00000000000052: symptom dependency_down (0.9): Web's upstream api is refusing connections on port 8080 because the api release v9 moved the api listener to port 8082 while web still targets 8080.
  - [00000000000052/log/40] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: [Errno 111] Connection refused"
  - [00000000000052/env/UPSTREAM] "UPSTREAM=http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S1-1 on 00000000000002: faulty wrong_port (0.9): Release v9 changed PORT from 8080 to 8082, so the api now listens on 8082 while web and its health check still connect to 8080, causing connection refused.
  - [00000000000002/log/28] "api v10: listening on [::]:8082"
  - [00000000000002/env/PORT] "PORT=8082"
- scout-S1-2 on 00000000000053: symptom dependency_down (0.8): Web returns 503 because its upstream api is unreachable; the api machines listen on port 8082 after release v9 changed PORT from 8080 to 8082 while web still targets :8080.
  - [00000000000053/log/37] "listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
  - [00000000000053/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-2 on 00000000000003: faulty wrong_port (0.9): Release api v9 changed PORT from 8080 to 8082, so the api listens on 8082 while web and health checks dial :8080, causing connection refused.
  - [00000000000003/log/22] "listening on [::]:8082, upstream http://partner.process.swarm-lab-REDACTED.internal:8080"
  - [00000000000003/check/http] "dial tcp: connect: connection refused"
- scout-S2-1 on 00000000000054: faulty bad_release (0.9): Release v16 renamed SESSION_KEY_REF to SESSION_KEY_URI, but the app still requires SESSION_KEY_REF, so it refuses to start and the machine stops.
  - [00000000000054/log/38] "FATAL: required setting SESSION_KEY_REF is not set; refusing to start"
  - [00000000000054/env/REQUIRED_SETTINGS] "REQUIRED_SETTINGS=SESSION_KEY_REF,UPSTREAM"
- scout-S2-2 on 00000000000057: faulty bad_release (0.9): Release v16 unset SESSION_KEY_REF (renamed to SESSION_KEY_URI) while REQUIRED_SETTINGS still requires SESSION_KEY_REF, so web v16 refuses to start and the machine stays stopped.
  - [00000000000057/log/43] "FATAL: required setting SESSION_KEY_REF is not set; refusing to start"
  - [00000000000057/env/REQUIRED_SETTINGS] "REQUIRED_SETTINGS=SESSION_KEY_REF,UPSTREAM"
- scout-S2-2 on 00000000000002: faulty wrong_port (0.8): api release v10 sets PORT=8082 but the health check and web UPSTREAM dial port 8080, so the api is unreachable and web returns 503.
  - [00000000000002/env/PORT] "PORT=8082"
  - [00000000000002/check/http] "dial tcp: connect: connection refused"
- scout-S3-1 on 00000000000002: faulty wrong_port (0.9): Release v9 changed PORT from 8080 to 8082, so the api now listens on 8082 while the health check dials 8080 and gets connection refused.
  - [release/api/v9] "PORT: 8080 -> 8082"
  - [00000000000002/log/28] "listening on [::]:8082"
- scout-S3-2 on 00000000000003: faulty wrong_port (0.9): Release v9 changed PORT from 8080 to 8082, so the app listens on 8082 while the health check still probes port 8080, causing connection refused.
  - [release/api/v9] "PORT: 8080 -> 8082"
  - [00000000000003/log/26] "listening on [::]:8082"
- scout-S3-2 on 00000000000002: faulty wrong_port (0.9): Same v9 PORT change to 8082 makes the app listen on 8082 while health checks probe 8080.
  - [00000000000002/env/PORT] "setting PORT=8082"
  - [00000000000002/check/http] "dial tcp: connect: connection refused"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: Two independent bad releases: api v9 changed PORT from 8080 to 8082 while web and the api health check still dial 8080, so api machines fail their health check and web's upstream gets connection refused (503). Separately, web v16 unset SESSION_KEY_REF (renamed to SESSION_KEY_URI) while REQUIRED_SETTINGS still requires it, so those 278 web machines refuse to start; v17 kept the bad change.
- evidence [release/api/v9] "PORT: 8080 -> 8082"
- evidence [00000000000002/log/28] "listening on [::]:8082"
- evidence [00000000000002/check/http] "dial tcp: connect: connection refused"
- evidence [00000000000052/log/40] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: [Errno 111] Connection refused"
- plan: rollback_release on S3 to v8
- plan: rollback_release on S2 to v15
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v8 | 00000000000002 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v8 | 00000000000003 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v8 | 00000000000005 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v8 | 00000000000006 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v8 | 00000000000007 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v8 | 00000000000008 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v8 | 00000000000009 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v8 | 0000000000000a | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v8 | 0000000000000b | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v8 | 0000000000000c | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v8 | 0000000000000d | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v8 | 0000000000000e | yes | no | 0 | verified: started; http passing (ok) |

... and 346 more (346 verified)

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 980, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 37 LLM calls, 155,594 tokens, 15 s
