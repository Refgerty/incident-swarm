# Incident 203: bad_release/bad_upstream on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/bad_upstream on api: api v18 (full rollout, 1 machines): upstream changed to http://partner-v2.process.swarm-lab-REDACTED.internal:8080, where nothing answers; then FEATURE_NEW_CHECKOUT=on on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v4, v5, v6, v9, v10, v12, v15, v16, v17
- red herring: harmless release web v16: FEATURE_NEW_CHECKOUT=off

## Alert

Alert 10:25:28Z, app swarm-lab-REDACTED: health checks failing: web 1 of 1 machines failing (iad 1); api 1 of 1 machines failing (iad 1); partner 0 of 1 machines failing. Find the cause and fix it.

## Signatures

- S1: api in iad 1, release v19: started; http critical (connect: connection refused) [1 machine(s)]
- S2: web in iad 1, release v16: started; http critical (503 Service Unavailable | upstream unavailable) [1 machine(s)]
- S3: partner in iad 1, release v1, partner-owned: healthy [1 machine(s)]
- S4: web in iad 1, release v16: stopped on purpose (standby) [1 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 8d97914fe1e758: faulty bad_release (0.8): Release v18 changed UPSTREAM to the nonexistent host partner-v2.process.swarm-lab-REDACTED.internal, so the api cannot resolve the partner and fails its health check.
  - [8d97914fe1e758/log/60] "partner API unreachable at http://partner-v2.process.swarm-lab-REDACTED.internal:8080: [Errno -5] Name has no usable addre"
  - [8d97914fe1e758/env/UPSTREAM] "UPSTREAM=http://partner-v2.process.swarm-lab-REDACTED.internal:8080"
- scout-S1-2 on 8d97914fe1e758: faulty bad_release (0.9): Release v18 changed UPSTREAM to the nonexistent host partner-v2.process.swarm-lab-REDACTED.internal, so the api cannot resolve the partner and refuses connections.
  - [release/api/v18] "UPSTREAM: http://partner.process.swarm-lab-REDACTED.internal:8080 -> http://partner-v2.process.swarm-lab-REDACTED.internal:8"
  - [8d97914fe1e758/log/60] "partner API unreachable at http://partner-v2.process.swarm-lab-REDACTED.internal:8080: [Errno -5] Name has no usable addre"
- scout-S1-3 on 8d97914fe1e758: faulty bad_release (0.8): Release v18 changed UPSTREAM to partner-v2.process.swarm-lab-REDACTED.internal, a hostname that does not resolve (Name has no usable address), so the api cannot reach the partner and its http health check is refused.
  - [8d97914fe1e758/log/60] "partner API unreachable at http://partner-v2.process.swarm-lab-REDACTED.internal:8080: [Errno -5] Name has no usable addre"
  - [8d97914fe1e758/env/UPSTREAM] "UPSTREAM=http://partner-v2.process.swarm-lab-REDACTED.internal:8080"
- scout-S1-3 on 8656502fe93648: healthy unknown (0.8): The partner machine is started and its health check passes; the failure is in the api's upstream address, not the partner.
  - [8656502fe93648/check/http] "health check http: passing: ok"
- scout-S2-1 on 8e661ea7e939d8: symptom dependency_down (0.8): Web's upstream api returns 503 / no usable address because the api machine is down, so web's health check fails.
  - [8e661ea7e939d8/log/96] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
  - [8e661ea7e939d8/log/94] "Name has no usable address"
- scout-S2-1 on 8d97914fe1e758: faulty bad_release (0.8): Release v18 changed UPSTREAM to partner-v2.process... which has no usable address, so api cannot reach its partner and never serves, refusing connections.
  - [8d97914fe1e758/log/60] "partner API unreachable at http://partner-v2.process.swarm-lab-REDACTED.internal:8080: [Errno -5] Name has no usable addre"
  - [8d97914fe1e758/check/http] "connect: connection refused"
- scout-S2-2 on 8e661ea7e939d8: symptom dependency_down (0.9): Web's upstream api returns 503 because api cannot resolve its partner-v2 hostname, so web's health check fails.
  - [8e661ea7e939d8/log/96] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
  - [8e661ea7e939d8/log/92] "listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S2-2 on 8d97914fe1e758: faulty bad_release (0.8): Release v18 changed UPSTREAM to partner-v2.process.swarm-lab-REDACTED.internal, a hostname that does not resolve, so api fails to reach the partner and returns 503.
  - [8d97914fe1e758/log/60] "partner API unreachable at http://partner-v2.process.swarm-lab-REDACTED.internal:8080: [Errno -5] Name has no usable addre"
  - [8d97914fe1e758/env/UPSTREAM] "UPSTREAM=http://partner-v2.process.swarm-lab-REDACTED.internal:8080"
- scout-S2-3 on 8e661ea7e939d8: symptom dependency_down (0.8): Web's upstream api returns 503 because api cannot resolve its partner hostname partner-v2, which does not exist (partner is at partner.process...).
  - [8e661ea7e939d8/log/96] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
  - [8e661ea7e939d8/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S2-3 on 8d97914fe1e758: faulty bad_release (0.9): Release v18 changed UPSTREAM to partner-v2.process.swarm-lab-REDACTED.internal:8080, a hostname that does not resolve; the partner machine is at partner.process...
  - [8d97914fe1e758/log/60] "partner API unreachable at http://partner-v2.process.swarm-lab-REDACTED.internal:8080: [Errno -5] Name has no usable addre"
  - [8d97914fe1e758/env/UPSTREAM] "UPSTREAM=http://partner-v2.process.swarm-lab-REDACTED.internal:8080"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: Release v18 of the api group changed UPSTREAM to the nonexistent host partner-v2.process.swarm-lab-REDACTED.internal, so the api cannot resolve the partner and refuses connections; web's 503s are only a downstream symptom of the api being down. The partner machine itself is healthy, so the fix is to roll the api back to the last release before v18.
- evidence [release/api/v18] "UPSTREAM: http://partner.process.swarm-lab-REDACTED.internal:8080 -> http://partner-v2.process.swarm-l"
- evidence [8d97914fe1e758/log/60] "partner API unreachable at http://partner-v2.process.swarm-lab-REDACTED.internal:8080: [Errno -5] Name"
- evidence [8d97914fe1e758/env/UPSTREAM] "UPSTREAM=http://partner-v2.process.swarm-lab-REDACTED.internal:8080"
- evidence [8d97914fe1e758/check/http] "critical: connect: connection refused"
- plan: rollback_release on S1 to v17
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v17 | 8d97914fe1e758 | no | no | 2 | failed to run: POST /apps/swarm-lab-REDACTED/machines/8d97914fe1e758/start: HTTP 412 failed_ |

## Outcome

- status: **no_action_needed**; unhealthy machines before 2, after the soak 0
- grade: outcome WRONG, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 45 LLM calls, 208,263 tokens, 86 s
- note: rollout stopped at the api canary: rollback_release to v17 on 8d97914fe1e758: failed to run: POST /apps/swarm-lab-REDACTED/machines/8d97914fe1e758/start: HTTP 412 failed_precondition: unable to start machine from current state: 'created'
