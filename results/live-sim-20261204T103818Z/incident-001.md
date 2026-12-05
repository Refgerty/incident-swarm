# Incident 1: bad_release/missing_setting on web + bad_release/port on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/missing_setting on web: web v2 (rollout to iad only, 225 machines): renamed SESSION_KEY_REF to SESSION_KEY_URI; the code still reads SESSION_KEY_REF; expected: rollback_release to one of v1
- bad_release/port on api: api v3 (partial rollout, 70 machines): listens on 8081, the health check probes 8080; expected: rollback_release to one of v1, v2
- red herring: harmless release api v2: LOG_FORMAT=logfmt, RATE_LIMIT_RPS=200

## Alert

Alert 10:38:18Z, app swarm-lab-REDACTED: health checks failing: web 815 of 900 machines failing (ewr 200, fra 191, iad 225, ord 199); api 70 of 80 machines failing (ewr 16, fra 19, iad 16, ord 19); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 200, fra 191, ord 199, release v1: started; http critical (503 Service Unavailable | upstream unavailable) [590 machine(s)]
- S2: web in iad 225, release v2: stopped; http warning (the machine hasn't started); last exit exit_code=78 [225 machine(s)]
- S3: api in ewr 16, fra 19, iad 16, ord 19, release v3: started; http critical (Get "http://[fdaa:0:1::2]:8080/health": dial tcp: connect: connection ) [70 machine(s)]
- S4: web in ewr 25, fra 34, ord 26, release v1: healthy [85 machine(s)]
- S5: web in ewr 5, fra 4, iad 5, ord 4, release v1: stopped on purpose (standby) [18 machine(s)]
- S6: api in ewr 4, fra 1, iad 4, ord 1, release v2: healthy [10 machine(s)]
- S7: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 00000000000051: symptom dependency_down (0.8): Web machine fails because its upstream api returns connection refused; the api machines on release v3 listen on port 8081 while the health check and web UPSTREAM target port 8080.
  - [00000000000051/log/4] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: [Errno 111] Connection refused"
  - [00000000000051/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-1 on 00000000000002: faulty wrong_port (0.9): Release v3 changed PORT from 8080 to 8081, so the api listens on 8081 while health checks and callers still target 8080, causing connection refused.
  - [00000000000002/log/9] "api v3: listening on [::]:8081"
  - [00000000000002/check/http] "dial tcp: connect: connection refused"
- scout-S1-2 on 00000000000055: symptom dependency_down (0.9): The web machine's upstream api returns connection refused because api v3 machines listen on port 8081 while health checks and callers target 8080.
  - [00000000000055/log/3] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: [Errno 111] Connection refused"
  - [00000000000055/env/UPSTREAM] "UPSTREAM=http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S1-2 on 00000000000002: faulty wrong_port (0.9): Release v3 changed PORT from 8080 to 8081, so the api listens on 8081 while health checks and web callers still target 8080, causing connection refused.
  - [00000000000002/env/PORT] "PORT=8081"
  - [00000000000002/log/9] "api v3: listening on [::]:8081"
- scout-S2-1 on 00000000000053: faulty bad_release (0.9): Release v2 unset SESSION_KEY_REF (renamed to SESSION_KEY_URI), so the app refuses to start with exit code 78.
  - [00000000000053/log/5] "FATAL: required setting SESSION_KEY_REF is not set; refusing to start"
  - [release/web/v2] "SESSION_KEY_REF: vault://web/session-key -> (unset)"
- scout-S2-2 on 00000000000054: faulty bad_release (0.9): Release v2 unset SESSION_KEY_REF (renaming it to SESSION_KEY_URI), so web v2 refuses to start with exit code 78.
  - [release/web/v2] "SESSION_KEY_REF: vault://web/session-key -> (unset)"
  - [00000000000054/log/4] "FATAL: required setting SESSION_KEY_REF is not set; refusing to start"
- scout-S3-1 on 00000000000002: faulty wrong_port (0.9): Release v3 changed PORT from 8080 to 8081, so the app listens on 8081 while the health check probes port 8080, causing connection refused.
  - [00000000000002/log/9] "api v3: listening on [::]:8081"
  - [00000000000002/check/http] "dial tcp: connect: connection refused"
- scout-S3-2 on 00000000000004: faulty wrong_port (0.9): Release v3 changed PORT from 8080 to 8081, so the app listens on 8081 while the health check still probes port 8080, causing connection refused.
  - [release/api/v3] "PORT: 8080 -> 8081"
  - [00000000000004/log/10] "listening on [::]:8081"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: Two separate bad releases: api v3 changed PORT from 8080 to 8081 so health checks and web callers targeting 8080 get connection refused (S3), and web v2 unset the required SESSION_KEY_REF so those machines refuse to start with exit code 78 (S2). The S1 web failures are only a downstream symptom of the broken api and recover once api is rolled back.
- evidence [00000000000002/env/PORT] "PORT=8081"
- evidence [00000000000002/log/9] "api v3: listening on [::]:8081"
- evidence [00000000000002/check/http] "dial tcp: connect: connection refused"
- evidence [00000000000053/log/5] "FATAL: required setting SESSION_KEY_REF is not set; refusing to start"
- plan: rollback_release on S3 to v2
- plan: rollback_release on S2 to v1
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v2 | 00000000000002 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v2 | 00000000000004 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v2 | 00000000000005 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v2 | 00000000000007 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v2 | 00000000000008 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v2 | 00000000000009 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v2 | 0000000000000a | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v2 | 0000000000000c | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v2 | 0000000000000d | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v2 | 0000000000000e | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v2 | 00000000000011 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v2 | 00000000000012 | yes | no | 0 | verified: started; http passing (ok) |

... and 283 more (283 verified)

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 885, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 33 LLM calls, 83,054 tokens, 14 s
