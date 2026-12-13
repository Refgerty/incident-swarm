# Incident 511: bad_release/oom on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/oom on web: web v29 (full rollout, 76 machines): cache of 900 MB on a 256 MB machine; then OTEL_SAMPLE_RATE=0.25, FEATURE_NEW_CHECKOUT=on on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v6, v7, v8, v9, v12, v13, v16, v17, v20, v23, v24, v25, v28
- red herring: harmless release api v24: RATE_LIMIT_RPS=500, FEATURE_SEARCH_V2=on

## Alert

Alert 11:01:58Z, app swarm-lab-REDACTED: health checks failing: web 70 of 70 machines failing (ewr 23, iad 24, ord 23); api 0 of 12 machines failing; partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 23, iad 24, ord 23, release v30: stopped; http warning (the machine hasn't started) [70 machine(s)]
- S2: api in ewr 4, iad 4, ord 4, release v24: healthy [12 machine(s)]
- S3: web in ewr 2, iad 2, ord 2, release v30: stopped on purpose (standby) [6 machine(s)]
- S4: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 0000000000000f: faulty oom (0.9), cause from web: Release v29 raised CACHE_MB from 16 to 900 on a 256 MB machine, so the web process is killed while warming its 900 MB cache at startup and never starts.
  - [0000000000000f/log/93] "warming cache: 900 MB"
  - [0000000000000f/env/CACHE_MB] "CACHE_MB=900"
- scout-S1-2 on 00000000000010: faulty oom (0.9), cause from web: Release v29 raised CACHE_MB from 16 to 900 on a 256 MB machine, so the process is killed while warming a 900 MB cache and never starts.
  - [00000000000010/log/83] "warming cache: 900 MB"
  - [00000000000010/env/CACHE_MB] "CACHE_MB=900"
- scout-S1-3 on 00000000000011: faulty oom (0.9), cause from web: Release v29 raised CACHE_MB from 16 to 900 on a 256 MB machine, so the process is killed while warming its cache and never starts.
  - [00000000000011/log/93] "warming cache: 900 MB, entries expire after 300 s"
  - [00000000000011/env/CACHE_MB] "setting CACHE_MB=900"

Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: Release v29 raised CACHE_MB from 16 to 900 on all web machines, causing OOM kills and stopped machines; v30 kept the bad change. Roll back web to v28, the last release before the memory growth.
- evidence [0000000000000f/log/93] "11:01:58 INFO  web v29: warming cache: 900 MB, entries expire after 300 s"
- evidence [0000000000000f/env/CACHE_MB] "setting CACHE_MB=900"
- evidence [0000000000000f/state] "web-iad-01 (web, iad): stopped, release v30, memory 256 MB, health checks failing since 11:01:58Z"
- evidence [00000000000010/log/83] "11:01:58 INFO  web v29: warming cache: 900 MB, entries expire after 300 s"
- plan: rollback_release on S1 to v28
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v28 | 0000000000000f | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v28 | 00000000000010 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v28 | 00000000000011 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v28 | 00000000000012 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v28 | 00000000000013 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v28 | 00000000000014 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v28 | 00000000000015 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v28 | 00000000000016 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v28 | 00000000000017 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v28 | 00000000000018 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v28 | 00000000000019 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v28 | 0000000000001a | yes | no | 0 | verified: started; http passing (ok) |

... and 64 more (64 verified)

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 70, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 4 agents, 18 LLM calls, 66,259 tokens, 13 s
