# Incident 106: hung_process on api + stopped_by_mistake on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- hung_process on api: 2 api machine(s): service process frozen (SIGSTOP); expected: restart_machine
- stopped_by_mistake on api: 15 api machine(s) stopped by hand; expected: start_machine
- red herring: harmless release web v13: FEATURE_NEW_CHECKOUT=on, HTTP_KEEPALIVE_S=30

## Alert

Alert 10:30:39Z, app swarm-lab-REDACTED: health checks failing: web 27 of 900 machines failing (ewr 9, fra 6, iad 4, ord 8); api 17 of 80 machines failing (ewr 3, fra 6, iad 4, ord 4); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 9, fra 6, iad 4, ord 8, release v13: started; http critical (503 Service Unavailable | upstream unavailable) [27 machine(s)]
- S2: api in ewr 3, fra 5, iad 4, ord 3, release v8: stopped; http warning (the machine hasn't started); last exit requested_stop [15 machine(s)]
- S3: api in fra 1, ord 1, release v8: started; http critical (Get "http://[fdaa:0:1::3c]:8080/health": context deadline exceeded (Cl) [2 machine(s)]
- S4: web in ewr 216, fra 219, iad 221, ord 217, release v13: healthy [873 machine(s)]
- S5: api in ewr 17, fra 14, iad 16, ord 16, release v8: healthy [63 machine(s)]
- S6: web in ewr 5, fra 4, iad 5, ord 4, release v13: stopped on purpose (standby) [18 machine(s)]
- S7: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 00000000000068: symptom dependency_down (0.6): Web machine returns 503 because its upstream api hostname does not resolve, so the failure originates downstream in the api group.
  - [00000000000068/log/27] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -2] Name does not resolve"
  - [00000000000068/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-1 on 0000000000003c: faulty hung_process (0.5): This api machine's own health check times out (context deadline exceeded) even though it logs as started and listening, indicating a hung process.
  - [0000000000003c/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [0000000000003c/log/20] "api v8: listening on [::]:8080, upstream http://partner.process.swarm-lab-REDACTED.internal:8080"
- scout-S1-2 on 00000000000089: symptom dependency_down (0.8): Web machine is healthy itself but its upstream api returns 503 / DNS resolution failures because api machines are stopped or failing.
  - [00000000000089/log/7] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
  - [00000000000089/log/27] "[Errno -2] Name does not resolve"
- scout-S1-2 on 00000000000007: intentional stopped_by_mistake (0.5): api-ewr-10 was stopped by user at 10:30:39Z (requested_stop), removing an upstream that web machines depend on.
  - [00000000000007/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000007/event/1] "stop stopping (by user)"
- scout-S2-1 on 00000000000007: intentional stopped_by_mistake (0.6): The machine was stopped by a user-requested stop at 10:30:39Z (exit_code=130, requested_stop=true) right after starting v8, so it is intentionally stopped rather than crashing.
  - [00000000000007/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000007/event/1] "stop stopping (by user)"
- scout-S2-1 on 00000000000015: intentional stopped_by_mistake (0.6): Same pattern: a user-requested stop at 10:30:39Z (exit_code=130, requested_stop=true) after v8 start, not a crash.
  - [00000000000015/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000015/event/1] "stop stopping (by user)"
- scout-S2-2 on 00000000000015: intentional stopped_by_mistake (0.5): The machine was stopped by a user request (requested_stop=true, exit 130) one second after starting on release v8, leaving it stopped with a health warning.
  - [00000000000015/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000015/event/1] "stop stopping (by user)"
- scout-S2-2 on 00000000000007: intentional stopped_by_mistake (0.5): Same pattern: a user-requested stop one second after start on v8 left the machine stopped.
  - [00000000000007/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000007/event/1] "stop stopping (by user)"
- scout-S3-1 on 0000000000003c: faulty hung_process (0.4): The api process on v8 starts and listens on 8080 but never answers /health, so the health check times out; the machine itself is hung, not a downstream failure since partner is healthy.
  - [0000000000003c/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [0000000000003c/log/20] "api v8: listening on [::]:8080"
- scout-S3-1 on 0000000000003e: faulty hung_process (0.4): Same signature: v8 process listens on 8080 but /health times out, with partner healthy so the fault is local to the machine.
  - [0000000000003e/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [0000000000003e/log/21] "api v8: listening on [::]:8080"
- scout-S3-2 on 0000000000003e: faulty hung_process (0.4): The api process on this machine accepts connections on port 8080 but never answers /health, so the health check times out even though the partner dependency and other api machines are healthy.
  - [0000000000003e/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [0000000000003e/log/21] "api v8: listening on [::]:8080, upstream http://partner.process.swarm-lab-REDACTED.internal:8080"
- scout-S3-2 on 0000000000003c: faulty hung_process (0.4): Same signature: the api process listens on 8080 but does not respond to /health, causing a client timeout while its dependencies are healthy.
  - [0000000000003c/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [0000000000003c/log/20] "api v8: listening on [::]:8080, upstream http://partner.process.swarm-lab-REDACTED.internal:8080"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: The api group's S2 machines were stopped by a user-requested stop at 10:30:39Z (exit 130, requested_stop=true), removing upstreams that web machines depend on, which is why web S1 machines return 503 / DNS resolution failures. The S3 api machines (0000000000003c, 0000000000003e) are on the same release v8 as healthy api machines and merely hung, so they need a restart, not a rollback.
- evidence [00000000000007/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
- evidence [00000000000007/event/1] "stop stopping (by user)"
- evidence [00000000000089/log/7] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
- evidence [00000000000068/log/27] "Name does not resolve"
- plan: start_machine on S2
- plan: restart_machine on S3
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| start_machine | 00000000000007 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000015 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000016 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000017 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000022 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000028 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 0000000000002d | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 0000000000002e | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000034 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 0000000000003f | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000041 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000044 | yes | no | 0 | verified: started; http passing (ok) |

... and 5 more (5 verified)

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 44, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 54 LLM calls, 219,793 tokens, 27 s
