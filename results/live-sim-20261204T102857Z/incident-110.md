# Incident 110: stopped_by_mistake on api + wedged_process on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- stopped_by_mistake on api: 3 api machine(s) stopped by hand; expected: start_machine
- wedged_process on web: 3 web machine(s): worker pool wedged until a restart; expected: restart_machine
- red herring: harmless release web v24: LOG_FORMAT=json, HTTP_KEEPALIVE_S=75

## Alert

Alert 10:32:15Z, app swarm-lab-REDACTED: health checks failing: web 3 of 900 machines failing (fra 1, iad 2); api 3 of 80 machines failing (ewr 1, ord 2); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: api in ewr 1, ord 2, release v13: stopped; http warning (the machine hasn't started); last exit requested_stop [3 machine(s)]
- S2: web in fra 1, iad 2, release v24: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [3 machine(s)]
- S3: web in ewr 225, fra 224, iad 223, ord 225, release v24: healthy [897 machine(s)]
- S4: api in ewr 19, fra 20, iad 20, ord 18, release v13: healthy [77 machine(s)]
- S5: web in ewr 5, fra 4, iad 5, ord 4, release v24: stopped on purpose (standby) [18 machine(s)]
- S6: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]
- R2.S1: web in fra 1, iad 2, release v24: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [3 machine(s)]
- R2.S2: web in ewr 225, fra 224, iad 223, ord 225, release v24: healthy [897 machine(s)]
- R2.S3: api in ewr 20, fra 20, iad 20, ord 20, release v13: healthy [80 machine(s)]
- R2.S4: web in ewr 5, fra 4, iad 5, ord 4, release v24: stopped on purpose (standby) [18 machine(s)]
- R2.S5: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 00000000000010: intentional stopped_by_mistake (0.6): The machine was stopped by a user-requested stop at 10:32:15Z (exit_code=130, requested_stop=true), not a crash or OOM; it is a victim of the churn of rapid v7-v15 releases and the v14 bad UPSTREAM, but its own stop was requested.
  - [00000000000010/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000010/event/1] "stop stopping (by user)"
- scout-S1-1 on 00000000000011: intentional stopped_by_mistake (0.6): Same as 00000000000010: stopped by a user-requested stop at 10:32:15Z with exit_code=130, no OOM.
  - [00000000000011/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000011/event/1] "stop stopping (by user)"
- scout-S1-1 on 00000000000042: intentional stopped_by_mistake (0.6): Same as 00000000000010: stopped by a user-requested stop at 10:32:15Z with exit_code=130, no OOM.
  - [00000000000042/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000042/event/1] "stop stopping (by user)"
- scout-S1-2 on 00000000000011: intentional stopped_by_mistake (0.5): The machine was stopped by a user-requested stop at 10:32:15Z (exit_code=130, requested_stop=true), leaving it stopped with a health-check warning; its settings match healthy peers and its logs show only noise.
  - [00000000000011/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000011/event/1] "stop stopping (by user)"
- scout-S1-2 on 00000000000010: intentional stopped_by_mistake (0.5): Same as 00000000000011: stopped by a user-requested stop at 10:32:15Z, settings identical to healthy peers.
  - [00000000000010/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000010/event/1] "stop stopping (by user)"
- scout-S1-2 on 00000000000042: intentional stopped_by_mistake (0.5): Same as 00000000000011: stopped by a user-requested stop at 10:32:15Z, settings identical to healthy peers.
  - [00000000000042/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000042/event/1] "stop stopping (by user)"
- scout-S1-3 on 00000000000042: intentional stopped_by_mistake (0.6): The machine was stopped by a user-requested stop at 10:32:15Z (exit_code=130, requested_stop=true), leaving it stopped with a 'hasn't started' health warning; its settings and upstream are correct and match healthy peers.
  - [00000000000042/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000042/event/1] "stop stopping (by user)"
- scout-S1-3 on 00000000000010: intentional stopped_by_mistake (0.6): Same as 00000000000042: a user-requested stop at 10:32:15Z left it stopped with correct settings and upstream.
  - [00000000000010/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000010/event/1] "stop stopping (by user)"
- scout-S1-3 on 00000000000011: intentional stopped_by_mistake (0.6): Same as 00000000000042: a user-requested stop at 10:32:15Z left it stopped with correct settings and upstream.
  - [00000000000011/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000011/event/1] "stop stopping (by user)"
- scout-S2-1 on 00000000000203: symptom dependency_down (0.6): Web worker pool exhausted because its upstream api returned 503 while api machines were being stopped, so requests queued up.
  - [00000000000203/log/71] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
  - [00000000000203/log/81] "request queue full: 0 of 8 workers free, 212 requests waiting"
- scout-S2-1 on 00000000000010: intentional stopped_by_mistake (0.5): api-ord-11 was stopped by user at 10:32:15Z (requested_stop, exit 130), removing capacity that caused web upstream 503s and worker pool exhaustion.
  - [00000000000010/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000010/event/1] "stop stopping (by user)"
- scout-S2-2 on 000000000002ae: faulty bad_release (0.6): Release v24 set HTTP_KEEPALIVE_S=75, which keeps upstream connections open and exhausts the 8-worker pool (0 of 8 free, 212 requests waiting), producing 500s.
  - [000000000002ae/log/64] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [000000000002ae/env/HTTP_KEEPALIVE_S] "setting HTTP_KEEPALIVE_S=75"
- scout-S2-3 on 0000000000037e: symptom dependency_down (0.6): The web machine's worker pool is exhausted because its upstream api returns 503 Service Unavailable, caused by api machines being stopped (requested_stop) at 10:32:15Z.
  - [0000000000037e/log/66] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
  - [0000000000037e/log/75] "request queue full: 0 of 8 workers free, 212 requests waiting"
- scout-S2-3 on 00000000000010: intentional stopped_by_mistake (0.5): This api machine was stopped by a user request at 10:32:15Z, removing capacity that the web tier depends on.
  - [00000000000010/event/1] "stop stopping (by user)"
  - [00000000000010/event/0] "requested_stop=true"
- scout-S1-1 on 00000000000203: faulty bad_release (0.6): Release v24 set HTTP_KEEPALIVE_S=75 and LOG_FORMAT=json on the web group; the worker pool is exhausted (0 of 8 workers free, 212 requests waiting) so the http health check returns 500.
  - [00000000000203/log/81] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [00000000000203/check/http] "worker pool exhausted: 0 of 8 workers free"
- scout-S1-1 on 000000000002ae: faulty bad_release (0.5): Same v24 release leaves the worker pool exhausted (0 of 8 workers free, 212 requests waiting), causing the 500 health check failure.
  - [000000000002ae/log/64] "request queue full: 0 of 8 workers free, 212 requests waiting"
- scout-S1-1 on 0000000000037e: faulty bad_release (0.5): Same v24 release leaves the worker pool exhausted, causing the 500 health check failure.
  - [0000000000037e/check/http] "worker pool exhausted: 0 of 8 workers free"
  - [0000000000037e/env/HTTP_KEEPALIVE_S] "HTTP_KEEPALIVE_S=75"
- scout-S1-2 on 000000000002ae: faulty bad_release (0.6): Release v24 set HTTP_KEEPALIVE_S=75 on this web machine, and the resulting keep-alive connections exhaust the 8-worker pool (0 of 8 workers free, 212 requests waiting), producing 500s; the healthy web machines (S2) did not receive this setting.
  - [000000000002ae/env/HTTP_KEEPALIVE_S] "setting HTTP_KEEPALIVE_S=75"
  - [release/web/v24] "HTTP_KEEPALIVE_S: (unset) -> 75"
- scout-S1-3 on 0000000000037e: faulty bad_release (0.6): Release v24 set HTTP_KEEPALIVE_S=75 on this web machine, and its worker pool is exhausted (0 of 8 workers free, 212 requests waiting) because keep-alive connections are held open, starving the pool and returning 500s.
  - [0000000000037e/log/75] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [0000000000037e/log/76] "request queue full: 0 of 8 workers free, 212 requests waiting"

Claims sent back by the evidence check: 1

## Lead

Diagnosis: The api machines in S1 (00000000000010, 00000000000011, 00000000000042) were stopped by a user-requested stop at 10:32:15Z, removing api capacity; the web S2 machines then saw upstream 503s and exhausted their worker pools. The api machines are stopped by mistake and must be started to restore capacity, which will let the web machines recover on their own. Round 2: The three S1 machines run the same v24 release and identical settings as the 897 healthy S2 web machines, so the release is not what distinguishes them; their worker pools are wedged (0 of 8 workers free, 212 requests waiting) and the http health check returns 500. A hung process on a release that works elsewhere needs a restart, not a rollback.
- evidence [00000000000010/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
- evidence [00000000000010/event/1] "stop stopping (by user)"
- evidence [00000000000203/log/71] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
- evidence [000000000002ae/log/64] "request queue full: 0 of 8 workers free, 212 requests waiting"
- plan: start_machine on S1
- plan: restart_machine on R2.S1
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| start_machine | 00000000000010 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000011 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000042 | yes | no | 0 | verified: started; http passing (ok) |
| restart_machine | 00000000000203 | yes | no | 0 | verified: started; http passing (ok) |
| restart_machine | 000000000002ae | yes | no | 0 | verified: started; http passing (ok) |
| restart_machine | 0000000000037e | yes | no | 0 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto** after 2 round(s); unhealthy machines before 6, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 11 agents, 82 LLM calls, 365,263 tokens, 37 s
