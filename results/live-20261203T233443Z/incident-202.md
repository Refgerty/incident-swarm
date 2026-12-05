# Incident 202: wedged_process on api + hung_process on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- wedged_process on api: 1 api machine(s): worker pool wedged until a restart; expected: restart_machine
- hung_process on web: 1 web machine(s): service process frozen (SIGSTOP); expected: restart_machine
- red herring: harmless release api v16: FEATURE_NEW_CHECKOUT=off, LOG_FORMAT=logfmt

## Alert

Alert 07:09:18Z, app swarm-lab-REDACTED: health checks failing: web 1 of 1 machines failing (iad 1); api 1 of 1 machines failing (iad 1); partner 0 of 1 machines failing. Find the cause and fix it.

## Signatures

- S1: api in iad 1, release v16: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [1 machine(s)]
- S2: web in iad 1, release v14: started; http critical (context deadline exceeded (Client.Timeout exceeded while awaiting head) [1 machine(s)]
- S3: partner in iad 1, release v1, partner-owned: healthy [1 machine(s)]
- S4: web in iad 1, release v14: stopped on purpose (standby) [1 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 8d97914fe1e758: symptom dependency_down (0.5): The api's worker pool is exhausted because requests to the partner upstream hang (slow requests climbing to 3.2s), so all 8 workers stay busy and the queue backs up; the partner machine itself reports healthy, so the fault is in how this api reaches it or in the partner's latency.
  - [8d97914fe1e758/log/22] "slow request GET /v1/orders took 3203 ms"
  - [8d97914fe1e758/log/61] "request queue full: 0 of 8 workers free, 270 requests waiting"
- scout-S1-2 on 8d97914fe1e758: faulty hung_process (0.6): The api's 8-worker pool is permanently exhausted (0 of 8 workers free, hundreds of requests queued) since v16 started, so every request hangs and health checks return 500; the partner it calls is healthy, so the fault is in this machine's own worker handling.
  - [8d97914fe1e758/check/http] "worker pool exhausted: 0 of 8 workers free"
  - [8d97914fe1e758/log/61] "request queue full: 0 of 8 workers free, 270 requests waiting"
- scout-S1-3 on 8d97914fe1e758: faulty hung_process (0.6): The api's worker pool is permanently exhausted (0 of 8 workers free with hundreds of requests queued for minutes), so it returns 500s; the partner it calls is healthy, so the fault is in this machine's own worker handling.
  - [8d97914fe1e758/log/61] "request queue full: 0 of 8 workers free, 270 requests waiting"
  - [8d97914fe1e758/log/99] "request queue full: 0 of 8 workers free, 128 requests waiting"
- scout-S2-1 on 8e661ea7e939d8: symptom dependency_down (0.8): Web's health check times out because its upstream api is saturated (worker pool exhausted), so requests never complete.
  - [8e661ea7e939d8/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [8e661ea7e939d8/log/95] "upstream http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S2-1 on 8d97914fe1e758: faulty hung_process (0.8): Api's worker pool is permanently exhausted (0 of 8 workers free, hundreds of requests queued) so it returns 500s and stalls web's requests.
  - [8d97914fe1e758/check/http] "worker pool exhausted: 0 of 8 workers free"
  - [8d97914fe1e758/log/61] "request queue full: 0 of 8 workers free, 270 requests waiting"
- scout-S2-2 on 8e661ea7e939d8: symptom dependency_down (0.7): Web's health check times out because its upstream api machine is saturated (worker pool exhausted) and returns 500s, not because of anything wrong on web itself.
  - [8e661ea7e939d8/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [8e661ea7e939d8/log/95] "upstream http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S2-2 on 8d97914fe1e758: faulty hung_process (0.6): The api machine's worker pool is permanently exhausted (0 of 8 workers free with hundreds of requests queued), so it returns 500s and stalls web's upstream calls.
  - [8d97914fe1e758/check/http] "worker pool exhausted: 0 of 8 workers free"
  - [8d97914fe1e758/log/61] "request queue full: 0 of 8 workers free, 270 requests waiting"
- scout-S2-3 on 8e661ea7e939d8: symptom dependency_down (0.8): Web's health check times out because its upstream api (8d97914fe1e758) is exhausted and returning 500s, so web cannot complete requests.
  - [8e661ea7e939d8/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [8e661ea7e939d8/env/UPSTREAM] "UPSTREAM=http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S2-3 on 8d97914fe1e758: faulty hung_process (0.7): Api's worker pool is permanently exhausted (0 of 8 workers free, hundreds queued) so it returns 500s and never drains, blocking web's requests.
  - [8d97914fe1e758/check/http] "500 Internal Server Error | worker pool exhausted: 0 of 8 workers free"
  - [8d97914fe1e758/log/61] "request queue full: 0 of 8 workers free, 270 requests waiting"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: The api machine on release v16 has its 8-worker pool permanently exhausted (0 of 8 workers free, hundreds of requests queued for minutes), so it returns 500s and web's upstream calls time out; the partner it calls is healthy. The failure began with the v16 deploy, so rolling the api back to the last release before the bad change (v15) is the fix, and web will recover on its own.
- evidence [8d97914fe1e758/check/http] "worker pool exhausted: 0 of 8 workers free"
- evidence [8d97914fe1e758/log/61] "request queue full: 0 of 8 workers free, 270 requests waiting"
- evidence [8d97914fe1e758/log/99] "request queue full: 0 of 8 workers free, 128 requests waiting"
- evidence [8e661ea7e939d8/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
- plan: rollback_release on S1 to v15
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v15 | 8d97914fe1e758 | yes | no | 25 | verified: started; http passing (ok) |

## Outcome

- status: **partially_resolved**; unhealthy machines before 2, after the soak 1
- grade: outcome WRONG, diagnosis WRONG, harmful 0, wasted 0, false resolved no
- grading note: missed wedged_process on api: expected restart_machine
- grading note: missed hung_process on web: expected restart_machine
- cost: 7 agents, 55 LLM calls, 234,676 tokens, 211 s
