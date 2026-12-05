# Incident 5: wedged_process on api

## Ground truth (hidden from the swarm)

- wedged_process on api: 3 api machine(s): worker pool wedged until a restart; expected: restart_machine

## Alert

Alert 10:39:16Z, app swarm-lab-REDACTED: health checks failing: web 33 of 900 machines failing (ewr 9, fra 9, iad 10, ord 5); api 3 of 80 machines failing (fra 3); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 9, fra 9, iad 10, ord 5, release v6: started; http critical (503 Service Unavailable | upstream unavailable) [33 machine(s)]
- S2: api in fra 3, release v7: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [3 machine(s)]
- S3: web in ewr 216, fra 216, iad 215, ord 220, release v6: healthy [867 machine(s)]
- S4: api in ewr 20, fra 17, iad 20, ord 20, release v7: healthy [77 machine(s)]
- S5: web in ewr 5, fra 4, iad 5, ord 4, release v6: stopped on purpose (standby) [18 machine(s)]
- S6: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 00000000000053: symptom dependency_down (0.8): Web machine returns 503 because its upstream api returns HTTP 500 (worker pool exhausted), which is caused by the api's partner dependency being unreachable.
  - [00000000000053/log/87] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 500 Internal Server Error"
  - [00000000000053/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-1 on 00000000000009: faulty dependency_down (0.7): Api worker pool is exhausted (0 of 8 free, 212 waiting) because its partner upstream does not resolve, so requests hang and the pool fills.
  - [00000000000009/log/30] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [00000000000009/log/18] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
- scout-S1-2 on 00000000000079: symptom dependency_down (0.8): Web v6 returns 503 because its upstream api returns HTTP 500; the api failure traces to api machine 00000000000009 whose worker pool is exhausted.
  - [00000000000079/log/76] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 500 Internal Server Error"
  - [00000000000079/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-2 on 00000000000009: faulty hung_process (0.7): api-fra-04's worker pool is exhausted (0 of 8 workers free, 212 requests waiting), so it returns 500 to web callers.
  - [00000000000009/check/http] "worker pool exhausted: 0 of 8 workers free"
  - [00000000000009/log/30] "request queue full: 0 of 8 workers free, 212 requests waiting"
- scout-S1-3 on 000000000000b4: symptom dependency_down (0.8): The web machine's upstream api returns HTTP 500 because the api worker pool is exhausted, so its http health check fails with 503.
  - [000000000000b4/log/88] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 500 Internal Server Error"
  - [000000000000b4/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-3 on 00000000000009: faulty hung_process (0.7): The api machine's worker pool is exhausted (0 of 8 workers free, 212 requests waiting), causing 500s to its web callers.
  - [00000000000009/log/30] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [00000000000009/check/http] "500 Internal Server Error | worker pool exhausted: 0 of 8 workers free"
- scout-S2-1 on 00000000000009: symptom dependency_down (0.6): The api's worker pool is exhausted because its upstream partner hostname does not resolve, so requests hang and pile up in the queue.
  - [00000000000009/log/18] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
  - [00000000000009/log/30] "request queue full: 0 of 8 workers free, 212 requests waiting"
- scout-S2-1 on 0000000000003c: symptom dependency_down (0.6): Same as 00000000000009: partner hostname does not resolve, exhausting the worker pool.
  - [0000000000003c/log/17] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
  - [0000000000003c/log/31] "request queue full: 0 of 8 workers free, 212 requests waiting"
- scout-S2-1 on 00000000000045: symptom dependency_down (0.5): Same signature: partner hostname does not resolve, exhausting the worker pool.
  - [00000000000045/check/http] "worker pool exhausted: 0 of 8 workers free"
- scout-S2-2 on 0000000000003c: symptom dependency_down (0.6): The api's worker pool is exhausted because its upstream partner hostname does not resolve, so requests hang and fill the queue.
  - [0000000000003c/log/17] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
  - [0000000000003c/log/31] "request queue full: 0 of 8 workers free, 212 requests waiting"
- scout-S2-2 on 00000000000009: symptom dependency_down (0.6): Same as 3c: partner hostname does not resolve, exhausting the worker pool.
  - [00000000000009/log/18] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
  - [00000000000009/check/http] "worker pool exhausted: 0 of 8 workers free"
- scout-S2-2 on 00000000000045: symptom dependency_down (0.5): Same as 3c: partner hostname does not resolve, exhausting the worker pool.
  - [00000000000045/check/http] "worker pool exhausted: 0 of 8 workers free"
- scout-S2-3 on 00000000000045: faulty hung_process (0.6): The api v7 process's worker pool is exhausted (0 of 8 workers free, 212 requests waiting), so it returns 500s and fails its health check; the partner dependency is healthy and reachable, so the fault is in this machine's own request handling.
  - [00000000000045/log/31] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [00000000000045/check/http] "worker pool exhausted: 0 of 8 workers free"
- scout-S2-3 on 00000000000009: faulty hung_process (0.5): Same signature: worker pool exhausted on api v7 while the partner dependency is healthy, so the fault is in the api machine itself.
  - [00000000000009/check/http] "worker pool exhausted: 0 of 8 workers free"
  - [00000000000001/check/http] "passing: ok"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: The api machines in fra (00000000000009, 0000000000003c, 00000000000045) exhaust their worker pools because their partner upstream hostname does not resolve, so requests hang and the queue fills; the web 503s are only downstream of these api 500s. The partner machines themselves are healthy and partner-owned, so the fault is on our side: the api's partner hostname resolution is broken, not the partner service.
- evidence [00000000000009/log/18] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
- evidence [00000000000009/log/30] "request queue full: 0 of 8 workers free, 212 requests waiting"
- evidence [00000000000045/log/19] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
- evidence [00000000000053/log/87] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 500 Internal Server Error"
- escalate: The api's partner hostname (partner.process.swarm-lab-REDACTED.internal) fails to resolve from our api machines while the partner machines are healthy and reachable, so this is a DNS/service-discovery problem on our side, not a bad release (all api machines run v7 and most are healthy) and not a partner outage. A person must check the internal DNS record / service discovery for the partner hostname and fix resolution; the web 503s will clear once the api worker pools drain.

## Rollout

No actions ran.

## Outcome

- status: **escalated** after 1 round(s); unhealthy machines before 36, after the soak 41
- grade: outcome WRONG, diagnosis WRONG, harmful 0, wasted 0, false resolved no
- grading note: missed wedged_process on api: expected restart_machine
- cost: 7 agents, 57 LLM calls, 246,973 tokens, 22 s
