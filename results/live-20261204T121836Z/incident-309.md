# Incident 309: bad_release/leak on web + bad_release/bad_upstream on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/leak on web: web v19 (full rollout, 76 machines): cache eviction switched off: memory grows until the OOM killer; then LOG_FORMAT=json, FEATURE_NEW_CHECKOUT=on on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v6, v7, v8, v9, v10, v13, v14, v15, v16, v17, v18
- bad_release/bad_upstream on api: api v29 (partial rollout, 4 machines): upstream changed to http://partner.process.swarm-lab-REDACTED.internal:8443, where nothing answers; then LOG_FORMAT=json, RATE_LIMIT_RPS=500 on top, which kept the fault; expected: rollback_release to one of v1, v4, v5, v6, v7, v10, v13, v16, v17, v18, v21, v22, v23, v24, v27, v28
- red herring: harmless release api v28: FEATURE_SEARCH_V2=on

## Alert

Alert 12:35:28Z, app swarm-lab-REDACTED: health checks failing: web 70 of 70 machines failing (ewr 23, iad 24, ord 23); api 4 of 12 machines failing (ewr 1, iad 1, ord 2); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 22, iad 24, ord 23, release v20: stopped; http warning (the machine hasn't started); last exit oom_killed [69 machine(s)]
- S2: api in iad 1, ord 2, release v30: started; http critical (connect: connection refused) [3 machine(s)]
- S3: api in ewr 1, release v30: started; http critical (503 Service Unavailable | partner unavailable) [1 machine(s)]
- S4: web in ewr 1, release v20: stopped; http warning (the machine hasn't started); last exit exit_code=-1 [1 machine(s)]
- S5: api in ewr 3, iad 3, ord 2, release v28: healthy [8 machine(s)]
- S6: web in ewr 2, iad 2, ord 2, release v20: stopped on purpose (standby) [6 machine(s)]
- S7: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 84137db2ed0d08: faulty oom (0.9): Release v19 set CACHE_TTL_S to 0, disabling cache eviction, so the request cache grows unbounded and the 256 MB machine is OOM-killed repeatedly until it hits max restart count.
  - [84137db2ed0d08/log/84] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
  - [84137db2ed0d08/log/88] "memory pressure: request cache holds 96 MB and keeps growing"
- scout-S1-1 on 897335c6245d98: faulty oom (0.8): Same v19 CACHE_TTL_S=0 change disables cache eviction, causing unbounded cache growth and OOM kills.
  - [897335c6245d98/log/57] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
  - [897335c6245d98/log/87] "memory pressure: request cache holds 96 MB and keeps growing"
- scout-S1-2 on 867e32be110d18: faulty oom (0.9): Release v19 set CACHE_TTL_S to 0, disabling cache eviction, so the request cache grows unbounded and the process is OOM-killed repeatedly until it hits the max restart count.
  - [867e32be110d18/log/82] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
  - [867e32be110d18/log/87] "memory pressure: request cache holds 96 MB and keeps growing"
- scout-S1-2 on 897335c6245d98: faulty oom (0.9): Same v19 CACHE_TTL_S=0 change disables cache eviction, causing unbounded cache growth and repeated OOM kills.
  - [897335c6245d98/log/83] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
  - [897335c6245d98/log/87] "memory pressure: request cache holds 96 MB and keeps growing"
- scout-S2-1 on 857274db4554d8: faulty bad_release (0.8): Release v29 changed UPSTREAM to port 8443, but the partner service listens on 8080, so the api's calls to the partner are refused and its own http check fails.
  - [857274db4554d8/log/60] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8443: [Errno 111] Connection refused"
  - [857274db4554d8/env/UPSTREAM] "UPSTREAM=http://partner.process.swarm-lab-REDACTED.internal:8443"
- scout-S2-1 on 80d0d9f640e7d8: faulty bad_release (0.7): Same v29/v30 release set UPSTREAM to partner port 8443 which refuses connections, so this api machine's health check fails.
  - [80d0d9f640e7d8/env/UPSTREAM] "UPSTREAM=http://partner.process.swarm-lab-REDACTED.internal:8443"
  - [80d0d9f640e7d8/check/http] "critical: connect: connection refused"
- scout-S2-2 on 80d0d9f640e7d8: faulty wrong_port (0.8): Release v29 changed UPSTREAM to port 8443, but the partner service listens on 8080, so the api's calls to the partner are refused and its own health check fails.
  - [80d0d9f640e7d8/env/UPSTREAM] "UPSTREAM=http://partner.process.swarm-lab-REDACTED.internal:8443"
  - [80d0d9f640e7d8/log/60] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8443: [Errno 111] Connection refused"
- scout-S3-1 on 872290f02ed068: faulty bad_release (0.9): Release v29 changed UPSTREAM to partner port 8443, but the partner service listens on 8080, so every call is refused and the api returns 503.
  - [872290f02ed068/env/UPSTREAM] "http://partner.process.swarm-lab-REDACTED.internal:8443"
  - [872290f02ed068/log/60] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8443: [Errno 111] Connection refused"
- scout-S3-2 on 872290f02ed068: faulty wrong_port (0.9): Release v29 changed UPSTREAM to port 8443, but the partner service listens on 8080, so every call is refused and the api returns 503.
  - [872290f02ed068/log/60] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8443: [Errno 111] Connection refused"
  - [872290f02ed068/env/UPSTREAM] "UPSTREAM=http://partner.process.swarm-lab-REDACTED.internal:8443"
- scout-S4-1 on 897335c6245d98: faulty oom (0.9): The web process is OOM-killed because release v19 set CACHE_TTL_S=0 (eviction disabled), so the request cache grows unbounded until it exhausts the 256 MB machine and the process is SIGKILLed, hitting the max restart count.
  - [897335c6245d98/log/83] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
  - [897335c6245d98/log/87] "memory pressure: request cache holds 96 MB and keeps growing"
- scout-S4-2 on 897335c6245d98: faulty oom (0.9): The web process repeatedly grows its request cache (48 MB -> 96 MB) and is OOM-killed on a 256 MB machine, hitting the max restart count and staying stopped.
  - [897335c6245d98/log/86] "memory pressure: request cache holds 48 MB and keeps growing"
  - [897335c6245d98/log/87] "memory pressure: request cache holds 96 MB and keeps growing"
- scout-S4-2 on 897335c6245d98: faulty bad_release (0.8): Release v19 set CACHE_TTL_S to 0, disabling cache eviction, so the request cache grows unbounded and OOMs the 256 MB web machines.
  - [release/web/v19] "CACHE_TTL_S: 300 -> 0"
  - [897335c6245d98/log/83] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"

Claims sent back by the evidence check: 1

## Lead

Diagnosis: Release v19 set CACHE_TTL_S=0 on web, disabling cache eviction so the request cache grows unbounded until the 256 MB machines are OOM-killed and hit max restart count (S1/S4). Separately, release v29 changed api's UPSTREAM to partner port 8443 while the partner listens on 8080, so api calls are refused and its health checks fail (S2/S3).
- evidence [release/web/v19] "CACHE_TTL_S: 300 -> 0"
- evidence [84137db2ed0d08/log/84] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
- evidence [84137db2ed0d08/log/89] "Out of memory: Killed process 595 (python3)"
- evidence [release/api/v29] "UPSTREAM: http://partner.process.swarm-lab-REDACTED.internal:8080 -> http://partner.process.swarm-lab-"
- plan: rollback_release on S1 to v18
- plan: rollback_release on S4 to v18
- plan: rollback_release on S2 to v28
- plan: rollback_release on S3 to v28
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v28 | 857274db4554d8 | yes | no | 26 | verified: started; http passing (ok) |
| rollback_release to v28 | 80d0d9f640e7d8 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v28 | d8d0496c6e3d28 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v28 | 872290f02ed068 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v18 | 84137db2ed0d08 | yes | no | 26 | verified: started; http passing (ok) |
| rollback_release to v18 | 867e32be110d18 | yes | no | 30 | verified: started; http passing (ok) |
| rollback_release to v18 | d893431f0915d8 | yes | no | 30 | verified: started; http passing (ok) |
| rollback_release to v18 | 822d90a7491e48 | yes | no | 30 | verified: started; http passing (ok) |
| rollback_release to v18 | 85e357a4951338 | yes | no | 30 | verified: started; http passing (ok) |
| rollback_release to v18 | 8750d4f09e7548 | yes | no | 30 | verified: started; http passing (ok) |
| rollback_release to v18 | 841145a27352e8 | yes | no | 30 | verified: started; http passing (ok) |
| rollback_release to v18 | 8e5e39b79de108 | yes | no | 30 | verified: started; http passing (ok) |

... and 68 more (68 verified)
- blocked: rollback_release to v18 on 897335c6245d98: another action already targets it
- blocked: rollback_release to v18 on 85d5e2f4ed5398: another action already targets it
- blocked: rollback_release to v18 on 185d52dc02e018: another action already targets it
- blocked: rollback_release to v18 on 841145a27352e8: another action already targets it
- blocked: rollback_release to v18 on 8e5e39b79de108: another action already targets it
- blocked: rollback_release to v18 on 89d52ec6160638: another action already targets it
- blocked: rollback_release to v18 on 68356def2ddd18: another action already targets it
- blocked: rollback_release to v18 on 8750d4f09e7548: another action already targets it
- blocked: rollback_release to v18 on 84391dc2d46248: another action already targets it
- blocked: rollback_release to v18 on d893431f0915d8: another action already targets it
- blocked: rollback_release to v18 on 8d5206fe267798: another action already targets it
- blocked: rollback_release to v18 on 8dd329ae36d078: another action already targets it

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 74, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 9 agents, 55 LLM calls, 254,615 tokens, 233 s
