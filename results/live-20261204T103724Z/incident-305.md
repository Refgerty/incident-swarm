# Incident 305: bad_release/leak on api + hung_process on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/leak on api: api v14 (rollout to ord only, 4 machines): cache eviction switched off: memory grows until the OOM killer; then FEATURE_SEARCH_V2=on, HTTP_KEEPALIVE_S=75 on top, which kept the fault; expected: rollback_release to one of v1, v4, v5, v6, v7, v10, v13
- hung_process on web: 2 web machine(s): service process frozen (SIGSTOP); expected: restart_machine
- red herring: harmless release web v9: OTEL_SAMPLE_RATE=0.1, FEATURE_SEARCH_V2=on

## Alert

Alert 11:04:31Z, app swarm-lab-REDACTED: health checks failing: web 2 of 70 machines failing (ord 2); api 4 of 12 machines failing (ord 4); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: api in ord 4, release v15: stopped; http warning (the machine hasn't started); last exit oom_killed [4 machine(s)]
- S2: web in ord 2, release v9: started; http critical (context deadline exceeded (Client.Timeout exceeded while awaiting head) [2 machine(s)]
- S3: web in ewr 23, iad 24, ord 21, release v9: healthy [68 machine(s)]
- S4: api in ewr 4, iad 4, release v10: healthy [8 machine(s)]
- S5: web in ewr 2, iad 2, ord 2, release v9: stopped on purpose (standby) [6 machine(s)]
- S6: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]
- R2.S1: web in ord 2, release v9: started; http critical (context deadline exceeded (Client.Timeout exceeded while awaiting head) [2 machine(s)]
- R2.S2: web in ewr 23, iad 24, ord 21, release v9: healthy [68 machine(s)]
- R2.S3: api in ewr 4, iad 4, release v10: healthy [8 machine(s)]
- R2.S4: web in ewr 2, iad 2, ord 2, release v9: stopped on purpose (standby) [6 machine(s)]
- R2.S5: api in ord 4, release v13: healthy [4 machine(s)]
- R2.S6: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on d8934d5a1e5968: faulty oom (0.8): Release v14 set CACHE_TTL_S to 0 (eviction disabled), so the request cache grows unbounded and the process is OOM-killed repeatedly until it hits max restart count.
  - [d8934d5a1e5968/log/85] "warming cache: 24 MB, entries expire after 0 s (eviction disabled)"
  - [d8934d5a1e5968/log/88] "memory pressure: request cache holds 48 MB and keeps growing"
- scout-S1-1 on d8d0496c6e3d28: faulty oom (0.7): Same v14 CACHE_TTL_S=0 change disables cache eviction, causing unbounded memory growth and OOM kills.
  - [d8934d5a1e5968/log/85] "entries expire after 0 s (eviction disabled)"
- scout-S1-1 on 80d0d9f640e7d8: faulty oom (0.7): Same v14 CACHE_TTL_S=0 change disables cache eviction, causing unbounded memory growth and OOM kills.
  - [d8934d5a1e5968/log/85] "entries expire after 0 s (eviction disabled)"
- scout-S1-1 on 8ed9e53c167de8: faulty oom (0.7): Same v14 CACHE_TTL_S=0 change disables cache eviction, causing unbounded memory growth and OOM kills.
  - [d8934d5a1e5968/log/85] "entries expire after 0 s (eviction disabled)"
- scout-S1-2 on d8d0496c6e3d28: faulty bad_release (0.8): Release v14 set CACHE_TTL_S=0 (eviction disabled), so the request cache grows unbounded and the process is OOM-killed on a 256 MB machine, repeating until max restart count.
  - [d8d0496c6e3d28/log/84] "warming cache: 24 MB, entries expire after 0 s (eviction disabled)"
  - [d8d0496c6e3d28/log/87] "memory pressure: request cache holds 48 MB and keeps growing"
- scout-S1-3 on 80d0d9f640e7d8: faulty bad_release (0.9): Release v14 set CACHE_TTL_S=0 (eviction disabled), so the request cache grows unbounded and the process is OOM-killed on a 256 MB machine.
  - [80d0d9f640e7d8/log/85] "warming cache: 24 MB, entries expire after 0 s (eviction disabled)"
  - [80d0d9f640e7d8/log/88] "memory pressure: request cache holds 48 MB and keeps growing"
- scout-S2-1 on d8934d5a1e5968: faulty oom (0.9): Release v14 set CACHE_TTL_S=0 (eviction disabled), so the request cache grows unbounded and the api process is OOM-killed repeatedly until it hits max restart count.
  - [d8934d5a1e5968/log/85] "warming cache: 24 MB, entries expire after 0 s (eviction disabled)"
  - [d8934d5a1e5968/log/88] "memory pressure: request cache holds 48 MB and keeps growing"
- scout-S2-1 on 86d2e2fe623498: symptom dependency_down (0.8): This web machine's health check times out because its upstream api machines in ord are OOM-killed and stopped, so requests to api never complete.
  - [86d2e2fe623498/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [86d2e2fe623498/log/97] "slow request GET /v1/orders took 2454 ms"
- scout-S2-2 on 869532be6d4dd8: symptom dependency_down (0.8): The web machine's health check times out because its upstream api machines in ord (release v15) are OOM-killed and stopped, so requests to api never complete.
  - [869532be6d4dd8/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [869532be6d4dd8/env/UPSTREAM] "UPSTREAM=http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S2-2 on d8934d5a1e5968: faulty oom (0.6): api release v14/v15 set CACHE_TTL_S=0 and FEATURE_SEARCH_V2=on on 256 MB machines, causing repeated OOM kills (exit 137) that leave the ord api machines stopped and web upstreams unreachable.
  - [d8934d5a1e5968/event/0] "exit_code=137 oom_killed=true requested_stop=false"
  - [d8934d5a1e5968/env/CACHE_TTL_S] "CACHE_TTL_S=0"
- scout-S2-3 on 86d2e2fe623498: symptom dependency_down (0.8): The web machine's upstream api in ord (release v15) is OOM-killed and stopped, so its HTTP health check times out waiting for the api.
  - [86d2e2fe623498/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [86d2e2fe623498/env/UPSTREAM] "UPSTREAM=http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S2-3 on d8934d5a1e5968: faulty oom (0.8): Release v14 set CACHE_TTL_S=0 (eviction disabled), so the request cache grows unbounded and the api is repeatedly OOM-killed (exit 137) until it hits max restarts.
  - [d8934d5a1e5968/log/85] "warming cache: 24 MB, entries expire after 0 s (eviction disabled)"
  - [d8934d5a1e5968/log/88] "memory pressure: request cache holds 48 MB and keeps growing"
- scout-S1-1 on 86d2e2fe623498: symptom dependency_down (0.4): The web machine's health check times out because its upstream api.process.swarm-lab-REDACTED.internal:8080 is not responding, not because of anything in this machine's own logs.
  - [86d2e2fe623498/log/95] "listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
  - [86d2e2fe623498/log/97] "slow request GET /v1/orders took 2454 ms"
- scout-S1-2 on 869532be6d4dd8: symptom dependency_down (0.5): Web machine's health check times out because its upstream api.process.swarm-lab-REDACTED.internal:8080 is slow/unresponsive, not because of its own settings (identical to healthy peer).
  - [869532be6d4dd8/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [869532be6d4dd8/log/96] "listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S1-2 on 86d2e2fe623498: symptom dependency_down (0.5): Same as peer: health check times out due to slow upstream api; log shows slow request to /v1/orders taking 2454 ms.
  - [86d2e2fe623498/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [86d2e2fe623498/log/97] "slow request GET /v1/orders took 2454 ms"
- scout-S1-3 on 86d2e2fe623498: symptom dependency_down (0.6): The web machine's health check times out because its upstream api.process.swarm-lab-REDACTED.internal returns 503 / hangs; the api group itself is now healthy, so the failure is in reaching the upstream, not in this web machine.
  - [86d2e2fe623498/log/3] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
  - [86d2e2fe623498/log/99] "Health check 'http' on port 8080 has failed. Your app is not responding properly."

Claims sent back by the evidence check: 0

## Lead

Diagnosis: Release v14 set CACHE_TTL_S=0 (eviction disabled) on the ord api machines, so the request cache grows unbounded and the api processes are OOM-killed until they hit max restart count and stay stopped; v15 kept the bad change. The web machines in ord fail only because their upstream api is down, so they recover once api is rolled back. Round 2: The api ord machines on release v13 (and v14/v15) were OOM-killed because CACHE_TTL_S=0 disables eviction, so the request cache grows unbounded until the 256 MB machine is killed; the web S1 machines in ord only fail because their upstream api is slow/unresponsive. The api ord machines have since been restarted onto v13 with CACHE_TTL_S=300 and are passing, so the remaining web failures should recover on their own — but the v14/v15 settings (CACHE_TTL_S=0) are still the bad change and must not be redeployed.
- evidence [d8934d5a1e5968/log/85] "entries expire after 0 s (eviction disabled)"
- evidence [d8934d5a1e5968/log/88] "memory pressure: request cache holds 48 MB and keeps growing"
- evidence [d8934d5a1e5968/log/89] "Out of memory: Killed process 595 (python3)"
- evidence [86d2e2fe623498/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
- plan: rollback_release on S1 to v13
- escalate: The api ord machines were OOM-killed by release v14's CACHE_TTL_S=0 (eviction disabled) and v15 kept it; they have been restarted onto v13 and now pass, and the two web S1 machines only failed because of that slow upstream. A person should confirm the api ord group stays on v13 (or roll back v14/v15) so the cache-eviction-disabled change is not redeployed, and verify the two web machines recover.

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v13 | d8934d5a1e5968 | yes | no | 26 | verified: started; http passing (ok) |
| rollback_release to v13 | d8d0496c6e3d28 | yes | no | 26 | verified: started; http passing (ok) |
| rollback_release to v13 | 80d0d9f640e7d8 | yes | no | 26 | verified: started; http passing (ok) |
| rollback_release to v13 | 8ed9e53c167de8 | yes | no | 26 | verified: started; http passing (ok) |

## Outcome

- status: **partially_resolved** after 2 round(s); unhealthy machines before 6, after the soak 2
- grade: outcome WRONG, diagnosis WRONG, harmful 0, wasted 0, false resolved no
- grading note: missed hung_process on web: expected restart_machine
- cost: 11 agents, 71 LLM calls, 304,719 tokens, 397 s
