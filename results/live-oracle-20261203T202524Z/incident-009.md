# Incident 9: hung_process on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- hung_process on api: 1 api machine(s): service process frozen (SIGSTOP); expected: restart_machine
- red herring: harmless release api v4: HTTP_KEEPALIVE_S=75

## Alert

Alert 21:07:16Z, app swarm-lab-REDACTED: health checks failing: web 1 of 1 machines failing (iad 1); api 1 of 1 machines failing (iad 1); partner 0 of 1 machines failing. Find the cause and fix it.

## Signatures

- S1: api in iad, release v4: started; http critical (context deadline exceeded (Client.Timeout exceeded while awaiting head) [1 machine(s)]
- S2: web in iad, release v1: started; http critical (503 Service Unavailable | upstream unavailable) [1 machine(s)]
- S3: partner in iad, release v1, partner-owned: healthy [1 machine(s)]
- S4: web in iad, release v1: stopped on purpose (standby) [1 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 8d97914fe1e758: faulty bad_release (0.9): seen in its own lines
  - [8d97914fe1e758/check/http] "health check http: critical: context dea"
- scout-S1-2 on 8d97914fe1e758: faulty bad_release (0.9): seen in its own lines
  - [8d97914fe1e758/check/http] "health check http: critical: context dea"
- scout-S1-3 on 8d97914fe1e758: faulty bad_release (0.9): seen in its own lines
  - [8d97914fe1e758/check/http] "health check http: critical: context dea"
- scout-S2-1 on 8e661ea7e939d8: symptom dependency_down (0.9): seen in its own lines
  - [8e661ea7e939d8/check/http] "health check http: critical: 503 Service"
- scout-S2-2 on 8e661ea7e939d8: symptom dependency_down (0.9): seen in its own lines
  - [8e661ea7e939d8/check/http] "health check http: critical: 503 Service"
- scout-S2-3 on 8e661ea7e939d8: symptom dependency_down (0.9): seen in its own lines
  - [8e661ea7e939d8/check/http] "health check http: critical: 503 Service"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: the oracle knows
- evidence [8d97914fe1e758/check/http] "health check http: critical: context dea"
- evidence [8d97914fe1e758/check/http] "health check http: critical: context dea"
- plan: restart_machine on S1
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| restart_machine | 8d97914fe1e758 | yes | no | 34 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto**; unhealthy machines before 2, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 13 LLM calls, 4,540 tokens, 99 s
