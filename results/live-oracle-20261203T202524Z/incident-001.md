# Incident 1: bad_release/missing_setting on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/missing_setting on web: web v2 (full rollout, 2 machines): renamed SESSION_KEY_REF to SESSION_KEY_URI; the code still reads SESSION_KEY_REF; expected: rollback_release to one of v1
- red herring: harmless release api v2: LOG_FORMAT=logfmt, RATE_LIMIT_RPS=200

## Alert

Alert 20:26:32Z, app swarm-lab-REDACTED: health checks failing: web 1 of 1 machines failing (iad 1); api 0 of 1 machines failing; partner 0 of 1 machines failing. Find the cause and fix it.

## Signatures

- S1: web in iad, release v2: stopped; http warning (the machine hasn't started); last exit exit_code=78 [1 machine(s)]
- S2: api in iad, release v2: healthy [1 machine(s)]
- S3: partner in iad, release v1, partner-owned: healthy [1 machine(s)]
- S4: web in iad, release v2: stopped on purpose (standby) [1 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 8e661ea7e939d8: faulty bad_release (0.9): seen in its own lines
  - [8e661ea7e939d8/event/0] "20:26:00Z exit stopped (by flyd): exit_c"
- scout-S1-2 on 8e661ea7e939d8: faulty bad_release (0.9): seen in its own lines
  - [8e661ea7e939d8/event/0] "20:26:00Z exit stopped (by flyd): exit_c"
- scout-S1-3 on 8e661ea7e939d8: faulty bad_release (0.9): seen in its own lines
  - [8e661ea7e939d8/event/0] "20:26:00Z exit stopped (by flyd): exit_c"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: the oracle knows
- evidence [8e661ea7e939d8/event/0] "20:26:00Z exit stopped (by flyd): exit_c"
- evidence [8e661ea7e939d8/event/0] "20:26:00Z exit stopped (by flyd): exit_c"
- plan: rollback_release on S1 to v1
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v1 | 8e661ea7e939d8 | yes | no | 29 | verified: started; http passing (ok) |
| rollback_release to v1 | 83d3d67a747498 | yes | no | 24 | verified: stopped on release v1 (standby) |

## Outcome

- status: **resolved_auto**; unhealthy machines before 1, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 4 agents, 7 LLM calls, 2,395 tokens, 118 s
