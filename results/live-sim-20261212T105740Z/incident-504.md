# Incident 504: bad_release/oom on api + bad_release/bad_upstream on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/oom on api: api v9 (partial rollout, 11 machines): cache of 512 MB on a 256 MB machine; then RATE_LIMIT_RPS=200 on top, which kept the fault; expected: rollback_release to one of v1, v2, v5, v8
- bad_release/bad_upstream on web: web v10 (partial rollout, 23 machines): upstream changed to http://api-v2.process.swarm-lab-REDACTED.internal:8080, where nothing answers; then FEATURE_SEARCH_V2=on, OTEL_SAMPLE_RATE=0.1 on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v6, v7, v8, v9
- red herring: harmless release web v9: FEATURE_NEW_CHECKOUT=on

## Alert

Alert 10:58:57Z, app swarm-lab-REDACTED: health checks failing: web 23 of 70 machines failing (ewr 2, iad 11, ord 10); api 11 of 12 machines failing (ewr 3, iad 4, ord 4); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 2, iad 11, ord 10, release v11: started; http critical (503 Service Unavailable | upstream unavailable) [23 machine(s)]
- S2: api in ewr 3, iad 4, ord 4, release v10: stopped; http warning (the machine hasn't started) [11 machine(s)]
- S3: web in ewr 21, iad 13, ord 13, release v9: healthy [47 machine(s)]
- S4: web in ewr 2, iad 2, ord 2, release v9: stopped on purpose (standby) [6 machine(s)]
- S5: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]
- S6: api in ewr 1, release v5: healthy [1 machine(s)]
- R2.S1: web in ewr 2, iad 11, ord 10, release v11: started; http critical (503 Service Unavailable | upstream unavailable) [23 machine(s)]
- R2.S2: web in ewr 21, iad 13, ord 13, release v9: healthy [47 machine(s)]
- R2.S3: api in ewr 3, iad 4, ord 4, release v8: healthy [11 machine(s)]
- R2.S4: web in ewr 2, iad 2, ord 2, release v9: stopped on purpose (standby) [6 machine(s)]
- R2.S5: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]
- R2.S6: api in ewr 1, release v5: healthy [1 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 00000000000017: symptom dependency_down (0.7), cause from api: Web machine is fine itself but its upstream api-v2 host does not resolve because the api group is down (release v9 raised CACHE_MB to 512 on 256 MB machines, killing them), so web returns 503.
  - [00000000000017/log/24] "upstream http://api-v2.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -2] Name does not resolve"
  - [00000000000017/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-2 on 0000000000001d: symptom dependency_down (0.7), cause from api: Web v11 points at api-v2.process.swarm-lab-REDACTED.internal, which does not resolve; the api group it depends on is down because release api v9 raised CACHE_MB to 512 on 256 MB machines, so the api machines are killed while warming cache.
  - [0000000000001d/log/27] "upstream http://api-v2.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -2] Name does not resolve"
  - [0000000000001d/log/30] "listening on [::]:8080, upstream http://api-v2.process.swarm-lab-REDACTED.internal:8080"
- scout-S1-3 on 0000000000001f: symptom bad_upstream (0.8), cause from web: Release v10 pointed UPSTREAM at api-v2.process.swarm-lab-REDACTED.internal, which does not resolve, so web returns 503 upstream unavailable.
  - [0000000000001f/log/24] "upstream http://api-v2.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -2] Name does not resolve"
  - [0000000000001f/log/27] "listening on [::]:8080, upstream http://api-v2.process.swarm-lab-REDACTED.internal:8080"
- scout-S2-1 on 00000000000001: faulty oom (0.8), cause from api: Release v9 raised CACHE_MB from 24 to 512 on a 256 MB machine, so the api process is killed while warming its cache and never starts.
  - [00000000000001/log/86] "api v9: warming cache: 512 MB, entries expire after 300 s"
  - [00000000000001/state] "memory 256 MB"
- scout-S2-2 on 00000000000004: faulty oom (0.9): Release v9 raised CACHE_MB from 24 to 512 on a 256 MB machine, so the api is killed while warming its cache and never starts.
  - [00000000000004/env/CACHE_MB] "setting CACHE_MB=512"
  - [00000000000004/state] "memory 256 MB"
- scout-S2-3 on 00000000000005: faulty oom (0.8), cause from api: Release v9 raised CACHE_MB from 24 to 512 on a 256 MB machine, so the api is killed while warming its cache and never starts.
  - [00000000000005/log/17] "warming cache: 512 MB"
  - [00000000000005/env/CACHE_MB] "setting CACHE_MB=512"
- scout-S1-1 on 00000000000017: faulty bad_upstream (0.9), cause from web: Release v10 changed UPSTREAM to api-v2.process.swarm-lab-REDACTED.internal, which does not resolve; the real api group (api.process...) is healthy, so the web machines fail on a wrong upstream address.
  - [00000000000017/log/22] "listening on [::]:8080, upstream http://api-v2.process.swarm-lab-REDACTED.internal:8080"
  - [00000000000017/log/28] "upstream http://api-v2.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -2] Name does not resolve"
- scout-S1-1 on 0000000000001d: faulty bad_upstream (0.9), cause from web: Same v10 UPSTREAM change to the non-resolving api-v2 host; api group itself is healthy.
  - [0000000000001d/log/30] "listening on [::]:8080, upstream http://api-v2.process.swarm-lab-REDACTED.internal:8080"
  - [0000000000001d/log/31] "upstream http://api-v2.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -2] Name does not resolve"
- scout-S1-2 on 0000000000001d: faulty bad_upstream (0.9): Release v10 changed UPSTREAM to http://api-v2.process.swarm-lab-REDACTED.internal:8080, a hostname that does not resolve, so every request fails with 503 upstream unavailable.
  - [0000000000001d/log/31] "upstream http://api-v2.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -2] Name does not resolve"
  - [0000000000001d/env/UPSTREAM] "UPSTREAM=http://api-v2.process.swarm-lab-REDACTED.internal:8080"
- scout-S1-3 on 0000000000001f: faulty bad_upstream (0.9), cause from web: Release v10 changed UPSTREAM to api-v2.process.swarm-lab-REDACTED.internal, which does not resolve; the real api group (api.process...) is healthy, so this web machine fails only because it calls a nonexistent address.
  - [0000000000001f/log/24] "upstream http://api-v2.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -2] Name does not resolve"
  - [0000000000001f/log/28] "upstream http://api-v2.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -2] Name does not resolve"

Claims sent back by the evidence check: 3

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: The api group's v9 release raised CACHE_MB from 24 to 512 on 256 MB machines, causing OOM kills that stopped 11 of 12 api machines (v10 kept the same settings). Web machines on v11 fail only because their upstream api is down, and the v10 UPSTREAM change to api-v2 is a red herring since api is genui
- evidence [00000000000001/state] "api-ewr-02 (api, ewr): stopped, release v10, memory 256 MB, health checks failing since 10:58:57Z"
- evidence [00000000000001/event/0] "10:58:57Z update stopped (by flyd)"
- evidence [00000000000004/env/CACHE_MB] "setting CACHE_MB=512"
- evidence [00000000000005/env/CACHE_MB] "setting CACHE_MB=512"
- plan: rollback_release on S2 to v8
- plan: rollback_release on R2.S1 to v9
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v8 | 00000000000001 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v8 | 00000000000004 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v8 | 00000000000005 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v8 | 00000000000006 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v8 | 00000000000007 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v8 | 00000000000008 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v8 | 00000000000009 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v8 | 0000000000000b | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v8 | 0000000000000c | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v8 | 0000000000000d | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v8 | 0000000000000e | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v9 | 00000000000017 | yes | no | 0 | verified: started; http passing (ok) |

... and 22 more (22 verified)

## Outcome

- status: **resolved_auto** after 2 round(s); unhealthy machines before 34, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 11 agents, 79 LLM calls, 335,969 tokens, 36 s
