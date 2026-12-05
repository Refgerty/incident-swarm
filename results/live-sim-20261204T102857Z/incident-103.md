# Incident 103: stopped_by_mistake on api + bad_release/missing_setting on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- stopped_by_mistake on api: 8 api machine(s) stopped by hand; expected: start_machine
- bad_release/missing_setting on web: web v5 (rollout to ord only, 225 machines): renamed SESSION_KEY_REF to SESSION_KEY_URI; the code still reads SESSION_KEY_REF; then FEATURE_SEARCH_V2=on, OTEL_SAMPLE_RATE=0.1 on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v4
- red herring: harmless release web v4: RATE_LIMIT_RPS=200

## Alert

Alert 10:29:37Z, app swarm-lab-REDACTED: health checks failing: web 225 of 900 machines failing (ord 225); api 8 of 80 machines failing (fra 3, iad 3, ord 2); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ord 225, release v6: stopped; http warning (the machine hasn't started) [225 machine(s)]
- S2: api in fra 3, iad 3, ord 2, release v3: stopped; http warning (the machine hasn't started); last exit requested_stop [8 machine(s)]
- S3: web in ewr 225, fra 225, iad 225, release v4: healthy [675 machine(s)]
- S4: api in ewr 20, fra 17, iad 17, ord 18, release v3: healthy [72 machine(s)]
- S5: web in ewr 5, fra 4, iad 5, ord 4, release v4: stopped on purpose (standby) [18 machine(s)]
- S6: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 00000000000056: faulty bad_release (0.9): Release v5 renamed SESSION_KEY_REF to SESSION_KEY_URI, but the app still requires SESSION_KEY_REF (REQUIRED_SETTINGS), so it refuses to start and the machine stays stopped.
  - [00000000000056/log/18] "FATAL: required setting SESSION_KEY_REF is not set; refusing to start"
  - [00000000000056/env/REQUIRED_SETTINGS] "REQUIRED_SETTINGS=SESSION_KEY_REF,UPSTREAM"
- scout-S1-2 on 00000000000058: faulty bad_release (0.9): Release v5 unset the required setting SESSION_KEY_REF (renamed to SESSION_KEY_URI), so the web process refuses to start and the machine stays stopped.
  - [release/web/v5] "SESSION_KEY_REF: vault://web/session-key -> (unset)"
  - [00000000000058/log/18] "FATAL: required setting SESSION_KEY_REF is not set; refusing to start"
- scout-S1-3 on 0000000000005c: faulty bad_release (0.9): Release v5 unset SESSION_KEY_REF (renamed to SESSION_KEY_URI) while REQUIRED_SETTINGS still requires SESSION_KEY_REF, so the app refuses to start and the machine stays stopped.
  - [release/web/v5] "SESSION_KEY_REF: vault://web/session-key -> (unset); SESSION_KEY_URI: (unset) -> vault://web/session-key"
  - [0000000000005c/log/14] "FATAL: required setting SESSION_KEY_REF is not set; refusing to start"
- scout-S2-1 on 0000000000000c: intentional stopped_by_mistake (0.6): The machine was stopped by a user-issued stop at 10:29:36Z (exit_code=130, requested_stop=true), not a crash or OOM; it is one of 8 api machines stopped in the same wave.
  - [0000000000000c/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [0000000000000c/event/1] "stop stopping (by user)"
- scout-S2-1 on 0000000000000e: intentional stopped_by_mistake (0.6): Same user-requested stop at 10:29:36Z (exit_code=130, requested_stop=true), not a crash or OOM.
  - [0000000000000e/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [0000000000000e/event/1] "stop stopping (by user)"
- scout-S2-2 on 0000000000000e: intentional stopped_by_mistake (0.5): The machine was stopped by a user-requested stop (exit_code=130, requested_stop=true) at 10:29:36Z, right after release v3 was redeployed; it is a victim of the bad v4 release that pointed UPSTREAM at the unresolvable 'partners' host, causing the rollout churn that stopped it.
  - [0000000000000e/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [0000000000000e/event/1] "stop stopping (by user)"
- scout-S2-2 on 0000000000000c: faulty bad_release (0.8): Release v4 changed UPSTREAM to http://partners.process.swarm-lab-REDACTED.internal:8080 which does not resolve, making the partner API unreachable and triggering the failed rollout/stop churn.
  - [0000000000000c/log/12] "listening on [::]:8080, upstream http://partners.process.swarm-lab-REDACTED.internal:8080"
  - [0000000000000c/log/13] "partner API unreachable at http://partners.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
- scout-S2-3 on 00000000000010: intentional stopped_by_mistake (0.6): The machine was stopped by a user request at 10:29:36Z (exit_code=130, requested_stop=true) right after a restart, so it never came up to serve health checks.
  - [00000000000010/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000010/event/1] "stop stopping (by user)"
- scout-S2-3 on 0000000000000c: intentional stopped_by_mistake (0.6): Same signature: stopped by user request at 10:29:36Z with exit_code=130, never started to serve health checks.
  - [0000000000000c/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [0000000000000c/event/1] "stop stopping (by user)"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: Release web v5 renamed the required setting SESSION_KEY_REF to SESSION_KEY_URI while REQUIRED_SETTINGS still demands SESSION_KEY_REF, so the 225 ord web machines on v5/v6 refuse to start and stay stopped. The 8 stopped api machines were stopped by a user-requested stop (exit_code=130, requested_stop=true) at 10:29:36Z, not a crash; the api v4 bad UPSTREAM host was already reverted in v6 and the healthy api machines run v3 fine.
- evidence [00000000000056/log/18] "FATAL: required setting SESSION_KEY_REF is not set; refusing to start"
- evidence [00000000000056/env/REQUIRED_SETTINGS] "REQUIRED_SETTINGS=SESSION_KEY_REF,UPSTREAM"
- evidence [release/web/v5] "SESSION_KEY_REF: vault://web/session-key -> (unset); SESSION_KEY_URI: (unset) -> vault://web/session"
- evidence [0000000000000c/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
- plan: rollback_release on S1 to v4
- plan: start_machine on S2
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| start_machine | 0000000000000c | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 0000000000000e | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000010 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 0000000000001d | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000031 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000032 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 0000000000003d | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000043 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v4 | 00000000000056 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v4 | 00000000000058 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v4 | 0000000000005c | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v4 | 00000000000064 | yes | no | 0 | verified: started; http passing (ok) |

... and 221 more (221 verified)

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 233, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 42 LLM calls, 142,515 tokens, 21 s
