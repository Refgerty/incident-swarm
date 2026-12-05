# Incident 311: wedged_process on api + hung_process on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- wedged_process on api: 1 api machine(s): worker pool wedged until a restart; expected: restart_machine
- hung_process on web: 3 web machine(s): service process frozen (SIGSTOP); expected: restart_machine
- red herring: harmless release web v25: FEATURE_SEARCH_V2=on, HTTP_KEEPALIVE_S=75

## Alert

Alert 12:47:52Z, app swarm-lab-REDACTED: health checks failing: web 6 of 70 machines failing (ewr 1, iad 2, ord 3); api 1 of 12 machines failing (ord 1); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 1, iad 2, release v25: started; http critical (context deadline exceeded (Client.Timeout exceeded while awaiting head) [3 machine(s)]
- S2: web in ord 3, release v25: started; http critical (503 Service Unavailable | upstream unavailable) [3 machine(s)]
- S3: api in ord 1, release v33: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [1 machine(s)]
- S4: web in ewr 22, iad 22, ord 20, release v25: healthy [64 machine(s)]
- S5: api in ewr 4, iad 4, ord 3, release v33: healthy [11 machine(s)]
- S6: web in ewr 2, iad 2, ord 2, release v25: stopped on purpose (standby) [6 machine(s)]
- S7: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]
- R2.S1: web in ewr 1, iad 2, release v25: started; http critical (context deadline exceeded (Client.Timeout exceeded while awaiting head) [3 machine(s)]
- R2.S2: web in ewr 22, iad 22, ord 23, release v25: healthy [67 machine(s)]
- R2.S3: api in ewr 4, iad 4, ord 4, release v33: healthy [12 machine(s)]
- R2.S4: web in ewr 2, iad 2, ord 2, release v25: stopped on purpose (standby) [6 machine(s)]
- R2.S5: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 83e407f7947258: symptom dependency_down (0.6): The web machine's HTTP health check times out because its upstream api machine api-ord-12 is saturated and returning 500s, not because of anything wrong on this web machine.
  - [83e407f7947258/log/96] "web v25: listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
  - [83e407f7947258/log/99] "Health check 'http' on port 8080 has failed. Your app is not responding properly."
- scout-S1-1 on d8934d5a1e5968: faulty hung_process (0.6): api-ord-12's worker pool is exhausted (0 of 8 workers free with hundreds of requests queued) so it returns 500s and stalls its callers; the partner upstream is healthy, so the fault is in this api machine's own process.
  - [d8934d5a1e5968/log/82] "request queue full: 0 of 8 workers free, 284 requests waiting"
  - [d8934d5a1e5968/log/85] "Health check 'http' on port 8080 has failed. Your app is not responding properly."
- scout-S1-2 on 8911334fe92208: symptom dependency_down (0.6): The web process is healthy and listening on 8080 with correct settings, but its health check times out awaiting headers because the api upstream it calls is failing (S3: api worker pool exhausted).
  - [8911334fe92208/log/96] "listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
  - [8911334fe92208/log/97] "Health check 'http' on port 8080 is now passing."
- scout-S1-2 on 83e407f7947258: symptom dependency_down (0.6): Same as the other S1 machines: web is up and listening on 8080 but its health check times out because the api upstream is failing.
  - [83e407f7947258/log/96] "listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
  - [83e407f7947258/log/97] "Health check 'http' on port 8080 is now passing."
- scout-S2-1 on 8941e5c6d2e1e8: symptom dependency_down (0.8): This web machine returns 503 because its upstream api machine d8934d5a1e5968 is exhausted and returns HTTP 500.
  - [8941e5c6d2e1e8/log/94] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 500 Internal Server Error"
  - [8941e5c6d2e1e8/log/95] "Health check 'http' on port 8080 has failed."
- scout-S2-1 on d8934d5a1e5968: faulty hung_process (0.7): The api worker pool is exhausted (0 of 8 workers free, hundreds of requests queued) so it returns 500 to web callers; its settings match healthy api peers, so the fault is in its own process.
  - [d8934d5a1e5968/log/84] "request queue full: 0 of 8 workers free, 317 requests waiting"
  - [d8934d5a1e5968/log/85] "Health check 'http' on port 8080 has failed."
- scout-S2-2 on 68357d3b50d978: symptom dependency_down (0.8): This web machine's upstream api returns HTTP 500 because api-ord-12 has exhausted its worker pool, so web's health check fails with 503 upstream unavailable.
  - [68357d3b50d978/log/93] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 500 Internal Server Error"
  - [68357d3b50d978/log/94] "Health check 'http' on port 8080 has failed."
- scout-S2-2 on d8934d5a1e5968: faulty hung_process (0.7): api-ord-12's worker pool is exhausted (0 of 8 workers free, hundreds of requests queued) with nothing logged since the failure began, so it no longer answers and returns 500 to web.
  - [d8934d5a1e5968/log/82] "request queue full: 0 of 8 workers free, 284 requests waiting"
  - [d8934d5a1e5968/log/85] "Health check 'http' on port 8080 has failed."
- scout-S3-1 on d8934d5a1e5968: faulty hung_process (0.6): The api process's worker pool is fully saturated (0 of 8 workers free, hundreds of requests queued) with no crash or OOM, so it no longer answers health checks; settings match a healthy peer, so this is a stuck/overloaded process on this machine rather than a config or dependency fault.
  - [d8934d5a1e5968/log/82] "request queue full: 0 of 8 workers free, 284 requests waiting"
  - [d8934d5a1e5968/log/85] "Health check 'http' on port 8080 has failed."
- scout-S3-2 on d8934d5a1e5968: faulty hung_process (0.6): The api process on this machine has all 8 workers stuck (0 of 8 free, hundreds of requests queued) with nothing logged since the failure began, so it no longer answers and returns 500s; its settings and release v33 match healthy peers, so the fault is in this machine's own process.
  - [d8934d5a1e5968/log/82] "request queue full: 0 of 8 workers free, 284 requests waiting"
  - [d8934d5a1e5968/log/85] "Health check 'http' on port 8080 has failed."
- scout-S1-1 on 83e407f7947258: faulty hung_process (0.6): The web process stopped answering after a 'machine exec' command ran at 12:47:09Z; health checks began timing out at 12:47:21Z with nothing logged since, indicating a hung process rather than a dependency failure (api and partner are all healthy).
  - [83e407f7947258/log/98] "machine exec: running command"
  - [83e407f7947258/log/99] "Health check 'http' on port 8080 has failed. Your app is not responding properly."
- scout-S1-1 on 8911334fe92208: faulty hung_process (0.5): Same pattern: a 'machine exec' at 12:47:09Z preceded the health check failure at 12:47:19Z with no further logs, indicating a hung process.
  - [8911334fe92208/log/98] "machine exec: running command"
  - [8911334fe92208/log/99] "Health check 'http' on port 8080 has failed. Your app is not responding properly."
- scout-S1-2 on 8911334fe92208: faulty hung_process (0.5): The web process stopped answering after a machine exec at 12:47:09Z; health checks time out awaiting headers with nothing logged since the failure began, indicating a hung process rather than an upstream problem (api and partner are healthy).
  - [8911334fe92208/log/98] "machine exec: running command"
  - [8911334fe92208/log/99] "Health check 'http' on port 8080 has failed."
- scout-S1-2 on 83e407f7947258: faulty hung_process (0.4): Same signature: web process hangs after start, health check times out awaiting headers with no upstream fault (api/partner healthy).
  - [83e407f7947258/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
- scout-S1-3 on 812d42a9219e28: symptom dependency_down (0.4): Web health check times out awaiting headers with nothing logged since the failure began, while all api machines report passing checks, so the web process itself stopped answering its own health endpoint.
  - [812d42a9219e28/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [812d42a9219e28/log/96] "web v25: listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: The api machine d8934d5a1e5968 (api-ord-12) has a wedged process: all 8 workers are stuck with hundreds of requests queued, so it returns 500s and stalls its callers. The S1 and S2 web machines fail only because they depend on this api machine, so they recover once it is restarted. Round 2: All three failing web machines (83e407f7947258, 8911334fe92208, 812d42a9219e28) are on release v25 with the same settings as the 67 healthy web machines, and each stopped answering its http health check immediately after a 'machine exec' command ran at 12:47:09Z, with no further logs — the exec hung the web process. This is a hung process, not a bad release or a dependency failure (api and partner are healthy).
- evidence [d8934d5a1e5968/log/82] "request queue full: 0 of 8 workers free, 284 requests waiting"
- evidence [d8934d5a1e5968/log/85] "Health check 'http' on port 8080 has failed."
- evidence [8941e5c6d2e1e8/log/94] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 500 Internal Server Error"
- evidence [812d42a9219e28/log/98] "machine exec: running command"
- plan: restart_machine on S3
- plan: restart_machine on R2.S1
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| restart_machine | d8934d5a1e5968 | yes | no | 24 | verified: started; http passing (ok) |
| restart_machine | 83e407f7947258 | yes | no | 34 | verified: started; http passing (ok) |
| restart_machine | 8911334fe92208 | yes | no | 34 | verified: started; http passing (ok) |
| restart_machine | 812d42a9219e28 | yes | no | 34 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto** after 2 round(s); unhealthy machines before 7, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 11 agents, 81 LLM calls, 379,696 tokens, 345 s
