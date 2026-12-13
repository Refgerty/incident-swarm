# Incident 613: bad_release/leak on web

## Ground truth (hidden from the swarm)

- bad_release/leak on web: web v20 (full rollout, 7 machines): cache eviction switched off: memory grows until the OOM killer; expected: rollback_release to one of v1, v3, v4, v5, v7, v8, v9, v10, v11, v13, v14, v15, v16, v17, v18, v19

## Alert

Alert 11:14:02Z, app swarm-lab-REDACTED: health checks failing: web 6 of 6 machines failing (ewr 3, iad 3); api 0 of 3 machines failing; partner 0 of 1 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 3, iad 3, release v20: stopped; http warning (the machine hasn't started); last exit oom_killed [6 machine(s)]
- S2: api in ewr 1, iad 2, release v15: healthy [3 machine(s)]
- S3: partner in iad 1, release v1, partner-owned: healthy [1 machine(s)]
- S4: web in iad 1, release v20: stopped on purpose (standby) [1 machine(s)]

## Verified findings of the scouts


Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: Web release v20 set CACHE_TTL_S=0, disabling cache eviction, so the request cache grows unbounded until each web machine exceeds its 256 MB limit and is OOM-killed (exit 137), leaving all 6 web machines stopped and failing health checks. The api and partner are healthy; the earlier 503 from api was 
- plan: rollback_release on S1 to v19
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v19 | 00000000000004 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v19 | 00000000000005 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v19 | 00000000000007 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v19 | 00000000000008 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v19 | 00000000000009 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v19 | 0000000000000b | yes | no | 0 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 6, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 1 agents, 10 LLM calls, 35,297 tokens, 9 s
