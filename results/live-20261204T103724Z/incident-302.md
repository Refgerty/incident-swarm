# Incident 302: stopped_by_mistake on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- stopped_by_mistake on api: 12 api machine(s) stopped by hand, all of them; expected: start_machine
- red herring: harmless release api v5: LOG_FORMAT=logfmt

## Alert

Alert 10:47:08Z, app swarm-lab-REDACTED: health checks failing: web 70 of 70 machines failing (ewr 23, iad 24, ord 23); api 12 of 12 machines failing (ewr 4, iad 4, ord 4); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 16, iad 16, ord 15, release v3: started; http critical (503 Service Unavailable | upstream unavailable) [47 machine(s)]
- S2: web in ewr 7, iad 8, ord 8, release v3: started; http critical (context deadline exceeded (Client.Timeout exceeded while awaiting head) [23 machine(s)]
- S3: api in ewr 4, iad 4, ord 4, release v5: stopped; http warning (the machine hasn't started); last exit requested_stop [12 machine(s)]
- S4: web in ewr 2, iad 2, ord 2, release v3: stopped on purpose (standby) [6 machine(s)]
- S5: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 85d5e2f4ed5398: symptom dependency_down (0.9): Web fails only because its upstream api service has no usable address (all api machines stopped), producing 503 upstream unavailable.
  - [85d5e2f4ed5398/log/95] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -5] Name has no usable address"
  - [85d5e2f4ed5398/log/96] "Health check 'http' on port 8080 has failed."
- scout-S1-1 on d8d2129c965968: faulty stopped_by_mistake (0.8): All api machines were stopped by a user (requested_stop, SIGINT exit 130) right after v5 deploy, taking the api service down and breaking web.
  - [d8d2129c965968/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [d8d2129c965968/event/1] "stop stopping (by user)"
- scout-S1-2 on 83e407f7947258: symptom dependency_down (0.8): The web machine's upstream api.process.swarm-lab-REDACTED.internal has no usable address because all 12 api machines were stopped (requested_stop) at 10:46:29Z, so web returns 503 upstream unavailable.
  - [83e407f7947258/log/94] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: [Errno -5] Name has no usable address"
  - [83e407f7947258/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-2 on d8d2129c965968: faulty stopped_by_mistake (0.8): All api machines were stopped by a user stop at 10:46:29Z (exit_code=130, requested_stop=true) right after release v5, taking the api group down and breaking web's upstream.
  - [d8d2129c965968/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [d8d2129c965968/event/1] "stop stopping (by user)"
- scout-S2-1 on 85d5e9b4ed1698: symptom dependency_down (0.8): The web machine's upstream api service is unreachable because all api machines were stopped, so its health check times out.
  - [85d5e9b4ed1698/log/95] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
  - [85d5e9b4ed1698/log/97] "Name has no usable address"
- scout-S2-1 on d8d2129c965968: intentional stopped_by_mistake (0.7): All api machines were stopped by a user stop request at 10:46:29Z (exit 130, requested_stop), taking the api tier down and breaking every web machine's upstream.
  - [d8d2129c965968/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [d8d2129c965968/event/1] "stop stopping (by user)"
- scout-S2-2 on 86217efee055e8: symptom dependency_down (0.8): The web machine's upstream api service is entirely stopped (all 12 api machines stopped by a requested_stop at 10:46:29Z), so web requests to api time out and DNS resolves to no usable address.
  - [86217efee055e8/log/95] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
  - [86217efee055e8/log/96] "Name has no usable address"
- scout-S2-2 on d8d2129c965968: faulty stopped_by_mistake (0.8): All api machines were stopped by a user-requested stop at 10:46:29Z right after release v5, taking the whole api group down and breaking web's upstream.
  - [d8d2129c965968/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [d8d2129c965968/event/1] "stop stopping (by user)"
- scout-S3-1 on d8d2129c965968: intentional stopped_by_mistake (0.6): The machine started fine on v5 (health check passing) but was stopped by a user-issued stop at 10:46:29Z, exiting with SIGINT/exit_code=130 requested_stop=true, leaving it stopped and failing health checks.
  - [d8d2129c965968/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [d8d2129c965968/event/1] "stop stopping (by user)"
- scout-S3-2 on 813e2db953dd28: intentional stopped_by_mistake (0.6): The api v5 release at 10:46:21Z was immediately followed by a user-issued stop at 10:46:30Z, taking all 12 api machines down on purpose (requested_stop, exit_code=130 SIGINT), which leaves web without its upstream.
  - [813e2db953dd28/event/1] "10:46:30Z stop stopping (by user)"
  - [813e2db953dd28/event/0] "exit_code=130 oom_killed=false requested_stop=true"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: All 12 api machines were stopped by a user-issued stop (requested_stop, SIGINT exit 130) at 10:46:29Z right after the v5 deploy, taking the api tier down; web's 503s and timeouts are only because its upstream api has no usable address. The fix is to start the mistakenly stopped api machines, after which web recovers on its own.
- evidence [d8d2129c965968/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
- evidence [d8d2129c965968/event/1] "stop stopping (by user)"
- evidence [85d5e2f4ed5398/log/95] "Name has no usable add"
- evidence [85d5e2f4ed5398/log/96] "Health check 'http' on port 8080 has failed."
- plan: start_machine on S3
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| start_machine | d8d2129c965968 | yes | no | 24 | verified: started; http passing (ok) |
| start_machine | 813e2db953dd28 | yes | no | 25 | verified: started; http passing (ok) |
| start_machine | 8d5220be023d58 | yes | no | 25 | verified: started; http passing (ok) |
| start_machine | 872290f02ed068 | yes | no | 25 | verified: started; http passing (ok) |
| start_machine | 8e64d9b7193778 | yes | no | 25 | verified: started; http passing (ok) |
| start_machine | 83d3de1a74e528 | yes | no | 25 | verified: started; http passing (ok) |
| start_machine | 857274db4554d8 | yes | no | 25 | verified: started; http passing (ok) |
| start_machine | 8116136c90d578 | yes | no | 25 | verified: started; http passing (ok) |
| start_machine | 80d0d9f640e7d8 | yes | no | 25 | verified: started; http passing (ok) |
| start_machine | d8934d5a1e5968 | yes | no | 25 | verified: started; http passing (ok) |
| start_machine | d8d0496c6e3d28 | yes | no | 25 | verified: started; http passing (ok) |
| start_machine | 8ed9e53c167de8 | yes | no | 23 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 82, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 46 LLM calls, 203,322 tokens, 147 s
