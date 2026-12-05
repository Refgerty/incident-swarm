# Incident 3: bad_release/leak on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/leak on web: web v3 (full rollout, 918 machines): cache eviction switched off: memory grows until the OOM killer; expected: rollback_release to one of v1, v2
- red herring: harmless release api v3: RATE_LIMIT_RPS=200, OTEL_SAMPLE_RATE=0.1

## Alert

Alert 10:50:52Z, app swarm-lab-REDACTED: health checks failing: web 900 of 900 machines failing (ewr 225, fra 225, iad 225, ord 225); api 0 of 80 machines failing; partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 225, fra 225, iad 225, ord 225, release v3: stopped; http warning (the machine hasn't started); last exit oom_killed [900 machine(s)]
- S2: api in ewr 20, fra 20, iad 20, ord 20, release v3: healthy [80 machine(s)]
- S3: web in ewr 5, fra 4, iad 5, ord 4, release v3: stopped on purpose (standby) [18 machine(s)]
- S4: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 00000000000051: faulty bad_release (0.9): Release v3 set CACHE_TTL_S from 300 to 0, disabling cache eviction so the request cache grows unbounded until the 256 MB machine is OOM-killed (exit 137) in a restart loop.
  - [release/web/v3] "CACHE_TTL_S: 300 -> 0"
  - [00000000000051/log/10] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
- scout-S1-2 on 00000000000052: faulty bad_release (0.9): Release v3 set CACHE_TTL_S to 0, disabling cache eviction so the request cache grows unbounded until the 256 MB machine is OOM-killed (exit 137) on every restart.
  - [release/web/v3] "CACHE_TTL_S: 300 -> 0"
  - [00000000000052/log/10] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
- scout-S1-3 on 00000000000054: faulty bad_release (0.9): Release v3 set CACHE_TTL_S to 0, disabling cache eviction so the request cache grows unbounded until the 256 MB machine is OOM-killed (exit 137) in a restart loop.
  - [release/web/v3] "CACHE_TTL_S: 300 -> 0"
  - [00000000000054/log/10] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: Release v3 of the web group set CACHE_TTL_S from 300 to 0, disabling cache eviction so the request cache grows unbounded until each 256 MB web machine is OOM-killed (exit 137) in a restart loop. The api and partner machines are healthy, so the fix is to roll the web machines back to the last release before v3.
- evidence [release/web/v3] "CACHE_TTL_S: 300 -> 0"
- evidence [00000000000051/log/10] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
- evidence [00000000000051/log/15] "memory pressure: request cache holds 192 MB and keeps growing"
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
- cost: 4 agents, 9 LLM calls, 28,917 tokens, 8 s
