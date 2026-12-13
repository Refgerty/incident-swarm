# Incident 512: bad_release/oom on api + wedged_process on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/oom on api: api v26 (full rollout, 12 machines): cache of 384 MB on a 256 MB machine; then LOG_FORMAT=logfmt on top, which kept the fault; expected: rollback_release to one of v1, v2, v5, v8, v11, v14, v15, v16, v19, v20, v21, v22, v23, v24, v25
- wedged_process on web: 2 web machine(s): worker pool wedged until a restart; expected: restart_machine
- red herring: harmless release web v32: HTTP_KEEPALIVE_S=75, OTEL_SAMPLE_RATE=0.1

## Alert

Alert 11:02:10Z, app swarm-lab-REDACTED: health checks failing: web 70 of 70 machines failing (ewr 23, iad 24, ord 23); api 12 of 12 machines failing (ewr 4, iad 4, ord 4); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 22, iad 23, ord 23, release v32: started; http critical (503 Service Unavailable | upstream unavailable) [68 machine(s)]
- S2: api in ewr 4, iad 4, ord 4, release v27: stopped; http warning (the machine hasn't started) [12 machine(s)]
- S3: web in ewr 1, iad 1, release v32: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [2 machine(s)]
- S4: web in ewr 2, iad 2, ord 2, release v32: stopped on purpose (standby) [6 machine(s)]
- S5: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]
- R2.S1: web in ewr 1, iad 1, release v32: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [2 machine(s)]
- R2.S2: web in ewr 22, iad 23, ord 23, release v32: healthy [68 machine(s)]
- R2.S3: api in ewr 4, iad 4, ord 4, release v25: healthy [12 machine(s)]
- R2.S4: web in ewr 2, iad 2, ord 2, release v32: stopped on purpose (standby) [6 machine(s)]
- R2.S5: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 0000000000000f: symptom dependency_down (0.6), cause from api: Web is fine itself but its upstream api group is down (all api machines stopped), so it returns 503 upstream unavailable.
  - [0000000000000f/log/99] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -2] Name does not resolve"
  - [0000000000000f/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-2 on 00000000000010: symptom dependency_down (0.8), cause from api: The web machine is fine itself; its upstream api group is down (all 12 api machines stopped at 11:02:10Z), so web health checks return 503 upstream unavailable.
  - [00000000000010/log/97] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -2] Name does not resolve"
  - [00000000000010/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S2-1 on 00000000000001: faulty oom (0.8), cause from api: Release v26 raised CACHE_MB from 24 to 384 on a 256 MB machine, so the api process is killed while warming its cache at startup and never starts.
  - [00000000000001/log/93] "api v26: warming cache: 384 MB, entries expire after 300 s"
  - [00000000000001/env/CACHE_MB] "setting CACHE_MB=384"
- scout-S2-2 on 00000000000004: faulty oom (0.9), cause from api: Release v26 raised CACHE_MB from 24 to 384 on a 256 MB machine, so the api process is killed while warming its cache and the machine never starts.
  - [00000000000004/log/86] "warming cache: 384 MB"
  - [release/api/v26] "CACHE_MB: 24 -> 384"
- scout-S3-1 on 0000000000001d: symptom dependency_down (0.7), cause from api: The web machine's worker pool is exhausted because every request to the api upstream fails: all api machines are stopped (never started) after release v27, so web requests pile up and time out.
  - [0000000000001d/log/86] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [0000000000001d/log/85] "listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S3-1 on 00000000000035: symptom dependency_down (0.7), cause from api: Same as the other web machine: worker pool exhausted because the api upstream is down (all api machines stopped after release v27).
  - [00000000000035/check/http] "worker pool exhausted: 0 of 8 workers free"
  - [00000000000035/env/UPSTREAM] "UPSTREAM=http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S3-2 on 00000000000035: symptom dependency_down (0.7), cause from api: The web machine is healthy itself but its worker pool is exhausted by requests waiting on the api upstream, which is down (all api machines stopped at 11:02:10Z after release v26 raised CACHE_MB to 384 on 256 MB machines).
  - [00000000000035/log/96] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [00000000000035/log/95] "listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S3-2 on 0000000000001d: symptom dependency_down (0.6), cause from api: Same as 00000000000035: the web machine is fine but its workers are exhausted waiting on the stopped api upstream.
  - [00000000000035/log/96] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [00000000000001/state] "stopped, release v27, memory 256 MB, health checks failing since 11:02:10Z"
- scout-S1-1 on 0000000000001d: faulty wedged_process (0.6): Web v32 still answers but its 8 workers are all stuck and the request queue is full (212 waiting), so every request returns 500 with 'worker pool exhausted'.
  - [0000000000001d/log/86] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [0000000000001d/log/87] "request queue full: 0 of 8 workers free, 212 requests waiting"
- scout-S1-1 on 00000000000035: faulty wedged_process (0.6): Same as 0000000000001d: web v32 answers but all 8 workers are used up and the queue stays full, returning 500s.
  - [00000000000035/check/http] "worker pool exhausted: 0 of 8 workers free"
- scout-S1-2 on 00000000000035: faulty wedged_process (0.6): After the v29/v32 churn this web machine's worker pool is permanently exhausted (0 of 8 workers free, 212 requests waiting), so it answers every request with 500 while its upstream api is healthy.
  - [00000000000035/check/http] "worker pool exhausted: 0 of 8 workers free"
  - [00000000000035/log/96] "request queue full: 0 of 8 workers free, 212 requests waiting"
- scout-S1-2 on 0000000000001d: faulty wedged_process (0.6): Same signature: its worker pool is used up and stays so (0 of 8 workers free, 212 requests waiting) while its upstream api is healthy, so it returns 500 to every request.
  - [0000000000001d/check/http] "worker pool exhausted: 0 of 8 workers free"
  - [0000000000001d/log/86] "request queue full: 0 of 8 workers free, 212 requests waiting"
- scout-S1-3 on 0000000000001d: faulty wedged_process (0.6): Web v32 on this machine has all 8 workers stuck and a 212-request queue that never drains, so its health check returns 500 worker-pool-exhausted while api and partner are healthy.
  - [0000000000001d/log/86] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [0000000000001d/log/87] "request queue full: 0 of 8 workers free, 212 requests waiting"
- scout-S1-3 on 00000000000035: faulty wedged_process (0.6): Same signature: web v32 with all workers used up and a stuck request queue, while its upstream api is healthy.
  - [00000000000035/check/http] "worker pool exhausted: 0 of 8 workers free"
  - [00000000000035/state] "health checks failing since 11:02:10Z"

Claims sent back by the evidence check: 4

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: The api group was pushed to release v26, which raised CACHE_MB from 24 to 384 on 256 MB machines, causing OOM kills and leaving all 12 api machines stopped; web's 503/500 failures are only because its api dependency is down. The fix is to roll the api machines back to v25 (the last release before th
- evidence [00000000000004/log/86] "11:02:10 INFO  api v26: warming cache: 384 MB, entries expire after 300 s"
- evidence [release/api/v26] "2026-12-12T11:02:10Z api v26 deployed to 12 machine(s): CACHE_MB: 24 -> 384"
- evidence [00000000000004/state] "api-iad-01 (api, iad): stopped, release v27, memory 256 MB, health checks failing since 11:02:10Z"
- evidence [00000000000001/log/93] "11:02:10 INFO  api v26: warming cache: 384 MB, entries expire after 300 s"
- plan: rollback_release on S2 to v25
- plan: restart_machine on R2.S1
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v25 | 00000000000001 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v25 | 00000000000004 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v25 | 00000000000005 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v25 | 00000000000006 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v25 | 00000000000007 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v25 | 00000000000008 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v25 | 00000000000009 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v25 | 0000000000000a | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v25 | 0000000000000b | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v25 | 0000000000000c | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v25 | 0000000000000d | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v25 | 0000000000000e | yes | no | 0 | verified: started; http passing (ok) |

... and 2 more (2 verified)

## Outcome

- status: **resolved_auto** after 2 round(s); unhealthy machines before 82, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 11 agents, 79 LLM calls, 388,808 tokens, 33 s
