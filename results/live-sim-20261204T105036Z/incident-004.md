# Incident 4: bad_release/leak on web

## Ground truth (hidden from the swarm)

- bad_release/leak on web: web v5 (full rollout, 918 machines): cache eviction switched off: memory grows until the OOM killer; then OTEL_SAMPLE_RATE=0.1, HTTP_KEEPALIVE_S=30 on top, which kept the fault; expected: rollback_release to one of v1, v2, v4

## Alert

Alert 10:51:01Z, app swarm-lab-REDACTED: health checks failing: web 900 of 900 machines failing (ewr 225, fra 225, iad 225, ord 225); api 0 of 80 machines failing; partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 225, fra 225, iad 225, ord 225, release v6: stopped; http warning (the machine hasn't started) [900 machine(s)]
- S2: api in ewr 20, fra 20, iad 20, ord 20, release v4: healthy [80 machine(s)]
- S3: web in ewr 5, fra 4, iad 5, ord 4, release v6: stopped on purpose (standby) [18 machine(s)]
- S4: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 00000000000051: faulty bad_release (0.8): Release v3/v5 set CACHE_TTL_S=0 (eviction disabled), so the request cache grows unbounded past the 256 MB limit and the machine is OOM-killed/stopped right after launch, leaving it never started.
  - [00000000000051/log/33] "memory pressure: request cache holds 48 MB and keeps growing"
  - [00000000000051/log/35] "memory pressure: request cache holds 144 MB and keeps growing"
- scout-S1-2 on 00000000000052: faulty bad_release (0.8): Release v3/v5 set CACHE_TTL_S=0 (eviction disabled), so the request cache grows unbounded past the 256 MB limit and the machine is OOM-killed/stopped at 10:51:01Z, never starting.
  - [release/web/v3] "CACHE_TTL_S: 300 -> 0"
  - [00000000000052/log/45] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
- scout-S1-2 on 00000000000051: faulty bad_release (0.8): Same v3/v5 CACHE_TTL_S=0 release disables cache eviction, causing unbounded memory growth and the machine being stopped.
  - [00000000000051/log/42] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
  - [00000000000051/log/47] "memory pressure: request cache holds 192 MB and keeps growing"
- scout-S1-3 on 00000000000054: faulty bad_release (0.7): Release v3/v5 set CACHE_TTL_S=0 (eviction disabled), so the request cache grows unbounded past the 256 MB limit and the machine is OOM-killed/stopped right after launch, leaving health checks warning 'the machine hasn't started'.
  - [00000000000054/log/43] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
  - [00000000000054/log/49] "memory pressure: request cache holds 192 MB and keeps growing"
- scout-S1-3 on 00000000000051: faulty bad_release (0.7): Same v5 release with CACHE_TTL_S=0 disables cache eviction, cache grows past memory limit and the machine is stopped, so health checks warn it hasn't started.
  - [00000000000051/log/42] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
  - [00000000000051/log/47] "memory pressure: request cache holds 192 MB and keeps growing"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: Release v3 (and again v5) set CACHE_TTL_S=0, disabling cache eviction so the request cache grows unbounded past the 256 MB limit and machines are OOM-killed/stopped right after launch; v6 kept the bad change (it only changed keepalive and OTEL), so all 900 web machines never start. The last good release before the failure is v2, so the web machines must be rolled back to v2.
- evidence [release/web/v3] "CACHE_TTL_S: 300 -> 0"
- evidence [release/web/v5] "CACHE_TTL_S: 300 -> 0"
- evidence [00000000000051/log/42] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
- evidence [00000000000051/log/47] "memory pressure: request cache holds 192 MB and keeps growing"
- plan: rollback_release on S1 to v2
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v2 | 00000000000051 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v2 | 00000000000052 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v2 | 00000000000054 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v2 | 00000000000055 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v2 | 00000000000057 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v2 | 00000000000058 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v2 | 00000000000059 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v2 | 0000000000005a | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v2 | 0000000000005b | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v2 | 0000000000005c | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v2 | 0000000000005d | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v2 | 0000000000005e | yes | no | 0 | verified: started; http passing (ok) |

... and 906 more (906 verified)

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 900, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 4 agents, 22 LLM calls, 83,876 tokens, 14 s
