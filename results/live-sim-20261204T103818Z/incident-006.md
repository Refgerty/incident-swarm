# Incident 6: stopped_by_mistake on web + hung_process on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- stopped_by_mistake on web: 389 web machine(s) stopped by hand; expected: start_machine
- hung_process on web: 2 web machine(s): service process frozen (SIGSTOP); expected: restart_machine
- red herring: harmless release web v11: FEATURE_SEARCH_V2=on

## Alert

Alert 10:39:40Z, app swarm-lab-REDACTED: health checks failing: web 391 of 900 machines failing (ewr 89, fra 95, iad 104, ord 103); api 0 of 80 machines failing; partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 88, fra 95, iad 104, ord 102, release v11: stopped; http warning (the machine hasn't started); last exit requested_stop [389 machine(s)]
- S2: web in ewr 1, ord 1, release v11: started; http critical (Get "http://[fdaa:0:1::57]:8080/health": context deadline exceeded (Cl) [2 machine(s)]
- S3: web in ewr 136, fra 130, iad 121, ord 122, release v11: healthy [509 machine(s)]
- S4: api in ewr 20, fra 17, iad 20, ord 20, release v7: healthy [77 machine(s)]
- S5: web in ewr 5, fra 4, iad 5, ord 4, release v11: stopped on purpose (standby) [18 machine(s)]
- S6: api in fra 3, release v8: healthy [3 machine(s)]
- S7: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 00000000000054: intentional stopped_by_mistake (0.5): The machine was stopped by a user request at 10:39:40Z (exit_code=130, requested_stop=true) right after starting v11, so it never came up and the http check warns it hasn't started.
  - [00000000000054/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000054/event/1] "stop stopping (by user)"
- scout-S1-1 on 0000000000005c: intentional stopped_by_mistake (0.5): Same pattern: user-requested stop at 10:39:40Z with exit_code=130 and requested_stop=true, so the machine never started serving.
  - [0000000000005c/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [0000000000005c/event/1] "stop stopping (by user)"
- scout-S1-2 on 0000000000005c: intentional stopped_by_mistake (0.5): The machine was stopped by a user request at 10:39:40Z right after starting on v11, so it is stopped rather than broken; the stop appears to be part of a mass stop of 389 web machines.
  - [0000000000005c/event/1] "10:39:40Z stop stopping (by user)"
  - [0000000000005c/event/0] "exit_code=130 oom_killed=false requested_stop=true"
- scout-S1-3 on 0000000000005e: intentional stopped_by_mistake (0.5): The machine was stopped by a user-requested stop (exit_code=130, requested_stop=true) at 10:39:40Z, right after starting on v11, so it never came up to serve health checks.
  - [0000000000005e/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [0000000000005e/event/1] "stop stopping (by user)"
- scout-S1-3 on 00000000000054: intentional stopped_by_mistake (0.5): Same pattern: user-requested stop at 10:39:40Z with exit_code=130, machine never started serving.
  - [00000000000054/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000054/event/1] "stop stopping (by user)"
- scout-S2-1 on 00000000000057: faulty bad_release (0.6): Release v7 set CACHE_TTL_S=0 (eviction disabled), so the request cache grows unbounded and exhausts the 256 MB memory, hanging the process so health checks time out; v11 still carries CACHE_TTL_S=300 but the machine is stuck in the memory-pressure state.
  - [00000000000057/log/46] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
  - [00000000000057/log/51] "memory pressure: request cache holds 192 MB and keeps growing"
- scout-S2-1 on 000000000001ed: faulty bad_release (0.6): Same v7 CACHE_TTL_S=0 release caused unbounded cache growth and memory pressure, hanging the process so health checks time out.
  - [000000000001ed/log/47] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
  - [000000000001ed/log/52] "memory pressure: request cache holds 192 MB and keeps growing"
- scout-S2-2 on 000000000001ed: faulty hung_process (0.4): The v11 process started and bound port 8080 but never answers /health, timing out the health check while other v11 machines are healthy.
  - [000000000001ed/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [000000000001ed/log/81] "web v11: listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S2-2 on 00000000000057: faulty hung_process (0.4): Same as 000000000001ed: v11 started and listening on 8080 but /health times out, while the api upstream is healthy.
  - [00000000000057/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [00000000000057/log/80] "web v11: listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S2-3 on 00000000000057: faulty hung_process (0.6): The v7 release set CACHE_TTL_S=0 (eviction disabled), causing the request cache to grow unbounded to 192 MB and beyond on a 256 MB machine, so the process hangs and the /health endpoint times out; v11 restored CACHE_TTL_S=300 but the machine is still stuck from the earlier v7 run.
  - [00000000000057/log/46] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
  - [00000000000057/log/51] "memory pressure: request cache holds 192 MB and keeps growing"
- scout-S2-3 on 000000000001ed: faulty hung_process (0.6): Same v7 CACHE_TTL_S=0 release disabled cache eviction, growing the request cache past 192 MB on a 256 MB machine and hanging the process so health checks time out.
  - [000000000001ed/log/47] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
  - [000000000001ed/log/52] "memory pressure: request cache holds 192 MB and keeps growing"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: 389 web machines were stopped by a user-requested stop at 10:39:40Z (exit_code=130, requested_stop=true) right after v11 started, so they never came up and their http checks warn they haven't started; this is a mistaken mass stop, not a bad release. The 2 S2 machines are hung from the earlier v7 CACHE_TTL_S=0 memory-pressure run and need a restart, not a rollback.
- evidence [00000000000054/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
- evidence [00000000000054/event/1] "stop stopping (by user)"
- evidence [00000000000057/log/46] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
- evidence [00000000000057/log/51] "memory pressure: request cache holds 192 MB and keeps growing"
- plan: start_machine on S1
- plan: restart_machine on S2
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| start_machine | 00000000000054 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 0000000000005c | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 0000000000005e | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 0000000000005f | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000060 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000062 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000063 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000065 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000067 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 0000000000006b | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 0000000000006e | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000070 | yes | no | 0 | verified: started; http passing (ok) |

... and 379 more (379 verified)

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 391, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 51 LLM calls, 237,465 tokens, 20 s
