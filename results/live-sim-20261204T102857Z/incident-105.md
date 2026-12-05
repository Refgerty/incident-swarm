# Incident 105: stopped_by_mistake on api + bad_release/oom on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- stopped_by_mistake on api: 80 api machine(s) stopped by hand, all of them; expected: start_machine
- bad_release/oom on web: web v10 (rollout to ord only, 225 machines): cache of 320 MB on a 256 MB machine; then RATE_LIMIT_RPS=200, FEATURE_SEARCH_V2=on on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v4, v7, v8, v9
- red herring: harmless release api v7: HTTP_KEEPALIVE_S=75

## Alert

Alert 10:30:15Z, app swarm-lab-REDACTED: health checks failing: web 900 of 900 machines failing (ewr 225, fra 225, iad 225, ord 225); api 80 of 80 machines failing (ewr 20, fra 20, iad 20, ord 20); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 225, fra 225, iad 225, release v9: started; http critical (503 Service Unavailable | upstream unavailable) [675 machine(s)]
- S2: web in ord 225, release v11: stopped; http warning (the machine hasn't started) [225 machine(s)]
- S3: api in ewr 20, fra 20, iad 20, ord 20, release v7: stopped; http warning (the machine hasn't started); last exit requested_stop [80 machine(s)]
- S4: web in ewr 5, fra 4, iad 5, ord 4, release v9: stopped on purpose (standby) [18 machine(s)]
- S5: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 00000000000052: symptom dependency_down (0.8): Web machine's upstream api.process.swarm-lab-REDACTED.internal fails to resolve because the api group was stopped (requested_stop) at 10:30:15Z, so web returns 503 upstream unavailable.
  - [00000000000052/log/26] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -2] Name does not resolve"
  - [00000000000052/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-1 on 00000000000002: intentional stopped_by_mistake (0.7): All 80 api machines were stopped at 10:30:15Z (requested_stop, exit_code=130) by the v7 release, taking down the api tier that web depends on.
  - [00000000000002/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000002/log/15] "KeyboardInterrupt (traceback follows)"
- scout-S1-2 on 00000000000053: symptom dependency_down (0.8): The web machine's upstream api service is down (all api machines stopped), so web returns 503 upstream unavailable.
  - [00000000000053/log/24] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -2] Name does not resolve"
  - [00000000000053/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-2 on 00000000000003: faulty stopped_by_mistake (0.8): All api machines were stopped by a user stop at 10:30:15Z (requested_stop, exit 130), taking the api tier down and breaking web.
  - [00000000000003/event/1] "10:30:15Z stop stopping (by user)"
  - [00000000000003/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
- scout-S2-1 on 00000000000056: faulty oom (0.8): Release v10 raised CACHE_MB from 16 to 320 on a 256 MB machine, so the cache warm-up exceeds memory and the machine is OOM-killed/stopped at launch, never starting.
  - [00000000000056/state] "memory 256 MB"
  - [00000000000056/env/CACHE_MB] "setting CACHE_MB=320"
- scout-S2-2 on 00000000000058: symptom dependency_down (0.6): The web machine is stopped because its upstream api machines are all stopped (requested_stop), so it cannot serve and never started.
  - [00000000000058/check/http] "the machine hasn't started"
  - [00000000000058/log/40] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -2] Name does not resolve"
- scout-S2-2 on 00000000000056: symptom dependency_down (0.6): Same as 00000000000058: stopped web machine whose api upstream is down.
  - [00000000000056/check/http] "the machine hasn't started"
  - [00000000000056/event/0] "update stopped (by flyd)"
- scout-S3-1 on 00000000000002: intentional stopped_by_mistake (0.6): The api machines were all stopped by a user stop at 10:30:15Z (exit_code=130, requested_stop=true) right as release v7 rolled out, so they are down on purpose rather than crashing.
  - [00000000000002/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000002/event/1] "stop stopping (by user)"
- scout-S3-2 on 00000000000003: symptom dependency_down (0.5): The api machine was stopped by a user-initiated stop at 10:30:15Z (requested_stop, exit 130) and never restarted, so its health check warns it hasn't started; it fails only because it was stopped, not from its own config.
  - [00000000000003/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000003/event/1] "stop stopping (by user)"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: Two independent faults: api release v7 stopped all 80 api machines at 10:30:15Z (requested_stop, exit 130), which takes the api tier down and makes web return 503 upstream unavailable; separately, web release v10 raised CACHE_MB to 320 on 256 MB machines in ord, so those machines OOM/never start (v11 kept the bad CACHE_MB). The S1 web machines in ewr/fra/iad fail only because the api dependency is down and will recover once api is started.
- evidence [00000000000002/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
- evidence [00000000000002/event/1] "stop stopping (by user)"
- evidence [00000000000052/log/26] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -2] Name does not resolve"
- evidence [00000000000056/state] "memory 256 MB"
- plan: start_machine on S3
- plan: rollback_release on S2 to v9
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| start_machine | 00000000000002 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000003 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000005 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000006 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000007 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000008 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000009 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 0000000000000a | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 0000000000000b | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 0000000000000c | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 0000000000000d | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 0000000000000e | yes | no | 0 | verified: started; http passing (ok) |

... and 293 more (293 verified)

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 980, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 54 LLM calls, 216,419 tokens, 22 s
