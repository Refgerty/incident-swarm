# Incident 101: hung_process on web + wedged_process on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- hung_process on web: 2 web machine(s): service process frozen (SIGSTOP); expected: restart_machine
- wedged_process on api: 1 api machine(s): worker pool wedged until a restart; expected: restart_machine
- red herring: harmless release api v2: LOG_FORMAT=json, FEATURE_NEW_CHECKOUT=on

## Alert

Alert 10:28:58Z, app swarm-lab-REDACTED: health checks failing: web 13 of 900 machines failing (ewr 4, fra 2, ord 7); api 1 of 80 machines failing (iad 1); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 2, fra 2, ord 7, release v1: started; http critical (503 Service Unavailable | upstream unavailable) [11 machine(s)]
- S2: web in ewr 2, release v1: started; http critical (Get "http://[fdaa:0:1::244]:8080/health": context deadline exceeded (C) [2 machine(s)]
- S3: api in iad 1, release v2: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [1 machine(s)]
- S4: web in ewr 221, fra 223, iad 225, ord 218, release v1: healthy [887 machine(s)]
- S5: api in ewr 20, fra 20, iad 19, ord 20, release v2: healthy [79 machine(s)]
- S6: web in ewr 5, fra 4, iad 5, ord 4, release v1: stopped on purpose (standby) [18 machine(s)]
- S7: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 00000000000076: symptom dependency_down (0.6): The web machine's upstream api returned HTTP 500, so its own health check reports 503 upstream unavailable; the fault lies in the api tier (S3: worker pool exhausted on api iad release v2), not in this web machine.
  - [00000000000076/log/3] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 500 Internal Server Error"
  - [00000000000076/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-2 on 0000000000009e: symptom dependency_down (0.8): Web machine is healthy itself but its upstream api returns HTTP 500, so its http health check fails with 503 upstream unavailable.
  - [0000000000009e/log/4] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 500 Internal Server Error"
  - [0000000000009e/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-2 on 00000000000076: symptom dependency_down (0.8): Same as 9e: web is up but the api upstream returns HTTP 500, causing the 503 health failure.
  - [00000000000076/log/3] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 500 Internal Server Error"
  - [00000000000076/log/2] "listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S2-1 on 00000000000244: faulty hung_process (0.4): The web process started and logged listening on port 8080 but never answers its own health check, timing out on the local /health endpoint, indicating a hung process.
  - [00000000000244/log/2] "listening on [::]:8080"
  - [00000000000244/check/http] "context deadline exceeded"
- scout-S2-1 on 00000000000314: faulty hung_process (0.4): Same signature: process logs listening on 8080 but health check to its own address times out, indicating a hung process.
  - [00000000000314/log/2] "listening on [::]:8080"
  - [00000000000314/check/http] "context deadline exceeded"
- scout-S2-2 on 00000000000314: symptom dependency_down (0.4): The web machine's own logs show it started and is listening on port 8080 with the correct upstream, but its health check times out reaching its own address, consistent with the api dependency being unreachable rather than a local fault.
  - [00000000000314/log/2] "listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
  - [00000000000314/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
- scout-S2-2 on 00000000000244: symptom dependency_down (0.4): Same signature as 00000000000314: started and listening correctly but health check times out, pointing to the shared api dependency rather than a local fault.
  - [00000000000244/log/2] "listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
  - [00000000000244/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
- scout-S3-1 on 00000000000026: faulty hung_process (0.6): The api v2 process on this machine has all 8 workers stuck (0 of 8 free, 212 requests queued), so it returns 500s while identical v2 machines with the same settings are healthy.
  - [00000000000026/log/7] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [00000000000026/check/http] "worker pool exhausted: 0 of 8 workers free"
- scout-S3-2 on 00000000000026: faulty hung_process (0.6): The api v2 process on this machine has all 8 workers stuck with 212 requests queued, exhausting the worker pool and returning 500s, while identical v2 machines with the same settings are healthy.
  - [00000000000026/log/7] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [00000000000026/check/http] "worker pool exhausted: 0 of 8 workers free"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: The api machine 00000000000026 on release v2 has wedged: all 8 workers are stuck with 212 requests queued, so it returns HTTP 500, which cascades to the web machines' 503 upstream-unavailable failures. The S2 web machines (00000000000244, 00000000000314) are also hung processes that log listening but never answer their own /health check, while identical v2 api machines and other web v1 machines are healthy, so this is not a bad release.
- evidence [00000000000026/log/7] "request queue full: 0 of 8 workers free, 212 requests waiting"
- evidence [00000000000026/check/http] "worker pool exhausted: 0 of 8 workers free"
- evidence [00000000000076/log/3] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 500 Internal Server Error"
- evidence [00000000000244/log/2] "listening on [::]:8080"
- plan: restart_machine on S3
- plan: restart_machine on S2
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| restart_machine | 00000000000026 | yes | no | 0 | verified: started; http passing (ok) |
| restart_machine | 00000000000244 | yes | no | 0 | verified: started; http passing (ok) |
| restart_machine | 00000000000314 | yes | no | 0 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 14, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 57 LLM calls, 156,772 tokens, 22 s
