# Incident 7: bad_release/port on web + bad_release/leak on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/port on web: web v4 (full rollout, 2 machines): listens on 8099, the health check probes 8080; expected: rollback_release to one of v1, v3
- bad_release/leak on api: api v7 (full rollout, 1 machines): cache eviction switched off: memory grows until the OOM killer; then FEATURE_NEW_CHECKOUT=on, OTEL_SAMPLE_RATE=0.1 on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v4, v5, v6
- red herring: harmless release api v6: FEATURE_NEW_CHECKOUT=on

## Alert

Alert 21:20:26Z, app swarm-lab-REDACTED: health checks failing: web 1 of 1 machines failing (iad 1); api 1 of 1 machines failing (iad 1); partner 0 of 1 machines failing. Find the cause and fix it.

## Signatures

- S1: api in iad 1, release v8: stopped; http warning (the machine hasn't started); last exit oom_killed [1 machine(s)]
- S2: web in iad 1, release v4: started; http critical (connect: connection refused) [1 machine(s)]
- S3: partner in iad 1, release v1, partner-owned: healthy [1 machine(s)]
- S4: web in iad 1, release v4: stopped on purpose (standby) [1 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 8d97914fe1e758: faulty bad_release (0.9): seen in its own lines
  - [8d97914fe1e758/event/0] "21:19:51Z exit stopped (by flyd): exit_c"
- scout-S1-2 on 8d97914fe1e758: faulty bad_release (0.9): seen in its own lines
  - [8d97914fe1e758/event/0] "21:19:51Z exit stopped (by flyd): exit_c"
- scout-S1-3 on 8d97914fe1e758: faulty bad_release (0.9): seen in its own lines
  - [8d97914fe1e758/event/0] "21:19:51Z exit stopped (by flyd): exit_c"
- scout-S2-1 on 8e661ea7e939d8: faulty bad_release (0.9): seen in its own lines
  - [8e661ea7e939d8/check/http] "health check http: critical: connect: co"
- scout-S2-2 on 8e661ea7e939d8: faulty bad_release (0.9): seen in its own lines
  - [8e661ea7e939d8/check/http] "health check http: critical: connect: co"
- scout-S2-3 on 8e661ea7e939d8: faulty bad_release (0.9): seen in its own lines
  - [8e661ea7e939d8/check/http] "health check http: critical: connect: co"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: the oracle knows
- evidence [8d97914fe1e758/event/0] "21:19:51Z exit stopped (by flyd): exit_c"
- evidence [8d97914fe1e758/event/0] "21:19:51Z exit stopped (by flyd): exit_c"
- plan: rollback_release on S2 to v3
- plan: rollback_release on S1 to v6
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v6 | 8d97914fe1e758 | yes | no | 26 | verified: started; http passing (ok) |
| rollback_release to v3 | 8e661ea7e939d8 | yes | no | 25 | verified: started; http passing (ok) |
| rollback_release to v3 | 83d3d67a747498 | yes | no | 26 | verified: stopped on release v3 (standby) |

## Outcome

- status: **resolved_auto**; unhealthy machines before 2, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 13 LLM calls, 4,546 tokens, 142 s
