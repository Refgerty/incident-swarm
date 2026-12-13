# Incident 508: bad_release/missing_setting on api + hung_process on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/missing_setting on api: api v17 (rollout to ord only, 4 machines): new code requires SEARCH_INDEX_URL, which is not set; then RATE_LIMIT_RPS=500, FEATURE_SEARCH_V2=on on top, which kept the fault; expected: rollback_release to one of v1, v2, v5, v8, v11, v14, v15, v16
- hung_process on web: 1 web machine(s): service process frozen (SIGSTOP); expected: restart_machine
- red herring: harmless release web v24: HTTP_KEEPALIVE_S=75

## Alert

Alert 11:00:39Z, app swarm-lab-REDACTED: health checks failing: web 1 of 70 machines failing (ord 1); api 4 of 12 machines failing (ord 4); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: api in ord 4, release v18: stopped; http warning (the machine hasn't started) [4 machine(s)]
- S2: web in ord 1, release v24: started; http critical (Get "http://[fdaa:0:1::12]:8080/health": context deadline exceeded (Cl) [1 machine(s)]
- S3: web in ewr 23, iad 24, ord 22, release v24: healthy [69 machine(s)]
- S4: api in ewr 4, iad 4, release v16: healthy [8 machine(s)]
- S5: web in ewr 2, iad 2, ord 2, release v24: stopped on purpose (standby) [6 machine(s)]
- S6: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]
- R2.S1: web in ord 1, release v24: started; http critical (Get "http://[fdaa:0:1::12]:8080/health": context deadline exceeded (Cl) [1 machine(s)]
- R2.S2: web in ewr 23, iad 24, ord 22, release v24: healthy [69 machine(s)]
- R2.S3: api in ewr 4, iad 4, ord 4, release v16: healthy [12 machine(s)]
- R2.S4: web in ewr 2, iad 2, ord 2, release v24: stopped on purpose (standby) [6 machine(s)]
- R2.S5: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 00000000000006: faulty missing_setting (0.9): Release v17 added SEARCH_INDEX_URL to REQUIRED_SETTINGS but the setting is not set on the machine, so the api refuses to start and stays stopped.
  - [00000000000006/log/36] "FATAL: required setting SEARCH_INDEX_URL is not set; refusing to start"
  - [00000000000006/env/REQUIRED_SETTINGS] "REQUIRED_SETTINGS=PAYMENTS_DSN,PARTNER_KEY_REF,SEARCH_INDEX_URL"
- scout-S1-2 on 00000000000008: faulty missing_setting (0.9): Release v17 added SEARCH_INDEX_URL to REQUIRED_SETTINGS but the setting is not set, so the api refuses to start and the machine stays stopped.
  - [00000000000008/log/36] "FATAL: required setting SEARCH_INDEX_URL is not set; refusing to start"
  - [00000000000008/env/REQUIRED_SETTINGS] "REQUIRED_SETTINGS=PAYMENTS_DSN,PARTNER_KEY_REF,SEARCH_INDEX_URL"
- scout-S1-3 on 0000000000000d: faulty missing_setting (0.9), cause from api: Release v17 added SEARCH_INDEX_URL to REQUIRED_SETTINGS but that setting is not set on the machine, so the api refuses to start and stays stopped.
  - [0000000000000d/log/35] "FATAL: required setting SEARCH_INDEX_URL is not set; refusing to start"
  - [0000000000000d/env/REQUIRED_SETTINGS] "REQUIRED_SETTINGS=PAYMENTS_DSN,PARTNER_KEY_REF,SEARCH_INDEX_URL"
- scout-S2-1 on 00000000000012: faulty hung_process (0.6): web v24 started and logged listening on port 8080 at 11:00:39Z but then logged nothing more, and its health check times out awaiting headers, so the process no longer answers.
  - [00000000000012/log/56] "web v24: listening on [::]:8080"
  - [00000000000012/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
- scout-S2-2 on 00000000000012: symptom dependency_down (0.6), cause from api: The web machine itself started fine on v24 and listens on 8080, but its upstream api.process.swarm-lab-REDACTED.internal resolves to the ord api machines, which are all stopped on release v18, so its health check times out.
  - [00000000000012/log/56] "web v24: listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
  - [00000000000012/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
- scout-S2-3 on 00000000000012: symptom dependency_down (0.6), cause from api: Web machine is up and listening on 8080, but its health check times out because the api machines it calls in ord are stopped (v18) and never started.
  - [00000000000012/log/56] "web v24: listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
  - [00000000000012/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
- scout-S1-1 on 00000000000012: faulty hung_process (0.6): The web process started on v24 and logged listening on port 8080, but it no longer answers: the health check times out awaiting headers and nothing has been logged since 11:00:39Z, so the process is hung.
  - [00000000000012/log/56] "web v24: listening on [::]:8080"
  - [00000000000012/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
- scout-S1-2 on 00000000000012: faulty hung_process (0.6): The web process started on v24 and logged listening on port 8080, but since 11:00:39Z it answers nothing: the health check times out awaiting headers and no new log line has appeared, so the process is hung.
  - [00000000000012/log/56] "web v24: listening on [::]:8080"
  - [00000000000012/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
- scout-S1-3 on 00000000000012: faulty hung_process (0.6): The web process started on v24 and logged listening on port 8080, but since 11:00:39Z it answers nothing: the health check times out awaiting headers and no new log line appears, so the process is hung.
  - [00000000000012/log/56] "web v24: listening on [::]:8080"
  - [00000000000012/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"

Claims sent back by the evidence check: 2

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: api release v17 added SEARCH_INDEX_URL to REQUIRED_SETTINGS without providing that setting, so the four ord api machines on v17/v18 refuse to start (missing_setting); v18 kept the bad change, so roll back to v16. The single web machine 00000000000012 is timing out only because its api dependency is 
- evidence [00000000000006/log/36] "11:00:39 ERROR api v17: FATAL: required setting SEARCH_INDEX_URL is not set; refusing to start"
- evidence [00000000000006/env/REQUIRED_SETTINGS] "setting REQUIRED_SETTINGS=PAYMENTS_DSN,PARTNER_KEY_REF,SEARCH_INDEX_URL"
- evidence [release/api/v17] "2026-12-12T11:00:39Z api v17 deployed to 4 machine(s): OTEL_SAMPLE_RATE: (unset) -> 0.25; RATE_LIMIT_RPS: (unset) -> 200"
- evidence [0000000000000d/log/35] "11:00:39 ERROR api v17: FATAL: required setting SEARCH_INDEX_URL is not set; refusing to start"
- plan: rollback_release on S1 to v16
- plan: restart_machine on R2.S1
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v16 | 00000000000006 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v16 | 00000000000008 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v16 | 0000000000000d | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v16 | 0000000000000e | yes | no | 0 | verified: started; http passing (ok) |
| restart_machine | 00000000000012 | yes | no | 0 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto** after 2 round(s); unhealthy machines before 5, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 11 agents, 72 LLM calls, 319,385 tokens, 37 s
