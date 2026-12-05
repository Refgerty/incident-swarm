# Incident 10: wedged_process on api + stopped_by_mistake on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- wedged_process on api: 3 api machine(s): worker pool wedged until a restart; expected: restart_machine
- stopped_by_mistake on api: 3 api machine(s) stopped by hand; expected: start_machine
- red herring: harmless release api v15: LOG_FORMAT=json, HTTP_KEEPALIVE_S=30

## Alert

Alert 10:40:47Z, app swarm-lab-REDACTED: health checks failing: web 33 of 900 machines failing (ewr 8, fra 4, iad 7, ord 14); api 6 of 80 machines failing (ewr 2, fra 2, ord 2); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 8, fra 4, iad 7, ord 14, release v17: started; http critical (503 Service Unavailable | upstream unavailable) [33 machine(s)]
- S2: api in ewr 2, ord 1, release v15: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [3 machine(s)]
- S3: api in fra 2, ord 1, release v15: stopped; http warning (the machine hasn't started); last exit requested_stop [3 machine(s)]
- S4: web in ewr 217, fra 221, iad 218, ord 211, release v17: healthy [867 machine(s)]
- S5: api in ewr 18, fra 18, iad 20, ord 18, release v15: healthy [74 machine(s)]
- S6: web in ewr 5, fra 4, iad 5, ord 4, release v17: stopped on purpose (standby) [18 machine(s)]
- S7: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]
- R2.S1: api in fra 2, ord 1, release v15: stopped; http warning (the machine hasn't started); last exit requested_stop [3 machine(s)]
- R2.S2: web in ewr 225, fra 225, iad 225, ord 225, release v17: healthy [900 machine(s)]
- R2.S3: api in ewr 20, fra 18, iad 20, ord 19, release v15: healthy [77 machine(s)]
- R2.S4: web in ewr 5, fra 4, iad 5, ord 4, release v17: stopped on purpose (standby) [18 machine(s)]
- R2.S5: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 00000000000089: symptom dependency_down (0.8): Web machine is healthy itself but its upstream api returns HTTP 500 because the api worker pool is exhausted.
  - [00000000000089/log/97] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 500 Internal Server Error"
  - [00000000000089/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-1 on 00000000000010: faulty hung_process (0.7): Api worker pool is exhausted (0 of 8 workers free, 212 requests waiting), causing 500s that propagate to web.
  - [00000000000010/log/54] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [00000000000010/check/http] "worker pool exhausted: 0 of 8 workers free"
- scout-S1-2 on 000000000000a3: symptom dependency_down (0.8): Web machine is healthy itself (listening on 8080, correct upstream) but its upstream api returns HTTP 500, so its health check fails with 503 upstream unavailable.
  - [000000000000a3/log/97] "listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
  - [000000000000a3/log/99] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 500 Internal Server Error"
- scout-S1-2 on 00000000000010: faulty hung_process (0.7): API machine's worker pool is exhausted (0 of 8 workers free, 212 requests waiting), returning HTTP 500 to web callers.
  - [00000000000010/log/54] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [00000000000010/check/http] "worker pool exhausted: 0 of 8 workers free"
- scout-S2-1 on 00000000000010: symptom dependency_down (0.4): The api's worker pool is exhausted because requests to the partner upstream hang, but the partner machines themselves are healthy, so the fault lies in how this machine reaches the partner.
  - [00000000000010/log/54] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [00000000000010/check/http] "worker pool exhausted: 0 of 8 workers free"
- scout-S2-1 on 0000000000002b: symptom dependency_down (0.4): Same worker-pool exhaustion from hanging partner calls; partner machines are healthy so the issue is in reaching the partner.
  - [0000000000002b/log/61] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [0000000000002b/check/http] "worker pool exhausted: 0 of 8 workers free"
- scout-S2-2 on 0000000000002b: faulty bad_release (0.5): Release v15 set HTTP_KEEPALIVE_S=30 (and LOG_FORMAT=json) on all api machines, and the worker pool is exhausted (0 of 8 workers free, 212 requests waiting) right at the v15 start, while partner is healthy.
  - [0000000000002b/log/61] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [0000000000002b/check/http] "worker pool exhausted: 0 of 8 workers free"
- scout-S2-2 on 00000000000010: faulty bad_release (0.5): Same v15 release symptom: worker pool exhausted at v15 start with identical settings to the failing machine.
  - [00000000000010/log/54] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [00000000000010/check/http] "worker pool exhausted: 0 of 8 workers free"
- scout-S3-1 on 00000000000014: intentional stopped_by_mistake (0.6): The machine was stopped by a user request at 10:40:47Z (exit_code=130, requested_stop=true), leaving it stopped and failing its http health check.
  - [00000000000014/event/0] "exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000014/event/1] "stop stopping (by user)"
- scout-S3-1 on 00000000000034: intentional stopped_by_mistake (0.6): Same signature: stopped by a user request at 10:40:47Z with exit_code=130 and requested_stop=true.
  - [00000000000034/event/0] "exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000034/event/1] "stop stopping (by user)"
- scout-S3-2 on 00000000000034: intentional stopped_by_mistake (0.5): The machine was stopped by a user request (requested_stop=true, exit_code=130) at 10:40:47Z, leaving it stopped with the http check warning that it hasn't started; its settings match healthy peers and the partner is healthy.
  - [00000000000034/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000034/event/1] "stop stopping (by user)"
- scout-S3-2 on 00000000000014: intentional stopped_by_mistake (0.5): Same signature: stopped by a user request at 10:40:47Z with exit_code=130 and requested_stop=true, settings identical to healthy peers.
  - [00000000000014/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000014/event/1] "stop stopping (by user)"
- scout-S1-1 on 00000000000014: intentional stopped_by_mistake (0.6): The machine was stopped by a user stop request at 10:40:47Z (exit_code=130, requested_stop=true), leaving it stopped with a not-started health warning; it is not crashing or OOM-killed.
  - [00000000000014/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000014/event/1] "stop stopping (by user)"
- scout-S1-1 on 00000000000034: intentional stopped_by_mistake (0.6): Same signature: stopped by a user stop request at 10:40:47Z with exit_code=130 and requested_stop=true, not a crash or OOM.
  - [00000000000034/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000034/event/1] "stop stopping (by user)"
- scout-S1-1 on 00000000000039: intentional stopped_by_mistake (0.6): Same signature: stopped by a user stop request at 10:40:47Z with exit_code=130 and requested_stop=true, not a crash or OOM.
  - [00000000000039/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000039/event/1] "stop stopping (by user)"
- scout-S1-2 on 00000000000034: intentional stopped_by_mistake (0.6): The machine was stopped by a user request at 10:40:47Z (requested_stop, exit 130) and never restarted, so it is down while its settings match healthy peers.
  - [00000000000034/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000034/event/1] "stop stopping (by user)"
- scout-S1-2 on 00000000000014: intentional stopped_by_mistake (0.6): Stopped by a user request at 10:40:47Z (requested_stop, exit 130) and not restarted; settings identical to healthy api machines.
  - [00000000000014/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000014/event/1] "stop stopping (by user)"
- scout-S1-2 on 00000000000039: intentional stopped_by_mistake (0.6): Stopped by a user request at 10:40:47Z (requested_stop, exit 130) and not restarted; settings identical to healthy api machines.
  - [00000000000039/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000039/event/1] "stop stopping (by user)"
- scout-S1-3 on 00000000000039: intentional stopped_by_mistake (0.6): The machine was stopped by a user request at 10:40:47Z (exit_code=130, requested_stop=true), leaving it stopped with the http check warning that it hasn't started.
  - [00000000000039/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000039/event/1] "stop stopping (by user)"
- scout-S1-3 on 00000000000014: intentional stopped_by_mistake (0.6): Same signature: stopped by user request at 10:40:47Z with exit_code=130 and requested_stop=true, so it never started.
  - [00000000000014/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000014/event/1] "stop stopping (by user)"

Claims sent back by the evidence check: 1

## Lead

Diagnosis: Three api machines on release v15 have wedged worker pools (0 of 8 workers free, 212 requests waiting) returning HTTP 500, which propagates to web machines as 503 upstream unavailable; the same release works on 74 other api machines with identical settings, so this is a hung process rather than a bad release. The S3 api machines were stopped by a user request and are not part of the failure. Round 2: Three api machines (00000000000014, 00000000000034, 00000000000039) were stopped by a user stop request at 10:40:47Z (exit 130, requested_stop=true) and never restarted, so they fail health checks while their settings match healthy peers. They were stopped by mistake, not by a bad release or crash.
- evidence [00000000000010/log/54] "request queue full: 0 of 8 workers free, 212 requests waiting"
- evidence [00000000000010/check/http] "worker pool exhausted: 0 of 8 workers free"
- evidence [0000000000002b/check/http] "worker pool exhausted: 0 of 8 workers free"
- evidence [00000000000089/log/97] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 500 Internal Server Error"
- plan: restart_machine on S2
- plan: start_machine on R2.S1
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| restart_machine | 00000000000010 | yes | no | 0 | verified: started; http passing (ok) |
| restart_machine | 0000000000002b | yes | no | 0 | verified: started; http passing (ok) |
| restart_machine | 00000000000044 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000014 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000034 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000039 | yes | no | 0 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto** after 2 round(s); unhealthy machines before 39, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 11 agents, 80 LLM calls, 368,754 tokens, 37 s
