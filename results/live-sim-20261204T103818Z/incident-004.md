# Incident 4: bad_release/leak on web

## Ground truth (hidden from the swarm)

- bad_release/leak on web: web v7 (full rollout, 918 machines): cache eviction switched off: memory grows until the OOM killer; then OTEL_SAMPLE_RATE=0.1, HTTP_KEEPALIVE_S=30 on top, which kept the fault; expected: rollback_release to one of v1, v3, v4, v6

## Alert

Alert 10:39:01Z, app swarm-lab-REDACTED: health checks failing: web 900 of 900 machines failing (ewr 225, fra 225, iad 225, ord 225); api 0 of 80 machines failing; partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 225, fra 225, iad 225, ord 225, release v8: stopped; http warning (the machine hasn't started) [900 machine(s)]
- S2: api in ewr 20, fra 20, iad 20, ord 20, release v7: healthy [80 machine(s)]
- S3: web in ewr 5, fra 4, iad 5, ord 4, release v8: stopped on purpose (standby) [18 machine(s)]
- S4: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 00000000000051: faulty bad_release (0.6): Release v5/v7 set CACHE_TTL_S=0 which disables cache eviction, so the request cache grows unbounded (memory pressure) and the machine is stopped/OOM-restarted, leaving it stopped at v8.
  - [00000000000051/log/47] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
  - [00000000000051/log/53] "memory pressure: request cache holds 192 MB and keeps growing"
- scout-S1-2 on 00000000000053: faulty bad_release (0.8): Release v7/v8 set CACHE_TTL_S=0 (eviction disabled), so the request cache grows unbounded past the 256 MB limit and the machine is OOM-killed/stopped right after launch.
  - [00000000000053/log/55] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
  - [00000000000053/log/60] "memory pressure: request cache holds 192 MB and keeps growing"
- scout-S1-3 on 00000000000054: faulty bad_release (0.8): Release v7/v8 set CACHE_TTL_S=0 (eviction disabled), so the request cache grows unbounded (48→192 MB and climbing) until the 256 MB machine is OOM-killed and stopped by flyd, leaving the health check warning 'the machine hasn't started'.
  - [00000000000054/log/56] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
  - [00000000000054/log/61] "memory pressure: request cache holds 192 MB and keeps growing"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: Release v7 reintroduced CACHE_TTL_S=0 (eviction disabled), so the web request cache grows unbounded past the 256 MB limit and machines are OOM-killed/stopped by flyd; v8 kept the bad setting. The last good release before the bad change is v6 (which restored CACHE_TTL_S=300), so web machines must be rolled back to v6.
- evidence [00000000000051/log/47] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
- evidence [00000000000051/log/53] "memory pressure: request cache holds 192 MB and keeps growing"
- evidence [00000000000051/env/CACHE_TTL_S] "setting CACHE_TTL_S=0"
- evidence [00000000000051/event/0] "10:39:01Z update stopped (by flyd)"
- plan: rollback_release on S1 to v6
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v6 | 00000000000051 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v6 | 00000000000053 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v6 | 00000000000054 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v6 | 00000000000055 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v6 | 00000000000057 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v6 | 00000000000058 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v6 | 00000000000059 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v6 | 0000000000005a | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v6 | 0000000000005b | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v6 | 0000000000005c | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v6 | 0000000000005d | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v6 | 0000000000005e | yes | no | 0 | verified: started; http passing (ok) |

... and 906 more (906 verified)

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 900, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 4 agents, 25 LLM calls, 91,067 tokens, 14 s
