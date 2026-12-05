# Incident 301: bad_release/missing_setting on api + wedged_process on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/missing_setting on api: api v2 (partial rollout, 9 machines): new code requires FRAUD_SCORE_URL, which is not set; then FEATURE_NEW_CHECKOUT=on, RATE_LIMIT_RPS=500 on top, which kept the fault; expected: rollback_release to one of v1
- wedged_process on web: 3 web machine(s): worker pool wedged until a restart; expected: restart_machine
- red herring: harmless release web v2: RATE_LIMIT_RPS=500

## Alert

Alert 10:39:23Z, app swarm-lab-REDACTED: health checks failing: web 3 of 70 machines failing (ewr 2, iad 1); api 9 of 12 machines failing (ewr 3, iad 4, ord 2); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: api in ewr 3, iad 4, ord 2, release v3: stopped; http warning (the machine hasn't started); last exit exit_code=78 [9 machine(s)]
- S2: web in ewr 1, iad 1, release v2: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [2 machine(s)]
- S3: web in ewr 1, release v2: started; http critical (context deadline exceeded (Client.Timeout exceeded while awaiting head) [1 machine(s)]
- S4: web in ewr 21, iad 23, ord 23, release v2: healthy [67 machine(s)]
- S5: web in ewr 2, iad 2, ord 2, release v2: stopped on purpose (standby) [6 machine(s)]
- S6: api in ewr 1, ord 2, release v1: healthy [3 machine(s)]
- S7: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]
- R2.S1: web in ewr 1, iad 1, release v2: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [2 machine(s)]
- R2.S2: web in ewr 1, release v2: started; http critical (context deadline exceeded (Client.Timeout exceeded while awaiting head) [1 machine(s)]
- R2.S3: web in ewr 21, iad 23, ord 23, release v2: healthy [67 machine(s)]
- R2.S4: api in ewr 4, iad 4, ord 4, release v1: healthy [12 machine(s)]
- R2.S5: web in ewr 2, iad 2, ord 2, release v2: stopped on purpose (standby) [6 machine(s)]
- R2.S6: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 8d5220be023d58: faulty missing_setting (0.9): Release v2 added FRAUD_SCORE_URL to REQUIRED_SETTINGS but the setting itself was never provided, so the api process refuses to start and exits with code 78.
  - [8d5220be023d58/log/69] "FATAL: required setting FRAUD_SCORE_URL is not set; refusing to start"
  - [8d5220be023d58/event/0] "exit_code=78 oom_killed=false requested_stop=false"
- scout-S1-2 on 813e2db953dd28: faulty missing_setting (0.9): Release v2 added FRAUD_SCORE_URL to REQUIRED_SETTINGS but the setting was never provided, so the api refuses to start and exits 78.
  - [813e2db953dd28/log/69] "FATAL: required setting FRAUD_SCORE_URL is not set; refusing to start"
  - [813e2db953dd28/env/REQUIRED_SETTINGS] "REQUIRED_SETTINGS=PAYMENTS_DSN,PARTNER_KEY_REF,FRAUD_SCORE_URL"
- scout-S2-1 on 8d5220be023d58: faulty missing_setting (0.9): Release v3 added FRAUD_SCORE_URL to REQUIRED_SETTINGS but never set the value, so the api refuses to start and exits 78.
  - [8d5220be023d58/log/69] "FATAL: required setting FRAUD_SCORE_URL is not set; refusing to start"
  - [8d5220be023d58/env/REQUIRED_SETTINGS] "REQUIRED_SETTINGS=PAYMENTS_DSN,PARTNER_KEY_REF,FRAUD_SCORE_URL"
- scout-S2-1 on 867e32be110d18: symptom dependency_down (0.8): Its upstream api machines on v3 crash-loop with exit 78, so web requests pile up and exhaust the worker pool.
  - [867e32be110d18/log/61] "request queue full: 0 of 8 workers free, 204 requests waiting"
  - [867e32be110d18/env/UPSTREAM] "UPSTREAM=http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S2-2 on 0803426f947938: symptom dependency_down (0.8): The web machine's worker pool is exhausted because its upstream api machines crash-loop and are down, so requests pile up and health checks return 500.
  - [0803426f947938/log/61] "request queue full: 0 of 8 workers free, 285 requests waiting"
  - [0803426f947938/log/56] "upstream http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S2-2 on 8d5220be023d58: faulty bad_release (0.9): api release v2 added FRAUD_SCORE_URL to REQUIRED_SETTINGS but never set the value, so every v3 api machine exits with code 78 and crash-loops.
  - [8d5220be023d58/log/69] "FATAL: required setting FRAUD_SCORE_URL is not set; refusing to start"
  - [8d5220be023d58/env/REQUIRED_SETTINGS] "REQUIRED_SETTINGS=PAYMENTS_DSN,PARTNER_KEY_REF,FRAUD_SCORE_URL"
- scout-S3-1 on 8d5206fe267798: symptom dependency_down (0.8): Web machine's upstream api pool is down (api v3 machines crash-loop on missing FRAUD_SCORE_URL), so requests time out and the worker queue fills.
  - [8d5206fe267798/log/62] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
  - [8d5206fe267798/log/61] "request queue full: 0 of 8 workers free, 140 requests waiting"
- scout-S3-1 on 8d5220be023d58: faulty missing_setting (0.9): api v2 release added FRAUD_SCORE_URL to REQUIRED_SETTINGS but never set its value, so api v3 refuses to start and exits 78 until max restarts.
  - [8d5220be023d58/log/69] "FATAL: required setting FRAUD_SCORE_URL is not set; refusing to start"
  - [8d5220be023d58/log/99] "machine has reached its max restart count of 3"
- scout-S3-2 on 8d5220be023d58: faulty bad_release (0.9): Release v3 added FRAUD_SCORE_URL to REQUIRED_SETTINGS but never set the value, so the api refuses to start with exit code 78 and exhausts its restart count.
  - [8d5220be023d58/log/69] "FATAL: required setting FRAUD_SCORE_URL is not set; refusing to start"
  - [8d5220be023d58/env/REQUIRED_SETTINGS] "REQUIRED_SETTINGS=PAYMENTS_DSN,PARTNER_KEY_REF,FRAUD_SCORE_URL"
- scout-S3-2 on 8d5206fe267798: symptom dependency_down (0.9): The web machine's upstream api calls time out because the api machines (release v3) are down, exhausting its worker pool and failing its http health check.
  - [8d5206fe267798/log/62] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
  - [8d5206fe267798/log/61] "request queue full: 0 of 8 workers free, 140 requests waiting"
- scout-S1-1 on 867e32be110d18: symptom dependency_down (0.6): The web machine's worker pool is exhausted because its upstream api.process.swarm-lab-REDACTED.internal:8080 times out, so requests pile up and the http health check returns 500.
  - [867e32be110d18/log/18] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
  - [867e32be110d18/log/61] "request queue full: 0 of 8 workers free, 204 requests waiting"
- scout-S1-1 on 85d5e2f4ed5398: symptom dependency_down (0.5): This web machine intermittently fails its health check for the same reason: its upstream api endpoint times out, causing slow requests and health check failures.
  - [85d5e2f4ed5398/log/63] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
  - [85d5e2f4ed5398/log/61] "Health check 'http' on port 8080 has failed. Your app is not responding properly."
- scout-S1-2 on 0803426f947938: faulty bad_release (0.6): Release v2 set RATE_LIMIT_RPS=500, which saturates the 8-worker pool so every request queues and the http health check returns 500; the api upstream is healthy, so the fault is local to this web machine.
  - [release/web/v2] "RATE_LIMIT_RPS: (unset) -> 500"
  - [0803426f947938/log/61] "request queue full: 0 of 8 workers free, 285 requests waiting"
- scout-S1-2 on 867e32be110d18: faulty bad_release (0.6): Same v2 release with RATE_LIMIT_RPS=500 exhausts the worker pool, causing the identical 500 worker-pool-exhausted health failure.
  - [867e32be110d18/check/http] "worker pool exhausted: 0 of 8 workers free"
  - [867e32be110d18/env/RATE_LIMIT_RPS] "setting RATE_LIMIT_RPS=500"
- scout-S1-3 on 867e32be110d18: faulty bad_release (0.6): Release v2 set RATE_LIMIT_RPS=500 on web machines, which floods the 8-worker pool so all workers stay busy and requests queue up, exhausting the pool and returning 500s.
  - [867e32be110d18/env/RATE_LIMIT_RPS] "setting RATE_LIMIT_RPS=500"
  - [867e32be110d18/log/61] "request queue full: 0 of 8 workers free, 204 requests waiting"
- scout-S1-3 on 0803426f947938: faulty bad_release (0.6): Same v2 release with RATE_LIMIT_RPS=500 exhausts the worker pool, causing 500s on health checks.
  - [0803426f947938/env/RATE_LIMIT_RPS] "setting RATE_LIMIT_RPS=500"
  - [0803426f947938/check/http] "worker pool exhausted: 0 of 8 workers free"
- scout-S2-1 on 8d5206fe267798: symptom dependency_down (0.5): Web v2's worker pool is exhausted because its upstream api calls time out, but the api machines are healthy, so the fault is in how this web machine reaches api (its own request handling/upstream path), not in api itself.
  - [8d5206fe267798/log/62] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
  - [8d5206fe267798/log/61] "request queue full: 0 of 8 workers free, 140 requests waiting"
- scout-S2-2 on 8d5206fe267798: symptom dependency_down (0.6): Web workers are all blocked waiting on the api upstream, which times out, exhausting the 8-worker pool and failing the http health check.
  - [8d5206fe267798/log/62] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
  - [8d5206fe267798/log/61] "request queue full: 0 of 8 workers free, 140 requests waiting"
- scout-S2-2 on 867e32be110d18: symptom dependency_down (0.6): Same pattern: web v2 workers blocked on the api upstream timing out, exhausting the worker pool and returning 500s.
  - [867e32be110d18/log/18] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
  - [867e32be110d18/check/http] "worker pool exhausted: 0 of 8 workers free"
- scout-S2-3 on 8d5206fe267798: symptom dependency_down (0.5): The web machine's requests to its api upstream time out, exhausting its 8-worker pool and failing the http health check; the api group itself reports passing, so the fault is in how this machine reaches the api (or the api's own downstream), not in the web process.
  - [8d5206fe267798/log/62] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
  - [8d5206fe267798/log/61] "request queue full: 0 of 8 workers free, 140 requests waiting"

Claims sent back by the evidence check: 2

## Lead

Diagnosis: api release v2 added FRAUD_SCORE_URL to REQUIRED_SETTINGS without ever providing the value, so api machines on v2/v3 refuse to start and exit 78, crash-looping to max restarts. The web machines (S2, S3) fail only because their upstream api is down, so they recover once api is fixed. Round 2: The remaining S1/S2 web machines run the same v2 release as 67 healthy web machines, so the release is not what breaks them; their worker pools are wedged (all 8 workers stuck on hung upstream calls) and a restart clears the wedged processes. The api group is healthy, so the upstream timeouts are a symptom of the stuck web workers, not an api fault.
- evidence [8d5220be023d58/log/69] "FATAL: required setting FRAUD_SCORE_URL is not set; refusing to start"
- evidence [8d5220be023d58/event/0] "exit_code=78 oom_killed=false requested_stop=false"
- evidence [release/api/v2] "REQUIRED_SETTINGS: PAYMENTS_DSN,PARTNER_KEY_REF -> PAYMENTS_DSN,PARTNER_KEY_REF,FRAUD_SCORE_URL"
- evidence [867e32be110d18/log/61] "request queue full: 0 of 8 workers free, 204 requests waiting"
- plan: rollback_release on S1 to v1
- plan: restart_machine on R2.S1
- plan: restart_machine on R2.S2
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v1 | 8d5220be023d58 | yes | no | 26 | verified: started; http passing (ok) |
| rollback_release to v1 | 813e2db953dd28 | yes | no | 31 | verified: started; http passing (ok) |
| rollback_release to v1 | 872290f02ed068 | yes | no | 31 | verified: started; http passing (ok) |
| rollback_release to v1 | 8116136c90d578 | yes | no | 31 | verified: started; http passing (ok) |
| rollback_release to v1 | 83d3de1a74e528 | yes | no | 31 | verified: started; http passing (ok) |
| rollback_release to v1 | 8e64d9b7193778 | yes | no | 31 | verified: started; http passing (ok) |
| rollback_release to v1 | 857274db4554d8 | yes | no | 31 | verified: started; http passing (ok) |
| rollback_release to v1 | d8934d5a1e5968 | yes | no | 31 | verified: started; http passing (ok) |
| rollback_release to v1 | 80d0d9f640e7d8 | yes | no | 31 | verified: started; http passing (ok) |
| restart_machine | 867e32be110d18 | yes | no | 24 | verified: started; http passing (ok) |
| restart_machine | 0803426f947938 | yes | no | 24 | verified: started; http passing (ok) |
| restart_machine | 8d5206fe267798 | yes | no | 24 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto** after 2 round(s); unhealthy machines before 12, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 14 agents, 95 LLM calls, 393,681 tokens, 359 s
