# Incident 6: stopped_by_mistake on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- stopped_by_mistake on web: 1 web machine(s) stopped by hand; expected: start_machine
- red herring: harmless release web v7: FEATURE_SEARCH_V2=on

## Alert

Alert 21:29:15Z, app swarm-lab-REDACTED: health checks failing: web 1 of 1 machines failing (iad 1); api 0 of 1 machines failing; partner 0 of 1 machines failing. Find the cause and fix it.

## Signatures

- S1: web in iad 1, release v7: stopped; http warning (the machine hasn't started); last exit requested_stop [1 machine(s)]
- S2: api in iad 1, release v10: healthy [1 machine(s)]
- S3: partner in iad 1, release v1, partner-owned: healthy [1 machine(s)]
- S4: web in iad 1, release v7: stopped on purpose (standby) [1 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 8e661ea7e939d8: faulty bad_release (0.9): seen in its own lines
  - [8e661ea7e939d8/event/0] "21:28:39Z exit stopped (by flyd): exit_c"
- scout-S1-2 on 8e661ea7e939d8: faulty bad_release (0.9): seen in its own lines
  - [8e661ea7e939d8/event/0] "21:28:39Z exit stopped (by flyd): exit_c"
- scout-S1-3 on 8e661ea7e939d8: faulty bad_release (0.9): seen in its own lines
  - [8e661ea7e939d8/event/0] "21:28:39Z exit stopped (by flyd): exit_c"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: the oracle knows
- evidence [8e661ea7e939d8/event/0] "21:28:39Z exit stopped (by flyd): exit_c"
- evidence [8e661ea7e939d8/event/0] "21:28:39Z exit stopped (by flyd): exit_c"
- plan: start_machine on S1
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| start_machine | 8e661ea7e939d8 | yes | no | 22 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto**; unhealthy machines before 1, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 4 agents, 7 LLM calls, 2,374 tokens, 88 s
