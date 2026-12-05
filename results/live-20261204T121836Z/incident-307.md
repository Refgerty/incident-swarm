# Incident 307: hung_process on api + stopped_by_mistake on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- hung_process on api: 3 api machine(s): service process frozen (SIGSTOP); expected: restart_machine
- stopped_by_mistake on api: 3 api machine(s) stopped by hand; expected: start_machine
- red herring: harmless release api v23: LOG_FORMAT=json, HTTP_KEEPALIVE_S=75

## Alert

Alert 12:19:40Z, app swarm-lab-REDACTED: health checks failing: web 17 of 70 machines failing (ewr 4, iad 12, ord 1); api 6 of 12 machines failing (ewr 1, iad 3, ord 2); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 2, iad 10, ord 1, release v16: started; http critical (503 Service Unavailable | upstream unavailable) [13 machine(s)]
- S2: web in ewr 2, iad 2, release v16: started; http critical (context deadline exceeded (Client.Timeout exceeded while awaiting head) [4 machine(s)]
- S3: api in ewr 1, iad 1, ord 1, release v23: stopped; http warning (the machine hasn't started); last exit requested_stop [3 machine(s)]
- S4: api in iad 2, ord 1, release v23: started; http critical (context deadline exceeded (Client.Timeout exceeded while awaiting head) [3 machine(s)]
- S5: web in ewr 19, iad 12, ord 22, release v16: healthy [53 machine(s)]
- S6: api in ewr 3, iad 1, ord 2, release v23: healthy [6 machine(s)]
- S7: web in ewr 2, iad 2, ord 2, release v15: stopped on purpose (standby) [6 machine(s)]
- S8: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 8116136c90d578: faulty hung_process (0.6): The api process stopped answering: health check times out awaiting headers with no log output after the failure began, while an identically-configured peer stays healthy.
  - [8116136c90d578/log/99] "Health check 'http' on port 8080 has failed. Your app is not responding properly."
  - [8116136c90d578/log/98] "machine exec: running command"
- scout-S1-1 on 822d90a7491e48: symptom dependency_down (0.6): Web returns 503 because its upstream api times out; the web process itself is healthy and listening.
  - [822d90a7491e48/log/97] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
  - [822d90a7491e48/log/94] "listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S1-2 on 867e32be110d18: symptom dependency_down (0.8): The web machine's upstream api call times out, so it returns 503; the api machines it depends on are themselves failing.
  - [867e32be110d18/log/95] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
  - [867e32be110d18/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-2 on 8116136c90d578: faulty hung_process (0.6): The api machine's health check times out awaiting headers with nothing logged since the failure began, indicating its process no longer answers.
  - [8116136c90d578/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [8116136c90d578/log/99] "Health check 'http' on port 8080 has failed. Your app is not responding properly."
- scout-S2-1 on 85e357a4951338: symptom dependency_down (0.8): Web machine is healthy itself but its upstream api times out, so its http health check exceeds the deadline.
  - [85e357a4951338/log/97] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
  - [85e357a4951338/log/95] "Health check 'http' on port 8080 is now passing."
- scout-S2-1 on 8116136c90d578: faulty hung_process (0.5): Api v23 machine started and passed checks, then stopped responding with nothing logged after the failure began, indicating a hung process.
  - [8116136c90d578/log/97] "Health check 'http' on port 8080 is now passing."
  - [8116136c90d578/log/99] "Health check 'http' on port 8080 has failed."
- scout-S2-2 on 84391dc2d46248: symptom dependency_down (0.7): The web machine's health check times out because its upstream api machines (e.g. 8116136c90d578) are not responding, so the web process hangs awaiting headers.
  - [84391dc2d46248/log/98] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
  - [84391dc2d46248/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
- scout-S2-2 on 8116136c90d578: faulty hung_process (0.5): The api process started and passed checks, then stopped answering (health check times out awaiting headers with nothing logged after the failure began), so it hangs and blocks its web callers.
  - [8116136c90d578/log/97] "Health check 'http' on port 8080 is now passing."
  - [8116136c90d578/log/99] "Health check 'http' on port 8080 has failed. Your app is not responding properly."
- scout-S3-1 on d8d2129c965968: intentional stopped_by_mistake (0.6): The machine was stopped by a user request (SIGINT, exit 130, requested_stop=true) seconds after starting, so it is down on purpose rather than crashing.
  - [d8d2129c965968/event/1] "stop stopping (by user)"
  - [d8d2129c965968/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
- scout-S3-2 on 83d3de1a74e528: intentional stopped_by_mistake (0.6): The machine was stopped by a user stop request at 12:18:51Z, right after release v23 rolled out, so it is down on purpose rather than broken.
  - [83d3de1a74e528/event/1] "12:18:51Z stop stopping (by user)"
  - [83d3de1a74e528/event/0] "requested_stop=true"
- scout-S3-2 on 8116136c90d578: faulty hung_process (0.5): The api process stopped answering after 12:18:58Z (health check times out awaiting headers with nothing logged since), while its partner upstream is healthy.
  - [8116136c90d578/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [8116136c90d578/log/97] "Health check 'http' on port 8080 is now passing."
- scout-S4-1 on 8116136c90d578: faulty hung_process (0.5): The api process stopped answering after startup: health checks time out awaiting headers with nothing logged since 12:18:58Z, indicating a hung process rather than a crash or OOM.
  - [8116136c90d578/log/96] "listening on [::]:8080, upstream http://partner.process.swarm-lab-REDACTED.internal:8080"
  - [8116136c90d578/log/97] "Health check 'http' on port 8080 is now passing."
- scout-S4-1 on 8ed9e53c167de8: faulty hung_process (0.5): Same signature: api v23 starts and passes health checks, then stops responding with header timeouts and no further logs, indicating a hung process.
  - [8ed9e53c167de8/log/97] "Health check 'http' on port 8080 is now passing."
  - [8ed9e53c167de8/log/99] "Health check 'http' on port 8080 has failed. Your app is not responding properly."
- scout-S4-2 on 857274db4554d8: symptom dependency_down (0.4): The api process starts and listens on 8080, then its http health check times out awaiting headers with nothing logged after the failure began, consistent with it hanging on its upstream partner call; settings match healthy api machines, so the fault is not in this machine's config.
  - [857274db4554d8/log/95] "api v23: listening on [::]:8080, upstream http://partner.process.swarm-lab-REDACTED.internal:8080"
  - [857274db4554d8/log/99] "Health check 'http' on port 8080 has failed. Your app is not responding properly."

Claims sent back by the evidence check: 0

## Lead

Diagnosis: The api v23 release changed HTTP_KEEPALIVE_S to 75 and LOG_FORMAT to json; on the failing api machines the process starts, passes checks, then hangs (health check times out awaiting headers with no further logs) while identically-configured peers on the same release stay healthy, and the web machines' 503s are only a downstream symptom of the api timeouts. The three stopped api machines were stopped by user request (requested_stop), not a crash.
- evidence [8116136c90d578/log/97] "Health check 'http' on port 8080 is now passing."
- evidence [8116136c90d578/log/99] "Health check 'http' on port 8080 has failed. Your app is not responding properly."
- evidence [8116136c90d578/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
- evidence [822d90a7491e48/log/97] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
- plan: restart_machine on S4
- plan: start_machine on S3
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| restart_machine | 8116136c90d578 | yes | no | 35 | verified: started; http passing (ok) |
| restart_machine | 857274db4554d8 | yes | no | 34 | verified: started; http passing (ok) |
| restart_machine | 8ed9e53c167de8 | yes | no | 34 | verified: started; http passing (ok) |
| start_machine | d8d2129c965968 | yes | no | 34 | verified: started; http passing (ok) |
| start_machine | 83d3de1a74e528 | yes | no | 34 | verified: started; http passing (ok) |
| start_machine | d8d0496c6e3d28 | yes | no | 34 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 23, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 9 agents, 64 LLM calls, 317,704 tokens, 155 s
