# Incident 104: stopped_by_mistake on web + wedged_process on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- stopped_by_mistake on web: 54 web machine(s) stopped by hand; expected: start_machine
- wedged_process on web: 1 web machine(s): worker pool wedged until a restart; expected: restart_machine
- red herring: harmless release web v8: FEATURE_NEW_CHECKOUT=on, FEATURE_SEARCH_V2=on

## Alert

Alert 10:30:00Z, app swarm-lab-REDACTED: health checks failing: web 55 of 900 machines failing (ewr 8, fra 15, iad 18, ord 14); api 0 of 80 machines failing; partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 8, fra 14, iad 18, ord 14, release v8: stopped; http warning (the machine hasn't started); last exit requested_stop [54 machine(s)]
- S2: web in fra 1, release v8: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [1 machine(s)]
- S3: web in ewr 217, fra 210, iad 207, ord 211, release v8: healthy [845 machine(s)]
- S4: api in ewr 20, fra 20, iad 20, ord 20, release v3: healthy [80 machine(s)]
- S5: web in ewr 5, fra 4, iad 5, ord 4, release v8: stopped on purpose (standby) [18 machine(s)]
- S6: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 00000000000074: intentional stopped_by_mistake (0.6): The machine was stopped by a user request at 10:29:59Z (exit_code=130, requested_stop=true), leaving it stopped and failing its http health check; the KeyboardInterrupt traceback is just the requested stop.
  - [00000000000074/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000074/event/1] "stop stopping (by user)"
- scout-S1-1 on 00000000000079: intentional stopped_by_mistake (0.6): Same signature: stopped by a user request at 10:29:59Z with exit_code=130 and requested_stop=true, so it is down and failing its http check.
  - [00000000000079/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000079/event/1] "stop stopping (by user)"
- scout-S1-2 on 00000000000079: intentional stopped_by_mistake (0.5): The machine was stopped by a user request at 10:29:59Z (requested_stop=true, exit_code=130) right after release v8, leaving it not started and failing its http health check.
  - [00000000000079/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000079/event/1] "stop stopping (by user)"
- scout-S1-2 on 00000000000074: intentional stopped_by_mistake (0.5): Same signature: stopped by user request at 10:29:59Z with requested_stop=true, so it never started and fails its http check.
  - [00000000000074/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000074/event/1] "stop stopping (by user)"
- scout-S1-3 on 0000000000007c: intentional stopped_by_mistake (0.6): The machine was stopped by a user stop request at 10:29:59Z (exit_code=130, requested_stop=true) right after v8 started, so it never came up and its http check warns it hasn't started.
  - [0000000000007c/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [0000000000007c/event/1] "stop stopping (by user)"
- scout-S1-3 on 00000000000074: intentional stopped_by_mistake (0.6): Same signature: stopped by a user stop request at 10:29:59Z (exit_code=130, requested_stop=true) so it never started.
  - [00000000000074/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000074/event/1] "stop stopping (by user)"
- scout-S2-1 on 000000000000f3: faulty hung_process (0.6): The web v8 process on this machine has a wedged worker pool (0 of 8 workers free, 212 requests queued) while identical v8 machines are healthy, so the fault is local to this instance rather than the release or upstream.
  - [000000000000f3/log/22] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [000000000000f3/check/http] "500 Internal Server Error | worker pool exhausted: 0 of 8 workers free"
- scout-S2-2 on 000000000000f3: faulty hung_process (0.5): The web process on this machine has exhausted its worker pool (0 of 8 workers free, 212 requests waiting) and returns 500s, while its settings are identical to a healthy v8 machine and its upstream api is healthy.
  - [000000000000f3/log/22] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [000000000000f3/check/http] "500 Internal Server Error | worker pool exhausted: 0 of 8 workers free"
- scout-S2-3 on 000000000000f3: faulty hung_process (0.6): The web v8 process on this machine has a fully exhausted worker pool (0 of 8 free, 212 requests waiting), so its HTTP health check returns 500 while all other v8 web machines with identical settings are healthy.
  - [000000000000f3/check/http] "worker pool exhausted: 0 of 8 workers free"
  - [000000000000f3/log/22] "request queue full: 0 of 8 workers free, 212 requests waiting"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: 54 web machines in S1 were stopped by a user stop request at 10:29:59Z (exit_code=130, requested_stop=true) right after release v8, so they never started and fail their http check; one S2 machine (000000000000f3) has a locally wedged worker pool while identical v8 machines are healthy. The S1 machines need to be started again and the S2 machine restarted; api and partner are healthy and need no action.
- evidence [00000000000074/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
- evidence [00000000000074/event/1] "stop stopping (by user)"
- evidence [00000000000074/check/http] "warning: the machine hasn't started"
- evidence [000000000000f3/check/http] "worker pool exhausted: 0 of 8 workers free"
- plan: start_machine on S1
- plan: restart_machine on S2
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| start_machine | 00000000000074 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000079 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 0000000000007c | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 0000000000008f | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 0000000000009b | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 0000000000009d | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 000000000000b2 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 000000000000b5 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 000000000000ca | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 000000000000d4 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 000000000000eb | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 000000000000fa | yes | no | 0 | verified: started; http passing (ok) |

... and 43 more (43 verified)

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 55, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 47 LLM calls, 168,897 tokens, 14 s
