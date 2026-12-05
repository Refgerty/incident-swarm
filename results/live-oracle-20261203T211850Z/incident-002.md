# Incident 2: partner_down on partner

## Ground truth (hidden from the swarm)

- partner_down on partner: the partner's service is down; expected: escalate

## Alert

Alert 21:23:31Z, app swarm-lab-REDACTED: health checks failing: web 1 of 1 machines failing (iad 1); api 1 of 1 machines failing (iad 1); partner 1 of 1 machines failing (iad 1). Find the cause and fix it.

## Signatures

- S1: api in iad 1, release v9: started; http critical (503 Service Unavailable | partner unavailable) [1 machine(s)]
- S2: partner in iad 1, release v1, partner-owned: stopped; http warning (the machine hasn't started); last exit requested_stop [1 machine(s)]
- S3: web in iad 1, release v3: started; http critical (503 Service Unavailable | upstream unavailable) [1 machine(s)]
- S4: web in iad 1, release v3: stopped on purpose (standby) [1 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 8d97914fe1e758: symptom dependency_down (0.9): seen in its own lines
  - [8d97914fe1e758/check/http] "health check http: critical: 503 Service"
- scout-S1-2 on 8d97914fe1e758: symptom dependency_down (0.9): seen in its own lines
  - [8d97914fe1e758/check/http] "health check http: critical: 503 Service"
- scout-S1-3 on 8d97914fe1e758: symptom dependency_down (0.9): seen in its own lines
  - [8d97914fe1e758/check/http] "health check http: critical: 503 Service"
- scout-S3-1 on 8e661ea7e939d8: symptom dependency_down (0.9): seen in its own lines
  - [8e661ea7e939d8/check/http] "health check http: critical: 503 Service"
- scout-S3-2 on 8e661ea7e939d8: symptom dependency_down (0.9): seen in its own lines
  - [8e661ea7e939d8/check/http] "health check http: critical: 503 Service"
- scout-S3-3 on 8e661ea7e939d8: symptom dependency_down (0.9): seen in its own lines
  - [8e661ea7e939d8/check/http] "health check http: critical: 503 Service"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: the oracle knows
- evidence [8d97914fe1e758/check/http] "health check http: critical: 503 Service"
- evidence [8d97914fe1e758/check/http] "health check http: critical: 503 Service"
- escalate: the partner must fix it

## Rollout

No actions ran.

## Outcome

- status: **escalated**; unhealthy machines before 3, after the soak 3
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 13 LLM calls, 4,437 tokens, 150 s
