# Incident 505: bad_release/leak on api + bad_release/leak on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/leak on api: api v12 (rollout to iad only, 4 machines): cache eviction switched off: memory grows until the OOM killer; then HTTP_KEEPALIVE_S=75 on top, which kept the fault; expected: rollback_release to one of v1, v2, v5, v8, v11
- bad_release/leak on web: web v14 (partial rollout, 40 machines): cache eviction switched off: memory grows until the OOM killer; then RATE_LIMIT_RPS=500 on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v6, v7, v8, v9, v12, v13
- red herring: harmless release web v13: HTTP_KEEPALIVE_S=75, OTEL_SAMPLE_RATE=0.1

## Alert

Alert 10:59:34Z, app swarm-lab-REDACTED: health checks failing: web 40 of 70 machines failing (ewr 13, iad 13, ord 14); api 4 of 12 machines failing (iad 4); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 13, iad 13, ord 14, release v15: stopped; http warning (the machine hasn't started) [40 machine(s)]
- S2: api in iad 4, release v13: stopped; http warning (the machine hasn't started) [4 machine(s)]
- S3: web in ewr 10, iad 11, ord 9, release v13: healthy [30 machine(s)]
- S4: api in ewr 3, ord 4, release v8: healthy [7 machine(s)]
- S5: web in ewr 2, iad 2, ord 2, release v13: stopped on purpose (standby) [6 machine(s)]
- S6: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]
- S7: api in ewr 1, release v5: healthy [1 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 0000000000000f: faulty oom (0.8), cause from web: Release v14 set CACHE_TTL_S=0 (eviction disabled), so the request cache grows unbounded past the 256 MB limit and the machine is OOM-killed while starting; v15 kept the bad setting.
  - [0000000000000f/log/30] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
  - [0000000000000f/log/35] "memory pressure: request cache holds 192 MB and keeps growing"
- scout-S1-1 on 00000000000013: faulty oom (0.8), cause from web: Same v14 CACHE_TTL_S=0 change disables cache eviction, memory grows past 256 MB and the machine is OOM-killed.
  - [00000000000013/log/63] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
  - [00000000000013/log/69] "memory pressure: request cache holds 192 MB and keeps growing"
- scout-S1-2 on 00000000000013: faulty memory_leak (0.8), cause from web: Release v14 set CACHE_TTL_S=0 (eviction disabled), so the request cache grows without bound until the 256 MB machine is OOM-killed and cannot start.
  - [release/web/v14] "CACHE_TTL_S: 300 -> 0"
  - [00000000000013/log/63] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
- scout-S1-3 on 00000000000015: faulty oom (0.8), cause from web: Release v14 set CACHE_TTL_S=0 (eviction disabled), so the request cache grew past the 256 MB limit and the machine was OOM-killed at startup, leaving it stopped on v15.
  - [00000000000015/log/63] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
  - [00000000000015/log/69] "memory pressure: request cache holds 192 MB and keeps growing"
- scout-S2-1 on 00000000000004: faulty oom (0.8), cause from api: Release v12 set CACHE_TTL_S=0 (eviction disabled), so the request cache grows past the 256 MB limit and the machine is OOM-killed at startup, leaving it stopped.
  - [00000000000004/log/24] "warming cache: 24 MB, entries expire after 0 s (eviction disabled)"
  - [00000000000004/log/27] "memory pressure: request cache holds 48 MB and keeps growing"
- scout-S2-1 on 00000000000005: faulty oom (0.8), cause from api: Same v12 release disabled cache eviction (CACHE_TTL_S=0), so the cache grows past 256 MB and the machine is OOM-killed at startup.
  - [00000000000005/log/28] "warming cache: 24 MB, entries expire after 0 s (eviction disabled)"
  - [00000000000005/log/33] "memory pressure: request cache holds 192 MB and keeps growing"
- scout-S2-2 on 00000000000005: faulty memory_leak (0.8), cause from api: Release v12 set CACHE_TTL_S=0 (eviction disabled), so the request cache grows unbounded until the 256 MB machine is OOM-killed and stops starting.
  - [00000000000005/log/28] "warming cache: 24 MB, entries expire after 0 s (eviction disabled)"
  - [00000000000005/log/30] "memory pressure: request cache holds 48 MB and keeps growing"
- scout-S2-2 on 00000000000004: faulty memory_leak (0.8), cause from api: Same v12 release with CACHE_TTL_S=0 disables eviction, so its cache grows until the machine is OOM-killed and stops.
  - [00000000000004/log/24] "warming cache: 24 MB, entries expire after 0 s (eviction disabled)"
  - [00000000000004/log/30] "memory pressure: request cache holds 192 MB and keeps growing"
- scout-S2-2 on 0000000000000b: faulty memory_leak (0.6), cause from api: Same v12 release with CACHE_TTL_S=0 disables eviction, so its cache grows until the machine is OOM-killed and stops.
  - [00000000000005/log/28] "warming cache: 24 MB, entries expire after 0 s (eviction disabled)"
- scout-S2-2 on 0000000000000c: faulty memory_leak (0.6), cause from api: Same v12 release with CACHE_TTL_S=0 disables eviction, so its cache grows until the machine is OOM-killed and stops.
  - [00000000000005/log/28] "warming cache: 24 MB, entries expire after 0 s (eviction disabled)"
- scout-S2-3 on 0000000000000b: faulty memory_leak (0.8), cause from api: Release v12 set CACHE_TTL_S=0 (eviction disabled), so the request cache grows unbounded until the 256 MB machine is OOM-killed and stays stopped.
  - [0000000000000b/log/23] "warming cache: 24 MB, entries expire after 0 s (eviction disabled)"
  - [0000000000000b/log/25] "memory pressure: request cache holds 48 MB and keeps growing"
- scout-S2-3 on 00000000000004: faulty memory_leak (0.7), cause from api: Same v12 release with CACHE_TTL_S=0 disables eviction; the cache grows past the 256 MB limit and the machine is killed and stopped.
  - [00000000000004/log/24] "warming cache: 24 MB, entries expire after 0 s (eviction disabled)"
  - [00000000000004/log/30] "memory pressure: request cache holds 192 MB and keeps growing"

Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: Web machines on v14/v15 (40 machines) are OOM-killed because v14 set CACHE_TTL_S to 0 and v15 raised RATE_LIMIT_RPS to 500, causing memory growth; api machines on v13 in iad are OOM-killed by the same CACHE_TTL_S=0 change introduced in v12 and kept in v13. The fix is to roll web back to v13 (last re
- evidence [release/web/v14] "2026-12-12T10:59:33Z web v14 deployed to 40 machine(s): CACHE_TTL_S: 300 -> 0; FEATURE_NEW_CHECKOUT: (unset) -> off"
- evidence [release/web/v15] "2026-12-12T10:59:34Z web v15 deployed to 40 machine(s): RATE_LIMIT_RPS: (unset) -> 500"
- evidence [0000000000000f/event/0] "10:59:34Z update stopped (by flyd)"
- evidence [00000000000013/log/63] "10:59:34 INFO  web v14: warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
- plan: rollback_release on S1 to v13
- plan: rollback_release on S2 to v11
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v11 | 00000000000004 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v11 | 00000000000005 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v11 | 0000000000000b | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v11 | 0000000000000c | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v13 | 0000000000000f | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v13 | 00000000000013 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v13 | 00000000000015 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v13 | 00000000000016 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v13 | 00000000000018 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v13 | 0000000000001b | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v13 | 0000000000001c | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v13 | 0000000000001f | yes | no | 0 | verified: started; http passing (ok) |

... and 32 more (32 verified)

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 44, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 50 LLM calls, 244,864 tokens, 21 s
