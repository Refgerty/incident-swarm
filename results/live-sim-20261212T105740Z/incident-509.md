# Incident 509: hung_process on api + bad_release/bad_upstream on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- hung_process on api: 3 api machine(s): service process frozen (SIGSTOP); expected: restart_machine
- bad_release/bad_upstream on web: web v26 (rollout to iad only, 24 machines): upstream changed to http://apis.process.swarm-lab-REDACTED.internal:8080, where nothing answers; then FEATURE_SEARCH_V2=on, HTTP_KEEPALIVE_S=30 on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v6, v7, v8, v9, v12, v13, v16, v17, v20, v23, v24, v25
- red herring: harmless release api v20: FEATURE_NEW_CHECKOUT=off

## Alert

Alert 11:01:16Z, app swarm-lab-REDACTED: health checks failing: web 32 of 70 machines failing (ewr 3, iad 24, ord 5); api 3 of 12 machines failing (ewr 2, ord 1); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in iad 24, release v27: started; http critical (503 Service Unavailable | upstream unavailable) [24 machine(s)]
- S2: web in ewr 3, ord 5, release v25: started; http critical (503 Service Unavailable | upstream unavailable) [8 machine(s)]
- S3: api in ewr 2, ord 1, release v20: started; http critical (Get "http://[fdaa:0:1::7]:8080/health": context deadline exceeded (Cli) [3 machine(s)]
- S4: web in ewr 20, ord 18, release v25: healthy [38 machine(s)]
- S5: api in ewr 2, iad 4, ord 3, release v20: healthy [9 machine(s)]
- S6: web in ewr 2, iad 2, ord 2, release v25: stopped on purpose (standby) [6 machine(s)]
- S7: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 0000000000000f: faulty bad_upstream (0.9): Release v26 changed UPSTREAM to the misspelled host 'apis.process.swarm-lab-REDACTED.internal', which does not resolve, so web returns 503 upstream unavailable.
  - [0000000000000f/log/86] "upstream http://apis.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -2] Name does not resolve"
  - [0000000000000f/log/89] "listening on [::]:8080, upstream http://apis.process.swarm-lab-REDACTED.internal:8080"
- scout-S1-2 on 00000000000011: faulty bad_upstream (0.9), cause from web: Release v26 changed UPSTREAM to the unresolvable host apis.process.swarm-lab-REDACTED.internal (should be api.process...), so every request fails with 'Name does not resolve' and the health check returns 503.
  - [release/web/v26] "UPSTREAM: http://api.process.swarm-lab-REDACTED.internal:8080 -> http://apis.process.swarm-lab-REDACTED.internal:8080"
  - [00000000000011/log/94] "upstream http://apis.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -2] Name does not resolve"
- scout-S2-1 on 00000000000010: symptom dependency_down (0.8), cause from api: Web v25 is fine itself; its upstream api times out, and the failing api machines accept connections but never answer health checks.
  - [00000000000010/log/78] "listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
  - [00000000000010/log/80] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
- scout-S2-2 on 00000000000013: symptom dependency_down (0.6), cause from api: Web v25 itself is fine (listens on 8080, correct upstream) but its upstream api.process...:8080 times out, so the api group it calls is failing.
  - [00000000000013/log/98] "listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
  - [00000000000013/log/99] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
- scout-S3-1 on 00000000000007: faulty hung_process (0.6): After the v20 start at 11:01:16Z the process logged listening on 8080 but then stopped answering: the health check times out awaiting headers and nothing new is logged, so the process is hung.
  - [00000000000007/log/42] "api v20: listening on [::]:8080, upstream http://partner.process.swarm-lab-REDACTED.internal:8080"
  - [00000000000007/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
- scout-S3-1 on 00000000000009: faulty hung_process (0.5): Same signature: started v20, listening, then health check times out awaiting headers with no further logs — the process no longer answers.
  - [00000000000009/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [00000000000009/state] "health checks failing since 11:01:16Z"
- scout-S3-2 on 00000000000009: faulty hung_process (0.6): After release v20 the process logs a normal start and listening on 8080, then logs nothing more while its health check times out awaiting headers: the process no longer answers.
  - [00000000000009/log/43] "listening on [::]:8080, upstream http://partner.process.swarm-lab-REDACTED.internal:8080"
  - [00000000000009/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
- scout-S3-2 on 00000000000007: faulty hung_process (0.5): Same signature: started on v20, listening on 8080, then silent while its health check times out awaiting headers.
  - [00000000000007/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [00000000000007/state] "health checks failing since 11:01:16Z"
- scout-S3-2 on 0000000000000e: faulty hung_process (0.5): Same signature as the other two v20 machines: health check times out awaiting headers with no further logging.
  - [0000000000000e/state] "health checks failing since 11:01:16Z"

Claims sent back by the evidence check: 2

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: Web S1 machines on release v27 have a broken UPSTREAM host (apis. instead of api.) introduced by release v26, so they cannot reach api and return 503; the S2 web machines on v25 fail only because api is down. The api S3 machines on v20 are hung processes (same settings as healthy peers), so they nee
- evidence [release/web/v26] "2026-12-12T11:01:16Z web v26 deployed to 24 machine(s): UPSTREAM: http://api.process.swarm-lab-REDACTED.internal:8080 -> http"
- evidence [0000000000000f/env/UPSTREAM] "setting UPSTREAM=http://apis.process.swarm-lab-REDACTED.internal:8080"
- evidence [00000000000011/log/94] "11:01:16 ERROR web v26: upstream http://apis.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -2] Name does not resolv"
- evidence [00000000000010/log/78] "11:01:16 INFO  web v25: listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
- plan: rollback_release on S1 to v25
- plan: restart_machine on S3
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| restart_machine | 00000000000007 | yes | no | 0 | verified: started; http passing (ok) |
| restart_machine | 00000000000009 | yes | no | 0 | verified: started; http passing (ok) |
| restart_machine | 0000000000000e | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v25 | 0000000000000f | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v25 | 00000000000011 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v25 | 00000000000017 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v25 | 00000000000018 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v25 | 0000000000001d | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v25 | 0000000000001f | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v25 | 00000000000023 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v25 | 00000000000024 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v25 | 00000000000025 | yes | no | 0 | verified: started; http passing (ok) |

... and 15 more (15 verified)

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 35, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 54 LLM calls, 257,567 tokens, 21 s
