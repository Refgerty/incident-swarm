# Incident 306: bad_release/bad_upstream on web + wedged_process on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/bad_upstream on web: web v11 (rollout to ord only, 23 machines): upstream changed to http://api-v2.process.swarm-lab-REDACTED.internal:8080, where nothing answers; then HTTP_KEEPALIVE_S=30, LOG_FORMAT=logfmt on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v6, v7, v8, v9, v10
- wedged_process on web: 3 web machine(s): worker pool wedged until a restart; expected: restart_machine
- red herring: harmless release api v17: LOG_FORMAT=logfmt

## Alert

Alert 11:13:35Z, app swarm-lab-REDACTED: health checks failing: web 26 of 70 machines failing (ewr 2, iad 1, ord 23); api 0 of 12 machines failing; partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ord 21, release v12: started; http critical (503 Service Unavailable | upstream unavailable) [21 machine(s)]
- S2: web in ewr 2, iad 1, release v10: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [3 machine(s)]
- S3: web in ord 2, release v12: started; http critical (connect: connection refused) [2 machine(s)]
- S4: web in ewr 21, iad 23, release v10: healthy [44 machine(s)]
- S5: api in ewr 4, iad 4, ord 4, release v17: healthy [12 machine(s)]
- S6: web in ewr 2, iad 2, ord 2, release v10: stopped on purpose (standby) [6 machine(s)]
- S7: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 287ded0a69e708: faulty bad_release (0.9): Release v11 changed UPSTREAM to api-v2.process.swarm-lab-REDACTED.internal, a hostname that does not resolve (Name has no usable address), so web returns 503; the real api machines listen as api.process.
  - [287ded0a69e708/env/UPSTREAM] "UPSTREAM=http://api-v2.process.swarm-lab-REDACTED.internal:8080"
  - [287ded0a69e708/log/60] "upstream http://api-v2.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -5] Name has no usable address"
- scout-S1-1 on 8d5220be023d58: healthy none (0.8): api machine is started, health check passing, and serves on port 8080; the web failure is a bad upstream hostname, not an api fault.
  - [8d5220be023d58/check/http] "health check http: passing: ok"
  - [8d5220be023d58/log/96] "Health check 'http' on port 8080 is now passing."
- scout-S1-2 on 82027dc7990368: faulty bad_release (0.9): Release v11 changed UPSTREAM to api-v2.process.swarm-lab-REDACTED.internal, a hostname that does not resolve, so every upstream call fails with 'Name has no usable address' and the health check returns 503.
  - [release/web/v11] "UPSTREAM: http://api.process.swarm-lab-REDACTED.internal:8080 -> http://api-v2.process.swarm-lab-REDACTED.internal:8080"
  - [82027dc7990368/log/60] "upstream http://api-v2.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -5] Name has no usable address"
- scout-S2-1 on 68356def2ddd18: faulty hung_process (0.6): All 8 worker threads are stuck (0 free, hundreds queued) so the web process cannot serve requests, producing 500s and failing health checks; the upstream api is healthy so the fault is local to this machine's worker pool.
  - [68356def2ddd18/log/92] "request queue full: 0 of 8 workers free, 330 requests waiting"
  - [68356def2ddd18/log/93] "Health check 'http' on port 8080 has failed. Your app is not responding properly."
- scout-S2-2 on 185d52dc02e018: symptom dependency_down (0.4): The web worker pool is exhausted because its upstream api calls hang; the api machines themselves are healthy, so the fault lies in how this web machine reaches the api (or the api's own downstream), not in this machine's config.
  - [185d52dc02e018/log/94] "request queue full: 0 of 8 workers free, 379 requests waiting"
  - [185d52dc02e018/log/89] "listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S3-1 on e826740b526108: faulty bad_release (0.8): Release v11 changed UPSTREAM to http://api-v2.process.swarm-lab-REDACTED.internal:8080, a hostname that does not resolve (Name has no usable address), so the web process cannot reach its upstream and refuses connections.
  - [e826740b526108/log/60] "upstream http://api-v2.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -5] Name has no usable address"
  - [e826740b526108/env/UPSTREAM] "UPSTREAM=http://api-v2.process.swarm-lab-REDACTED.internal:8080"
- scout-S3-2 on 869532be6d4dd8: faulty bad_release (0.8): Release v11 changed UPSTREAM to the nonexistent host api-v2.process.swarm-lab-REDACTED.internal, so DNS resolution fails and the web process cannot serve, causing connection refused on its health check.
  - [869532be6d4dd8/env/UPSTREAM] "UPSTREAM=http://api-v2.process.swarm-lab-REDACTED.internal:8080"
  - [869532be6d4dd8/log/60] "upstream http://api-v2.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -5] Name has no usable address"
- scout-S3-2 on e826740b526108: faulty bad_release (0.6): Same v11/v12 release with the bad api-v2 UPSTREAM host causes DNS failure and connection refused.
  - [869532be6d4dd8/log/60] "upstream http://api-v2.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -5] Name has no usable address"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: Release v11 changed web's UPSTREAM to the nonexistent host api-v2.process.swarm-lab-REDACTED.internal, so the 23 ord machines on v11/v12 fail DNS resolution and return 503/connection refused; the api itself is healthy. The 3 S2 machines on v10 (ewr/iad) have a wedged worker pool (0 of 8 free) with the correct upstream, so they need a restart, not a rollback.
- evidence [release/web/v11] "UPSTREAM: http://api.process.swarm-lab-REDACTED.internal:8080 -> http://api-v2.process.swarm-lab-REDACTED"
- evidence [287ded0a69e708/log/60] "upstream http://api-v2.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -5] Name has no usable "
- evidence [8d5220be023d58/check/http] "health check http: passing: ok"
- evidence [68356def2ddd18/log/92] "request queue full: 0 of 8 workers free, 330 requests waiting"
- plan: rollback_release on S1 to v10
- plan: rollback_release on S3 to v10
- plan: restart_machine on S2
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v10 | 287ded0a69e708 | yes | no | 26 | verified: started; http passing (ok) |
| rollback_release to v10 | 82027dc7990368 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v10 | 87d627f0623208 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v10 | 78124ddf677358 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v10 | 683e06da303e68 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v10 | 185d379ad53618 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v10 | 78124d1c333908 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v10 | 8d962e3b0405e8 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v10 | 2870411be96d38 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v10 | 86d2e2fe623498 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v10 | d8d07e7b756168 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v10 | 2862562c061658 | yes | no | 34 | verified: started; http passing (ok) |

... and 14 more (14 verified)
- blocked: rollback_release to v10 on e826740b526108: another action already targets it
- blocked: rollback_release to v10 on 869532be6d4dd8: another action already targets it
- blocked: rollback_release to v10 on 86511ec704d298: another action already targets it
- blocked: rollback_release to v10 on 8d9512c2073ee8: another action already targets it
- blocked: rollback_release to v10 on 87d627f0623208: another action already targets it
- blocked: rollback_release to v10 on 287ded0a69e708: another action already targets it
- blocked: rollback_release to v10 on 826491a7744218: another action already targets it
- blocked: rollback_release to v10 on 78124d1c333908: another action already targets it
- blocked: rollback_release to v10 on 683e06da303e68: another action already targets it
- blocked: rollback_release to v10 on 2862e49b330108: another action already targets it
- blocked: rollback_release to v10 on 185d379ad53618: another action already targets it
- blocked: rollback_release to v10 on 2870411be96d38: another action already targets it

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 26, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 53 LLM calls, 249,337 tokens, 172 s
