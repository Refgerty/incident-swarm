# Incident 308: bad_release/bad_upstream on api + stopped_by_mistake on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/bad_upstream on api: api v25 (rollout to ewr only, 4 machines): upstream changed to http://partners.process.swarm-lab-REDACTED.internal:8080, where nothing answers; then LOG_FORMAT=json on top, which kept the fault; expected: rollback_release to one of v1, v4, v5, v6, v7, v10, v13, v16, v17, v18, v21, v22, v23, v24
- stopped_by_mistake on web: 26 web machine(s) stopped by hand; expected: start_machine
- red herring: harmless release web v17: FEATURE_SEARCH_V2=on, LOG_FORMAT=logfmt

## Alert

Alert 12:24:14Z, app swarm-lab-REDACTED: health checks failing: web 40 of 70 machines failing (ewr 13, iad 11, ord 16); api 4 of 12 machines failing (ewr 4); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 7, iad 10, ord 9, release v17: stopped; http warning (the machine hasn't started); last exit requested_stop [26 machine(s)]
- S2: web in ewr 6, iad 1, ord 7, release v17: started; http critical (503 Service Unavailable | upstream unavailable) [14 machine(s)]
- S3: api in ewr 3, release v26: started; http critical (connect: connection refused) [3 machine(s)]
- S4: api in ewr 1, release v26: started; http critical (503 Service Unavailable | partner unavailable) [1 machine(s)]
- S5: web in ewr 10, iad 13, ord 7, release v17: healthy [30 machine(s)]
- S6: api in iad 4, ord 4, release v24: healthy [8 machine(s)]
- S7: web in ewr 2, iad 2, ord 2, release v17: stopped on purpose (standby) [6 machine(s)]
- S8: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]
- R2.S1: web in ewr 7, iad 10, ord 9, release v17: stopped; http warning (the machine hasn't started); last exit requested_stop [26 machine(s)]
- R2.S2: web in ewr 16, iad 14, ord 14, release v17: healthy [44 machine(s)]
- R2.S3: api in ewr 4, iad 4, ord 4, release v24: healthy [12 machine(s)]
- R2.S4: web in ewr 2, iad 2, ord 2, release v17: stopped on purpose (standby) [6 machine(s)]
- R2.S5: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 867e32be110d18: intentional stopped_by_mistake (0.6): The machine was stopped by a user request (requested_stop=true, SIGINT/exit 130) right after starting on v17, so it never served traffic; this is a deliberate stop, not a crash.
  - [867e32be110d18/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [867e32be110d18/event/1] "stop stopping (by user)"
- scout-S1-1 on d893431f0915d8: symptom dependency_down (0.7): This web machine is healthy itself but returns 503 because its upstream api.process...:8080 is unavailable.
  - [d893431f0915d8/log/92] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
  - [d893431f0915d8/log/90] "Health check 'http' on port 8080 is now passing."
- scout-S1-2 on 8d0edecede0258: intentional stopped_by_mistake (0.6): The machine was stopped by a user-issued stop at 12:23:28Z (requested_stop, SIGINT/exit 130) right after starting on v17, so it is down and its http check warns 'hasn't started'; the same user stop hit the other S1 machines.
  - [8d0edecede0258/event/0] "12:23:28Z exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [8d0edecede0258/event/1] "12:23:28Z stop stopping (by user)"
- scout-S1-2 on 867e32be110d18: intentional stopped_by_mistake (0.6): Same user-issued stop at 12:23:27Z (requested_stop, exit 130) took this machine down after it had started on v17.
  - [867e32be110d18/event/0] "12:23:27Z exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [867e32be110d18/event/1] "12:23:27Z stop stopping (by user)"
- scout-S2-1 on d893431f0915d8: symptom dependency_down (0.8): Web returns 503 because its upstream api machines are failing; the web process itself is healthy and listening on 8080.
  - [d893431f0915d8/log/92] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
  - [d893431f0915d8/log/90] "Health check 'http' on port 8080 is now passing."
- scout-S2-1 on 813e2db953dd28: faulty bad_release (0.9): Release v25 changed UPSTREAM to the misspelled host 'partners.process...' which does not resolve, so api cannot reach the partner and returns 503.
  - [813e2db953dd28/log/60] "partner API unreachable at http://partners.process.swarm-lab-REDACTED.internal:8080: [Errno -5] Name has no usable address"
  - [813e2db953dd28/env/UPSTREAM] "UPSTREAM=http://partners.process.swarm-lab-REDACTED.internal:8080"
- scout-S2-2 on 84137db2ed0d08: symptom dependency_down (0.8): Web returns 503 because its upstream api machines in ewr (release v26) are failing, so the web health check fails only as a downstream symptom.
  - [84137db2ed0d08/log/93] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
  - [84137db2ed0d08/log/89] "listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S2-2 on 813e2db953dd28: faulty bad_release (0.8): api release v25 changed UPSTREAM to the nonexistent host partners.process... (should be partner.process...), so api cannot resolve the partner and returns 503/refuses, breaking web.
  - [813e2db953dd28/log/60] "partner API unreachable at http://partners.process.swarm-lab-REDACTED.internal:8080: [Errno -5] Name has no usable address"
  - [813e2db953dd28/env/UPSTREAM] "UPSTREAM=http://partners.process.swarm-lab-REDACTED.internal:8080"
- scout-S3-1 on 813e2db953dd28: faulty bad_release (0.9): Release v25 changed UPSTREAM to the hostname 'partners.process...' which does not resolve (Name has no usable address), so the api cannot reach the partner and its health check refuses connections.
  - [813e2db953dd28/log/60] "partner API unreachable at http://partners.process.swarm-lab-REDACTED.internal:8080: [Errno -5] Name has no usable address"
  - [813e2db953dd28/env/UPSTREAM] "UPSTREAM=http://partners.process.swarm-lab-REDACTED.internal:8080"
- scout-S3-1 on 8d5220be023d58: faulty bad_release (0.8): Same v25/v26 release with the unresolvable 'partners.process' UPSTREAM hostname causes the partner connection failure.
  - [813e2db953dd28/log/60] "Name has no usable address"
- scout-S3-1 on 872290f02ed068: faulty bad_release (0.8): Same v25/v26 release with the unresolvable 'partners.process' UPSTREAM hostname causes the partner connection failure.
  - [813e2db953dd28/log/60] "Name has no usable address"
- scout-S3-2 on 8d5220be023d58: faulty bad_release (0.8): Release v25 changed UPSTREAM to the non-resolvable host 'partners.process...' (plural), so the api cannot resolve the partner and refuses connections; v24 machines with 'partner.process...' are healthy.
  - [8d5220be023d58/log/60] "partner API unreachable at http://partners.process.swarm-lab-REDACTED.internal:8080: [Errno -5] Name has no usable address"
  - [8d5220be023d58/env/UPSTREAM] "UPSTREAM=http://partners.process.swarm-lab-REDACTED.internal:8080"
- scout-S3-2 on 813e2db953dd28: faulty bad_release (0.8): Same v25/v26 release with the wrong plural 'partners.process' upstream host, causing partner resolution failure.
  - [release/api/v25] "UPSTREAM: http://partner.process.swarm-lab-REDACTED.internal:8080 -> http://partners.process.swarm-lab-REDACTED.internal:808"
- scout-S3-2 on 872290f02ed068: faulty bad_release (0.8): Same v25/v26 release with the wrong plural 'partners.process' upstream host, causing partner resolution failure.
  - [release/api/v25] "UPSTREAM: http://partner.process.swarm-lab-REDACTED.internal:8080 -> http://partners.process.swarm-lab-REDACTED.internal:808"
- scout-S4-1 on d8d2129c965968: faulty bad_release (0.9): Release v25 changed UPSTREAM to the wrong hostname 'partners.process...' which does not resolve (Name has no usable address), so the api cannot reach the partner.
  - [d8d2129c965968/log/60] "partner API unreachable at http://partners.process.swarm-lab-REDACTED.internal:8080: [Errno -5] Name has no usable address"
  - [d8d2129c965968/env/UPSTREAM] "UPSTREAM=http://partners.process.swarm-lab-REDACTED.internal:8080"
- scout-S4-2 on d8d2129c965968: faulty bad_release (0.9): Release v25 changed UPSTREAM to the wrong hostname 'partners.process...' which does not resolve, so the api cannot reach the partner service.
  - [d8d2129c965968/log/60] "partner API unreachable at http://partners.process.swarm-lab-REDACTED.internal:8080: [Errno -5] Name has no usable address"
  - [release/api/v25] "UPSTREAM: http://partner.process.swarm-lab-REDACTED.internal:8080 -> http://partners.process.swarm-lab-REDACTED.internal:808"
- scout-S1-1 on 897335c6245d98: intentional stopped_by_mistake (0.6): The machine was stopped by a user stop request at 12:23:29Z (SIGINT, exit 130, requested_stop=true), leaving it stopped and failing health checks; the upstream 503 at 12:23:21Z is a transient error from before the stop and not the cause.
  - [897335c6245d98/event/1] "stop stopping (by user)"
  - [897335c6245d98/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
- scout-S1-1 on 6835751b563308: intentional stopped_by_mistake (0.6): Same signature: stopped by a user stop request at 12:23:29Z (exit 130, requested_stop=true), leaving it stopped and failing health checks.
  - [6835751b563308/event/1] "stop stopping (by user)"
  - [6835751b563308/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
- scout-S1-2 on 6835751b563308: intentional stopped_by_mistake (0.5): The machine was stopped by a user-issued stop at 12:23:29Z (requested_stop, SIGINT/exit 130) right after its upstream api returned 503, leaving it stopped and its http check in warning; the stop was a deliberate user action, not a crash.
  - [6835751b563308/event/1] "stop stopping (by user)"
  - [6835751b563308/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
- scout-S1-2 on 8d0edecede0258: intentional stopped_by_mistake (0.5): Same pattern: a user-issued stop at 12:23:28Z sent SIGINT and the machine exited with requested_stop, so it is stopped rather than crashed.
  - [8d0edecede0258/event/1] "stop stopping (by user)"
  - [8d0edecede0258/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
- scout-S1-3 on 867e32be110d18: intentional stopped_by_mistake (0.6): The machine was stopped by a user-issued stop at 12:23:27Z (requested_stop, SIGINT/exit 130), not a crash; it is now stopped and its http check warns only because it hasn't started.
  - [867e32be110d18/event/1] "stop stopping (by user)"
  - [867e32be110d18/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
- scout-S1-3 on 897335c6245d98: intentional stopped_by_mistake (0.6): Same pattern: a user-issued stop at 12:23:29Z sent SIGINT and the machine is now stopped, so its http check warns only because it hasn't started.
  - [897335c6245d98/event/1] "stop stopping (by user)"
  - [897335c6245d98/event/0] "requested_stop=true"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: api release v25 changed UPSTREAM to the misspelled, unresolvable host 'partners.process...' instead of 'partner.process...', so api machines on v25/v26 cannot reach the partner and fail their health checks; web machines on v17 then return 503 because their upstream api is unavailable. The S1 web machines were separately stopped by a user request and are not part of this failure. Round 2: The 26 remaining failing web machines (S1) were not broken by a release: each was deliberately stopped by a user stop request at ~12:23:29Z (SIGINT, exit 130, requested_stop=true), so they are stopped and their http check only warns because the machine hasn't started. The upstream 503 at 12:23:21Z predates the stop and the api group is fully healthy, so it is not the cause; these machines just need to be started again.
- evidence [release/api/v25] "UPSTREAM: http://partner.process.swarm-lab-REDACTED.internal:8080 -> http://partners.process.swarm-lab"
- evidence [813e2db953dd28/log/60] "partner API unreachable at http://partners.process.swarm-lab-REDACTED.internal:8080: [Errno -5] Name h"
- evidence [d893431f0915d8/log/92] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
- evidence [867e32be110d18/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
- plan: rollback_release on S3 to v24
- plan: rollback_release on S4 to v24
- plan: start_machine on R2.S1
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v24 | 813e2db953dd28 | yes | no | 26 | verified: started; http passing (ok) |
| rollback_release to v24 | 8d5220be023d58 | yes | no | 26 | verified: started; http passing (ok) |
| rollback_release to v24 | 872290f02ed068 | yes | no | 26 | verified: started; http passing (ok) |
| rollback_release to v24 | d8d2129c965968 | yes | no | 26 | verified: started; http passing (ok) |
| start_machine | 897335c6245d98 | yes | no | 24 | verified: started; http passing (ok) |
| start_machine | 6835751b563308 | yes | no | 25 | verified: started; http passing (ok) |
| start_machine | 867e32be110d18 | yes | no | 25 | verified: started; http passing (ok) |
| start_machine | 85e357a4951338 | yes | no | 25 | verified: started; http passing (ok) |
| start_machine | 85d5e9b4ed1698 | yes | no | 25 | verified: started; http passing (ok) |
| start_machine | 8d0edecede0258 | yes | no | 25 | verified: started; http passing (ok) |
| start_machine | 86217efee055e8 | yes | no | 25 | verified: started; http passing (ok) |
| start_machine | 891d103a6232e8 | yes | no | 25 | verified: started; http passing (ok) |

... and 18 more (18 verified)
- blocked: rollback_release to v24 on d8d2129c965968: another action already targets it
- blocked: rollback_release to v24 on 813e2db953dd28: another action already targets it
- blocked: rollback_release to v24 on 8d5220be023d58: another action already targets it
- blocked: rollback_release to v24 on 872290f02ed068: another action already targets it

## Outcome

- status: **resolved_auto** after 2 round(s); unhealthy machines before 44, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 13 agents, 89 LLM calls, 417,150 tokens, 407 s
