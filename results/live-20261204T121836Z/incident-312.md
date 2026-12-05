# Incident 312: hung_process on api + wedged_process on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- hung_process on api: 3 api machine(s): service process frozen (SIGSTOP); expected: restart_machine
- wedged_process on web: 1 web machine(s): worker pool wedged until a restart; expected: restart_machine
- red herring: harmless release api v34: FEATURE_SEARCH_V2=on

## Alert

Alert 12:55:33Z, app swarm-lab-REDACTED: health checks failing: web 7 of 70 machines failing (ewr 4, ord 3); api 3 of 12 machines failing (ewr 3); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 2, ord 3, release v26: started; http critical (503 Service Unavailable | upstream unavailable) [5 machine(s)]
- S2: api in ewr 3, release v34: started; http critical (context deadline exceeded (Client.Timeout exceeded while awaiting head) [3 machine(s)]
- S3: web in ewr 1, release v26: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [1 machine(s)]
- S4: web in ewr 1, release v26: started; http critical (context deadline exceeded (Client.Timeout exceeded while awaiting head) [1 machine(s)]
- S5: web in ewr 19, iad 24, ord 20, release v26: healthy [63 machine(s)]
- S6: api in ewr 1, iad 4, ord 4, release v34: healthy [9 machine(s)]
- S7: web in ewr 2, iad 2, ord 2, release v26: stopped on purpose (standby) [6 machine(s)]
- S8: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]
- R2.S1: web in ewr 1, release v26: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [1 machine(s)]
- R2.S2: web in ewr 22, iad 24, ord 23, release v26: healthy [69 machine(s)]
- R2.S3: api in ewr 4, iad 4, ord 4, release v34: healthy [12 machine(s)]
- R2.S4: web in ewr 2, iad 2, ord 2, release v26: stopped on purpose (standby) [6 machine(s)]
- R2.S5: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 897335c6245d98: symptom dependency_down (0.8): Web machine is healthy itself but its upstream api times out, so it returns 503 upstream unavailable.
  - [897335c6245d98/log/97] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
  - [897335c6245d98/log/94] "Health check 'http' on port 8080 is now passing."
- scout-S1-1 on 813e2db953dd28: faulty hung_process (0.6): Api v34 machine's process stopped answering (health check times out awaiting headers) with nothing logged since failure began, while its partner upstream is healthy.
  - [813e2db953dd28/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [813e2db953dd28/log/97] "Health check 'http' on port 8080 is now passing."
- scout-S1-2 on d8d26d7a6d65e8: symptom dependency_down (0.8): The web machine's upstream api call times out because the api machines it reaches (api-ewr-08 etc.) are hung and not answering.
  - [d8d26d7a6d65e8/log/97] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
  - [d8d26d7a6d65e8/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-2 on 813e2db953dd28: faulty hung_process (0.6): api-ewr-08 started fine at 12:54:44 but its health check began timing out awaiting headers at 12:54:57 with nothing logged since, indicating the process stopped answering; identical settings to the healthy api-ewr-11 rule out a config difference.
  - [813e2db953dd28/log/97] "Health check 'http' on port 8080 is now passing."
  - [813e2db953dd28/log/99] "Health check 'http' on port 8080 has failed. Your app is not responding properly."
- scout-S2-1 on 813e2db953dd28: symptom dependency_down (0.5): The api process is up and listening on 8080 but its http check times out awaiting headers because its upstream partner call hangs; partner machines in iad are healthy, so the fault is in how this ewr api reaches the partner, not in this machine's own process.
  - [813e2db953dd28/log/96] "listening on [::]:8080, upstream http://partner.process.swarm-lab-REDACTED.internal:8080"
  - [813e2db953dd28/log/97] "Health check 'http' on port 8080 is now passing."
- scout-S2-2 on 8d5220be023d58: symptom dependency_down (0.4): The api machine's health check times out awaiting headers from its upstream partner, but the partner machines are healthy and a same-release api machine (872290f02ed068) passes, so the failure is not in this machine's settings or release.
  - [8d5220be023d58/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [8d5220be023d58/log/96] "api v34: listening on [::]:8080, upstream http://partner.process.swarm-lab-REDACTED.internal:8080"
- scout-S3-1 on 8d5206fe267798: symptom dependency_down (0.7): Web worker pool is exhausted because its upstream api machines in ewr are timing out, so requests pile up and the http check returns 500.
  - [8d5206fe267798/log/94] "request queue full: 0 of 8 workers free, 111 requests waiting"
  - [8d5206fe267798/log/90] "upstream http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S3-1 on 813e2db953dd28: faulty hung_process (0.6): api-ewr-08 stopped answering after startup: its http check times out awaiting headers with nothing logged since the failure began, while an identically-configured peer (api-ewr-11) on the same release passes.
  - [813e2db953dd28/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [813e2db953dd28/log/97] "Health check 'http' on port 8080 is now passing."
- scout-S3-2 on 8d5206fe267798: symptom dependency_down (0.6): The web worker pool is exhausted because its upstream api is unavailable, so requests pile up and the http check returns 500.
  - [8d5206fe267798/log/94] "request queue full: 0 of 8 workers free, 111 requests waiting"
  - [8d5206fe267798/log/90] "upstream http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S3-2 on 897335c6245d98: symptom dependency_down (0.6): This web machine returns 503 because the api upstream it calls is unavailable.
  - [897335c6245d98/check/http] "503 Service Unavailable | upstream unavailable"
  - [897335c6245d98/env/UPSTREAM] "UPSTREAM=http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S4-1 on 84137db2ed0d08: symptom dependency_down (0.7): The web machine's upstream api call times out because the api machines in ewr (e.g. 813e2db953dd28) stopped responding after release v34.
  - [84137db2ed0d08/log/98] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
  - [84137db2ed0d08/log/97] "Health check 'http' on port 8080 has failed."
- scout-S4-1 on 813e2db953dd28: faulty hung_process (0.5): After release v34 (FEATURE_SEARCH_V2 on) the api process stopped answering: health check times out awaiting headers with nothing logged since the failure began.
  - [813e2db953dd28/log/99] "Health check 'http' on port 8080 has failed."
  - [813e2db953dd28/log/97] "Health check 'http' on port 8080 is now passing."
- scout-S4-2 on 84137db2ed0d08: symptom dependency_down (0.8): Web machine is healthy itself but its upstream api (api-ewr-08) stopped answering, so requests time out and the http health check fails.
  - [84137db2ed0d08/log/98] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
  - [84137db2ed0d08/log/97] "Health check 'http' on port 8080 has failed."
- scout-S4-2 on 813e2db953dd28: faulty hung_process (0.6): api-ewr-08 started fine and passed its health check, then stopped responding with nothing logged after 12:54:58 — a hung process, not a startup or dependency issue.
  - [813e2db953dd28/log/97] "Health check 'http' on port 8080 is now passing."
  - [813e2db953dd28/log/99] "Health check 'http' on port 8080 has failed."
- scout-S1-1 on 8d5206fe267798: faulty hung_process (0.6): The web process's worker pool is permanently exhausted (0 of 8 workers free, hundreds of requests queued) with no recovery since 12:54:56Z, so it no longer serves requests and health checks return 500.
  - [8d5206fe267798/log/62] "request queue full: 0 of 8 workers free, 111 requests waiting"
  - [8d5206fe267798/log/99] "request queue full: 0 of 8 workers free, 385 requests waiting"
- scout-S1-2 on 8d5206fe267798: faulty hung_process (0.6): The web process's worker pool is permanently exhausted (0 of 8 workers free, hundreds of requests queued) with no recovery, so it no longer answers health checks; settings match a healthy peer, so this is a stuck process on this machine rather than a config or dependency issue.
  - [8d5206fe267798/log/62] "request queue full: 0 of 8 workers free, 111 requests waiting"
  - [8d5206fe267798/log/99] "request queue full: 0 of 8 workers free, 385 requests waiting"
- scout-S1-3 on 8d5206fe267798: faulty hung_process (0.6): The web process's worker pool is permanently exhausted (0 of 8 workers free, hundreds of requests queued) with no recovery, so it no longer answers health checks; its settings match healthy peers and its upstream api is healthy, so the fault is in this machine's own process.
  - [8d5206fe267798/log/62] "request queue full: 0 of 8 workers free, 111 requests waiting"
  - [8d5206fe267798/log/99] "request queue full: 0 of 8 workers free, 385 requests waiting"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: Three api machines in ewr (api-ewr-08, -05, -02) on release v34 started fine and passed their health check, then stopped answering at ~12:54:58 with nothing logged since — a hung process, while identically-configured peers on the same release (e.g. api-ewr-11) stay healthy. The web machines' 503/500/timeout failures are only symptoms of these hung api upstreams, so restarting the hung api machines is the fix. Round 2: Machine 8d5206fe267798 (web-ewr-41, release v26) has a wedged web process whose worker pool is permanently exhausted (0 of 8 workers free, hundreds of requests queued) since 12:54:56Z, so it returns 500s; its settings match a healthy peer and its upstream api is healthy, so this is a stuck process on this one machine, not a bad release or dependency. The round-1 restart did not clear it, so it needs another restart to recover the hung process.
- evidence [813e2db953dd28/log/97] "Health check 'http' on port 8080 is now passing."
- evidence [813e2db953dd28/log/99] "Health check 'http' on port 8080 has failed. Your app is not responding properly."
- evidence [813e2db953dd28/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
- evidence [872290f02ed068/log/98] "Health check 'http' on port 8080 is now passing."
- plan: restart_machine on S2
- plan: restart_machine on R2.S1
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| restart_machine | 813e2db953dd28 | yes | no | 34 | verified: started; http passing (ok) |
| restart_machine | 8d5220be023d58 | yes | no | 34 | verified: started; http passing (ok) |
| restart_machine | d8d2129c965968 | yes | no | 34 | verified: started; http passing (ok) |
| restart_machine | 8d5206fe267798 | yes | no | 24 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto** after 2 round(s); unhealthy machines before 10, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 13 agents, 105 LLM calls, 495,768 tokens, 355 s
