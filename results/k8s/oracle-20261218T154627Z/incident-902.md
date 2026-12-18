# Incident 902: stopped_by_mistake on api + wedged_process on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- stopped_by_mistake on api: 1 api machine(s) stopped by hand; expected: start_machine
- wedged_process on api: 1 api machine(s): worker pool wedged until a restart; expected: restart_machine
- red herring: harmless release web v34: RATE_LIMIT_RPS=200

## Alert

Alert 15:50:43Z, app swarm-lab: health checks failing: web 2 of 2 machines failing (k3s 2); api 2 of 2 machines failing (k3s 2); partner 0 of 1 machines failing. Find the cause and fix it.

## Signatures

- S1: web in k3s 2, release v34: started; http critical (Readiness probe failed: HTTP probe failed with statuscode: 503) [2 machine(s)]
- S2: api in k3s 1, release v23: stopped; http warning (the machine hasn't started); last exit requested_stop [1 machine(s)]
- S3: api in k3s 1, release v23: started; http critical (Readiness probe failed: HTTP probe failed with statuscode: 500) [1 machine(s)]
- S4: partner in k3s 1, release v1, partner-owned: healthy [1 machine(s)]
- S5: web in k3s 1, release v34: stopped on purpose (standby) [1 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 145279aae45311: symptom dependency_down (0.9): seen in its own lines
  - [145279aae45311/state] "web-k3s-01 (web, k3s): started, release "
- scout-S1-2 on ed0b6b7332d3fa: symptom dependency_down (0.9): seen in its own lines
  - [ed0b6b7332d3fa/state] "web-k3s-02 (web, k3s): started, release "
- scout-S2-1 on 152ad45aa5d86d: faulty bad_release (0.9): seen in its own lines
  - [152ad45aa5d86d/event/0] "15:50:02Z exit stopped (by user): exit_c"
- scout-S2-2 on 152ad45aa5d86d: faulty bad_release (0.9): seen in its own lines
  - [152ad45aa5d86d/event/0] "15:50:02Z exit stopped (by user): exit_c"
- scout-S3-1 on b4720c19c953cc: faulty bad_release (0.9): seen in its own lines
  - [b4720c19c953cc/state] "api-k3s-01 (api, k3s): started, release "
- scout-S3-2 on b4720c19c953cc: faulty bad_release (0.9): seen in its own lines
  - [b4720c19c953cc/state] "api-k3s-01 (api, k3s): started, release "

Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: the oracle knows
- evidence [145279aae45311/state] "web-k3s-01 (web, k3s): started, release v34, memory 256 MB, health checks failing since 15:50:01Z"
- evidence [ed0b6b7332d3fa/state] "web-k3s-02 (web, k3s): started, release v34, memory 256 MB, health checks failing since 15:50:01Z"
- plan: start_machine on S2
- plan: restart_machine on S3
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| start_machine | 152ad45aa5d86d | yes | no | 31 | verified: started; http passing (ok) |
| restart_machine | b4720c19c953cc | yes | no | 31 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 4, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 13 LLM calls, 12,664 tokens, 123 s
