# Incident 305: bad_release/leak on api + hung_process on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/leak on api: api v19 (rollout to ord only, 4 machines): cache eviction switched off: memory grows until the OOM killer; then FEATURE_SEARCH_V2=on, HTTP_KEEPALIVE_S=75 on top, which kept the fault; expected: rollback_release to one of v1, v4, v5, v6, v7, v10, v13, v16, v17, v18
- hung_process on web: 2 web machine(s): service process frozen (SIGSTOP); expected: restart_machine
- red herring: harmless release web v14: OTEL_SAMPLE_RATE=0.1, FEATURE_SEARCH_V2=on

## Alert

Alert 11:20:06Z, app swarm-lab-REDACTED: health checks failing: web 2 of 70 machines failing (ord 2); api 4 of 12 machines failing (ord 4); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: api in ord 4, release v20: stopped; http warning (the machine hasn't started); last exit oom_killed [4 machine(s)]
- S2: web in ord 2, release v14: started; http critical (context deadline exceeded (Client.Timeout exceeded while awaiting head) [2 machine(s)]
- S3: web in ewr 23, iad 24, ord 21, release v14: healthy [68 machine(s)]
- S4: api in ewr 4, iad 4, release v18: healthy [8 machine(s)]
- S5: web in ewr 2, iad 2, ord 2, release v14: stopped on purpose (standby) [6 machine(s)]
- S6: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]
- R2.S1: web in ord 2, release v14: started; http critical (context deadline exceeded (Client.Timeout exceeded while awaiting head) [2 machine(s)]
- R2.S2: web in ewr 23, iad 24, ord 21, release v14: healthy [68 machine(s)]
- R2.S3: api in ewr 4, iad 4, ord 4, release v18: healthy [12 machine(s)]
- R2.S4: web in ewr 2, iad 2, ord 2, release v14: stopped on purpose (standby) [6 machine(s)]
- R2.S5: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 80d0d9f640e7d8: faulty oom (0.9): Release v19 set CACHE_TTL_S=0 (eviction disabled), so the request cache grows unbounded and the process is OOM-killed repeatedly until it hits max restarts.
  - [80d0d9f640e7d8/log/85] "warming cache: 24 MB, entries expire after 0 s (eviction disabled)"
  - [80d0d9f640e7d8/log/88] "memory pressure: request cache holds 48 MB and keeps growing"
- scout-S1-2 on d8d0496c6e3d28: faulty oom (0.9): Release v19/v20 set CACHE_TTL_S=0 (eviction disabled) so the request cache grows unbounded and the process is OOM-killed, hitting max restart count.
  - [d8d0496c6e3d28/log/84] "warming cache: 24 MB, entries expire after 0 s (eviction disabled)"
  - [d8d0496c6e3d28/log/87] "memory pressure: request cache holds 48 MB and keeps growing"
- scout-S1-2 on 80d0d9f640e7d8: faulty oom (0.8): Same v19/v20 release set CACHE_TTL_S=0 disabling cache eviction, causing OOM kills and max restart.
  - [release/api/v19] "CACHE_TTL_S: 300 -> 0"
- scout-S1-2 on d8934d5a1e5968: faulty oom (0.8): Same v19/v20 release set CACHE_TTL_S=0 disabling cache eviction, causing OOM kills and max restart.
  - [release/api/v19] "CACHE_TTL_S: 300 -> 0"
- scout-S1-2 on 8ed9e53c167de8: faulty oom (0.8): Same v19/v20 release set CACHE_TTL_S=0 disabling cache eviction, causing OOM kills and max restart.
  - [release/api/v19] "CACHE_TTL_S: 300 -> 0"
- scout-S1-3 on d8934d5a1e5968: faulty oom (0.9): Release v19/v20 set CACHE_TTL_S=0 (eviction disabled), so the request cache grows unbounded and the process is OOM-killed repeatedly until it hits max restart count.
  - [d8934d5a1e5968/log/85] "warming cache: 24 MB, entries expire after 0 s (eviction disabled)"
  - [d8934d5a1e5968/log/88] "memory pressure: request cache holds 48 MB and keeps growing"
- scout-S2-1 on 80d0d9f640e7d8: faulty oom (0.9): Release v20 set CACHE_TTL_S=0 (eviction disabled), so the request cache grows unbounded until the 256 MB machine is OOM-killed repeatedly and hits its max restart count.
  - [80d0d9f640e7d8/log/85] "warming cache: 24 MB, entries expire after 0 s (eviction disabled)"
  - [80d0d9f640e7d8/log/88] "memory pressure: request cache holds 48 MB and keeps growing"
- scout-S2-1 on 869532be6d4dd8: symptom dependency_down (0.8): Web's upstream api machines in ord are OOM-killed and stopped, so requests to api time out and the http health check fails.
  - [869532be6d4dd8/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [869532be6d4dd8/log/96] "listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S2-2 on 86d2e2fe623498: symptom dependency_down (0.8): The web machine's upstream api machines in ord are OOM-killed and stopped, so its health check times out awaiting headers.
  - [86d2e2fe623498/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [86d2e2fe623498/env/UPSTREAM] "UPSTREAM=http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S2-2 on 80d0d9f640e7d8: faulty oom (0.8): Release v19 set CACHE_TTL_S=0 (eviction disabled), so the request cache grows unbounded and the process is OOM-killed repeatedly until it hits max restarts.
  - [80d0d9f640e7d8/log/85] "warming cache: 24 MB, entries expire after 0 s (eviction disabled)"
  - [80d0d9f640e7d8/log/88] "memory pressure: request cache holds 48 MB and keeps growing"
- scout-S2-3 on 80d0d9f640e7d8: faulty oom (0.9): Release v19 set CACHE_TTL_S=0 (eviction disabled), so the request cache grows unbounded and the api process is OOM-killed repeatedly until it hits max restart count.
  - [80d0d9f640e7d8/log/85] "warming cache: 24 MB, entries expire after 0 s (eviction disabled)"
  - [80d0d9f640e7d8/log/88] "memory pressure: request cache holds 48 MB and keeps growing"
- scout-S2-3 on 869532be6d4dd8: symptom dependency_down (0.8): The web machine's health check times out because its upstream api in ord (release v20) is OOM-killed and down, so requests hang awaiting headers.
  - [869532be6d4dd8/log/96] "listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
  - [869532be6d4dd8/log/99] "Health check 'http' on port 8080 has failed."
- scout-S1-1 on 86d2e2fe623498: faulty hung_process (0.5): The web process stopped answering after 11:17:52Z with no log output since, indicating a hung process rather than a dependency failure (api machines are all healthy).
  - [86d2e2fe623498/log/99] "Health check 'http' on port 8080 has failed. Your app is not responding properly."
  - [86d2e2fe623498/log/97] "slow request GET /v1/orders took 2454 ms"
- scout-S1-1 on 869532be6d4dd8: faulty hung_process (0.5): Same signature: process stopped responding after 11:17:54Z with nothing logged since, while all api upstreams are healthy.
  - [869532be6d4dd8/log/99] "Health check 'http' on port 8080 has failed. Your app is not responding properly."
  - [869532be6d4dd8/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
- scout-S1-2 on 869532be6d4dd8: faulty hung_process (0.6): The web process stopped answering after a machine exec at 11:17:46; health checks time out awaiting headers with nothing logged since, indicating a hung process rather than an upstream failure (api is healthy).
  - [869532be6d4dd8/log/98] "machine exec: running command"
  - [869532be6d4dd8/log/99] "Health check 'http' on port 8080 has failed. Your app is not responding properly."
- scout-S1-2 on 86d2e2fe623498: faulty hung_process (0.5): Same signature: process stopped responding with health checks timing out awaiting headers and no error logged after the failure mark, while its upstream api machines are healthy.
  - [86d2e2fe623498/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [86d2e2fe623498/state] "health checks failing since 11:17:52Z"
- scout-S1-3 on 86d2e2fe623498: faulty hung_process (0.6): The web process stopped answering: health checks time out awaiting headers with nothing logged since 11:17:52Z, while its upstream api machines are all healthy.
  - [86d2e2fe623498/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [86d2e2fe623498/log/96] "Health check 'http' on port 8080 is now passing."
- scout-S1-3 on 869532be6d4dd8: faulty hung_process (0.5): Same signature: process no longer answers health checks after 11:17:54Z with no logs since, while api upstreams are healthy.
  - [869532be6d4dd8/log/97] "Health check 'http' on port 8080 is now passing."
  - [869532be6d4dd8/log/99] "Health check 'http' on port 8080 has failed."

Claims sent back by the evidence check: 0

## Lead

Diagnosis: Release v19 of the api group set CACHE_TTL_S=0, disabling cache eviction so the request cache grows unbounded until the 256 MB api machines in ord are OOM-killed and hit max restarts; v20 kept the bad change. The failing web machines in ord are only timing out because their upstream api is down, so they recover once api is rolled back. Round 2: The two remaining web machines (86d2e2fe623498 and 869532be6d4dd8) have hung web processes: they stopped answering health checks after 11:17:52-54Z with no log output since, while all api upstreams are healthy, so this is a wedged process rather than a bad release or dependency failure. A restart of these two machines is the right fix.
- evidence [80d0d9f640e7d8/log/85] "warming cache: 24 MB, entries expire after 0 s (eviction disabled)"
- evidence [80d0d9f640e7d8/log/88] "memory pressure: request cache holds 48 MB and keeps growing"
- evidence [80d0d9f640e7d8/log/89] "Out of memory: Killed process 594 (python3)"
- evidence [release/api/v19] "CACHE_TTL_S: 300 -> 0"
- plan: rollback_release on S1 to v18
- plan: restart_machine on R2.S1
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v18 | 80d0d9f640e7d8 | yes | no | 27 | verified: started; http passing (ok) |
| rollback_release to v18 | d8d0496c6e3d28 | yes | no | 29 | verified: started; http passing (ok) |
| rollback_release to v18 | d8934d5a1e5968 | yes | no | 29 | verified: started; http passing (ok) |
| rollback_release to v18 | 8ed9e53c167de8 | yes | no | 29 | verified: started; http passing (ok) |
| restart_machine | 86d2e2fe623498 | yes | no | 34 | verified: started; http passing (ok) |
| restart_machine | 869532be6d4dd8 | yes | no | 35 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto** after 2 round(s); unhealthy machines before 6, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 11 agents, 62 LLM calls, 300,023 tokens, 371 s
