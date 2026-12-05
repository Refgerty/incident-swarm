# Incident 8: bad_release/oom on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/oom on api: api v11 (rollout to ewr only, 20 machines): cache of 900 MB on a 256 MB machine; expected: rollback_release to one of v1, v2, v4, v5, v6, v7, v8, v9, v10
- red herring: harmless release web v16: FEATURE_NEW_CHECKOUT=on

## Alert

Alert 10:40:13Z, app swarm-lab-REDACTED: health checks failing: web 0 of 900 machines failing; api 20 of 80 machines failing (ewr 20); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: api in ewr 20, release v11: stopped; http warning (the machine hasn't started); last exit oom_killed [20 machine(s)]
- S2: web in ewr 225, fra 225, iad 225, ord 225, release v16: healthy [900 machine(s)]
- S3: api in fra 20, iad 20, ord 20, release v10: healthy [60 machine(s)]
- S4: web in ewr 5, fra 4, iad 5, ord 4, release v16: stopped on purpose (standby) [18 machine(s)]
- S5: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 00000000000002: faulty oom (0.9): Release v11 raised CACHE_MB from 24 to 900 on a 256 MB machine, so the cache warm-up exceeds memory and the process is OOM-killed (exit 137) on every start.
  - [00000000000002/log/39] "api v11: warming cache: 900 MB, entries expire after 300 s"
  - [00000000000002/event/0] "exit_code=137 oom_killed=true requested_stop=false"
- scout-S1-2 on 00000000000007: faulty oom (0.9): Release v11 raised CACHE_MB from 24 to 900 on a 256 MB machine, so warming the cache exhausts memory and the machine is OOM-killed (exit 137) in a restart loop.
  - [release/api/v11] "CACHE_MB: 24 -> 900"
  - [00000000000007/log/37] "api v11: warming cache: 900 MB"
- scout-S1-2 on 00000000000002: faulty oom (0.9): Same v11 release set CACHE_MB=900 on a 256 MB machine, causing OOM kills and restart loop.
  - [00000000000002/env/CACHE_MB] "setting CACHE_MB=900"
  - [00000000000002/state] "memory 256 MB"
- scout-S1-3 on 0000000000000f: faulty bad_release (0.9): Release v11 raised CACHE_MB from 24 to 900 on a 256 MB machine, so the cache warm-up exceeds memory and the process is OOM-killed (exit 137) in a restart loop.
  - [release/api/v11] "CACHE_MB: 24 -> 900"
  - [0000000000000f/log/30] "api v11: warming cache: 900 MB"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: Release v11 of the api group raised CACHE_MB from 24 to 900 on 256 MB machines, so cache warm-up exhausts memory and the process is OOM-killed (exit 137) in a restart loop, failing 20 api machines in ewr. The fix is to roll the api machines back to the last release before v11.
- evidence [release/api/v11] "CACHE_MB: 24 -> 900"
- evidence [00000000000002/event/0] "exit_code=137 oom_killed=true requested_stop=false"
- evidence [00000000000002/state] "memory 256 MB"
- evidence [00000000000002/log/39] "api v11: warming cache: 900 MB, entries expire after 300 s"
- plan: rollback_release on S1 to v10
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v10 | 00000000000002 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v10 | 00000000000007 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v10 | 0000000000000f | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v10 | 00000000000010 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v10 | 00000000000012 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v10 | 00000000000019 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v10 | 00000000000020 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v10 | 00000000000023 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v10 | 00000000000024 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v10 | 00000000000028 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v10 | 0000000000002b | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v10 | 00000000000030 | yes | no | 0 | verified: started; http passing (ok) |

... and 8 more (8 verified)

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 20, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 4 agents, 12 LLM calls, 41,797 tokens, 9 s
