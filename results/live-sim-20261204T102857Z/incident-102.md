# Incident 102: bad_release/bad_upstream on api + hung_process on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/bad_upstream on api: api v4 (partial rollout, 30 machines): upstream changed to http://partners.process.swarm-lab-REDACTED.internal:8080, where nothing answers; then HTTP_KEEPALIVE_S=30 on top, which kept the fault; expected: rollback_release to one of v1, v2, v3
- hung_process on api: 2 api machine(s): service process frozen (SIGSTOP); expected: restart_machine
- red herring: harmless release web v2: LOG_FORMAT=logfmt

## Alert

Alert 10:29:21Z, app swarm-lab-REDACTED: health checks failing: web 365 of 900 machines failing (ewr 79, fra 104, iad 89, ord 93); api 32 of 80 machines failing (ewr 8, fra 6, iad 10, ord 8); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 79, fra 104, iad 89, ord 93, release v2: started; http critical (503 Service Unavailable | upstream unavailable) [365 machine(s)]
- S2: api in ewr 7, fra 6, iad 10, ord 7, release v5: started; http critical (503 Service Unavailable | partner unavailable) [30 machine(s)]
- S3: api in ewr 1, ord 1, release v3: started; http critical (Get "http://[fdaa:0:1::18]:8080/health": context deadline exceeded (Cl) [2 machine(s)]
- S4: web in ewr 146, fra 121, iad 136, ord 132, release v2: healthy [535 machine(s)]
- S5: api in ewr 12, fra 14, iad 10, ord 12, release v3: healthy [48 machine(s)]
- S6: web in ewr 5, fra 4, iad 5, ord 4, release v2: stopped on purpose (standby) [18 machine(s)]
- S7: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 00000000000056: symptom dependency_down (0.8): Web v2 returns 503 because its upstream api machines on release v4/v5 point at a misspelled partner host 'partners...' that does not resolve.
  - [00000000000056/log/7] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
  - [00000000000056/env/UPSTREAM] "UPSTREAM=http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S1-1 on 00000000000006: faulty bad_release (0.9): Release api v4 changed UPSTREAM to the misspelled host 'partners.process...' which does not resolve, so api v5 machines cannot reach the healthy partner and return 503.
  - [00000000000006/log/12] "partner API unreachable at http://partners.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
  - [00000000000006/env/UPSTREAM] "UPSTREAM=http://partners.process.swarm-lab-REDACTED.internal:8080"
- scout-S1-2 on 00000000000058: symptom dependency_down (0.8): Web returns 503 because its upstream api machines fail; the api v4 release changed UPSTREAM to the unresolvable host partners.process.swarm-lab-REDACTED.internal.
  - [00000000000058/log/8] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
  - [00000000000058/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-2 on 00000000000006: faulty bad_release (0.9): api v4 release changed UPSTREAM to partners.process.swarm-lab-REDACTED.internal which does not resolve, so the api cannot reach the partner and returns 503.
  - [00000000000006/log/12] "partner API unreachable at http://partners.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
  - [00000000000006/env/UPSTREAM] "UPSTREAM=http://partners.process.swarm-lab-REDACTED.internal:8080"
- scout-S2-1 on 00000000000006: faulty bad_release (0.9): Release v4 changed UPSTREAM to the misspelled host 'partners.process...' which does not resolve, so the api cannot reach the partner and returns 503.
  - [release/api/v4] "UPSTREAM: http://partner.process.swarm-lab-REDACTED.internal:8080 -> http://partners.process.swarm-lab-REDACTED.internal:8080"
  - [00000000000006/log/12] "partner API unreachable at http://partners.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
- scout-S2-2 on 00000000000008: faulty bad_release (0.9): Release v4 changed UPSTREAM to the misspelled host 'partners.process.swarm-lab-REDACTED.internal', which does not resolve, so the api cannot reach the partner and returns 503.
  - [release/api/v4] "UPSTREAM: http://partner.process.swarm-lab-REDACTED.internal:8080 -> http://partners.process.swarm-lab-REDACTED.internal:8080"
  - [00000000000008/log/14] "partner API unreachable at http://partners.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
- scout-S3-1 on 00000000000018: faulty hung_process (0.4): The api v3 process started and bound port 8080 but never answers /health, so the health check times out; the only error in the logs is an earlier v2 broken pipe, and the partner dependency is healthy.
  - [00000000000018/log/10] "api v3: listening on [::]:8080"
  - [00000000000018/check/http] "context deadline exceeded"
- scout-S3-1 on 0000000000003b: faulty hung_process (0.3): Same signature: api v3 started on port 8080 but /health times out, with identical settings to 00000000000018.
  - [0000000000003b/check/http] "context deadline exceeded"
  - [0000000000003b/state] "started, release v3"
- scout-S3-2 on 0000000000003b: symptom dependency_down (0.4): The api machine is healthy and listening on port 8080, but its health check times out because the partner upstream it calls is unreachable from this machine's network path.
  - [0000000000003b/log/10] "api v3: listening on [::]:8080, upstream http://partner.process.swarm-lab-REDACTED.internal:8080"
  - [0000000000003b/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
- scout-S3-2 on 00000000000018: symptom dependency_down (0.4): Same as 3b: api v3 is up and listening on 8080 but the health check times out reaching the partner upstream.
  - [00000000000018/log/10] "api v3: listening on [::]:8080, upstream http://partner.process.swarm-lab-REDACTED.internal:8080"
  - [00000000000018/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: Release api v4 changed UPSTREAM to the misspelled host 'partners.process.swarm-lab-REDACTED.internal' which does not resolve, so api v4/v5 machines return 503 and web machines fail because their upstream api is down. The S3 api v3 machines that time out are a separate hung-process issue on the same release as healthy v3 machines, needing a restart.
- evidence [release/api/v4] "UPSTREAM: http://partner.process.swarm-lab-REDACTED.internal:8080 -> http://partners.process.swarm-lab-REDACTED"
- evidence [00000000000006/log/12] "partner API unreachable at http://partners.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does"
- evidence [00000000000056/log/7] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
- evidence [00000000000018/check/http] "context deadline exceeded"
- plan: rollback_release on S2 to v3
- plan: restart_machine on S3
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v3 | 00000000000006 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v3 | 00000000000008 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v3 | 0000000000000b | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v3 | 0000000000000c | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v3 | 0000000000000d | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v3 | 00000000000010 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v3 | 00000000000017 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v3 | 00000000000019 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v3 | 0000000000001b | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v3 | 0000000000001c | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v3 | 0000000000001d | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v3 | 0000000000001f | yes | no | 0 | verified: started; http passing (ok) |

... and 20 more (20 verified)

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 397, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 43 LLM calls, 117,742 tokens, 14 s
