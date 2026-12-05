# Incident 5: wedged_process on api

## Ground truth (hidden from the swarm)

- wedged_process on api: 3 api machine(s): worker pool wedged until a restart; expected: restart_machine

## Alert

Alert 10:51:15Z, app swarm-lab-REDACTED: health checks failing: web 36 of 900 machines failing (ewr 12, fra 10, iad 7, ord 7); api 3 of 80 machines failing (fra 3); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 12, fra 10, iad 7, ord 7, release v2: started; http critical (503 Service Unavailable | upstream unavailable) [36 machine(s)]
- S2: api in fra 3, release v4: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [3 machine(s)]
- S3: web in ewr 213, fra 215, iad 218, ord 218, release v2: healthy [864 machine(s)]
- S4: api in ewr 20, fra 17, iad 20, ord 20, release v4: healthy [77 machine(s)]
- S5: web in ewr 5, fra 4, iad 5, ord 4, release v2: stopped on purpose (standby) [18 machine(s)]
- S6: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 0000000000005b: symptom dependency_down (0.8): Web machine returns 503 because its upstream api returns HTTP 500 (worker pool exhausted) due to api-fra-04 being overloaded.
  - [0000000000005b/log/76] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 500 Internal Server Error"
  - [0000000000005b/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-1 on 0000000000000a: faulty hung_process (0.7): api-fra-04's worker pool is exhausted (0 of 8 workers free, 212 requests waiting) causing 500s; its partner upstream is healthy so the fault is in this machine's request handling.
  - [0000000000000a/log/18] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [0000000000000a/check/http] "500 Internal Server Error | worker pool exhausted: 0 of 8 workers free"
- scout-S1-2 on 0000000000007c: symptom dependency_down (0.8): web v2 returns 503 because its upstream api (api-fra-04) is exhausted and returns HTTP 500.
  - [0000000000007c/log/75] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 500 Internal Server Error"
  - [0000000000007c/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-2 on 0000000000000a: faulty hung_process (0.7): api-fra-04's worker pool is exhausted (0 of 8 workers free, 212 requests waiting), so it returns 500 to web; its partner upstream is healthy, so the fault is in this machine.
  - [0000000000000a/check/http] "500 Internal Server Error | worker pool exhausted: 0 of 8 workers free"
  - [0000000000000a/log/18] "request queue full: 0 of 8 workers free, 212 requests waiting"
- scout-S1-3 on 00000000000090: symptom dependency_down (0.8): Web machine returns 503 because its upstream api returns HTTP 500 due to exhausted worker pool, which stems from the api's partner dependency being unreachable.
  - [00000000000090/log/76] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 500 Internal Server Error"
  - [00000000000090/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-3 on 0000000000000a: faulty dependency_down (0.8): Api worker pool is exhausted (0 of 8 workers free) because its partner upstream hostname does not resolve, so requests hang and pile up.
  - [0000000000000a/log/18] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [0000000000000a/log/5] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
- scout-S2-1 on 0000000000000a: faulty hung_process (0.6): Release v4 removed RATE_LIMIT_RPS (200 -> unset), so the api no longer throttles requests and its 8-worker pool is exhausted with 212 requests queued, returning 500s.
  - [0000000000000a/log/18] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [0000000000000a/check/http] "worker pool exhausted: 0 of 8 workers free"
- scout-S2-1 on 0000000000003f: faulty hung_process (0.5): Same v4 release removed RATE_LIMIT_RPS, exhausting the worker pool and returning 500s.
  - [0000000000003f/log/15] "request queue full: 0 of 8 workers free, 212 requests waiting"
- scout-S2-2 on 0000000000003f: faulty bad_release (0.6): Release v4 removed RATE_LIMIT_RPS (200 -> unset), so the api accepts unbounded requests and exhausts its 8-worker pool, returning 500s.
  - [release/api/v4] "RATE_LIMIT_RPS: 200 -> (unset)"
  - [0000000000003f/log/15] "request queue full: 0 of 8 workers free, 212 requests waiting"
- scout-S2-3 on 00000000000043: faulty hung_process (0.6): The api v4 worker pool is exhausted (0 of 8 workers free, 212 requests waiting), so requests hang and health checks return 500; the partner-unreachable errors are all above the health-check mark and are earlier history, and the partner machines are healthy.
  - [00000000000043/log/15] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [00000000000043/check/http] "worker pool exhausted: 0 of 8 workers free"
- scout-S2-3 on 0000000000000a: faulty hung_process (0.5): Same worker-pool exhaustion on api v4 in fra causes 500s and failing health checks.
  - [0000000000000a/check/http] "worker pool exhausted: 0 of 8 workers free"

Claims sent back by the evidence check: 1

## Lead

Diagnosis: The three failing api machines in fra (S2) are wedged: their worker pools are exhausted (0 of 8 free, 212 queued) and return 500, while 77 other api machines on the same v4 release pass checks, so the release is not the cause. The web S1 machines fail only because their upstream api returns 500 and will recover once the api machines are restarted; the partner is healthy and not involved.
- evidence [0000000000003f/log/15] "request queue full: 0 of 8 workers free, 212 requests waiting"
- evidence [0000000000000a/check/http] "worker pool exhausted: 0 of 8 workers free"
- evidence [0000000000005b/log/76] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 500 Internal Server Error"
- plan: restart_machine on S2
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| restart_machine | 0000000000000a | yes | no | 0 | verified: started; http passing (ok) |
| restart_machine | 0000000000003f | yes | no | 0 | verified: started; http passing (ok) |
| restart_machine | 00000000000043 | yes | no | 0 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 39, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 57 LLM calls, 219,583 tokens, 25 s
