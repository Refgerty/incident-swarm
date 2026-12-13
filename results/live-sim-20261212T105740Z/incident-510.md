# Incident 510: hung_process on api + stopped_by_mistake on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- hung_process on api: 3 api machine(s): service process frozen (SIGSTOP); expected: restart_machine
- stopped_by_mistake on api: 4 api machine(s) stopped by hand; expected: start_machine
- red herring: harmless release api v22: FEATURE_SEARCH_V2=on

## Alert

Alert 11:01:37Z, app swarm-lab-REDACTED: health checks failing: web 27 of 70 machines failing (ewr 10, iad 10, ord 7); api 7 of 12 machines failing (ewr 2, iad 1, ord 4); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 10, iad 10, ord 7, release v25: started; http critical (503 Service Unavailable | upstream unavailable) [27 machine(s)]
- S2: api in ewr 2, iad 1, ord 1, release v22: stopped; http warning (the machine hasn't started); last exit requested_stop [4 machine(s)]
- S3: api in ord 3, release v22: started; http critical (Get "http://[fdaa:0:1::6]:8080/health": context deadline exceeded (Cli) [3 machine(s)]
- S4: web in ewr 13, iad 14, ord 16, release v25: healthy [43 machine(s)]
- S5: web in ewr 2, iad 2, ord 2, release v25: stopped on purpose (standby) [6 machine(s)]
- S6: api in ewr 2, iad 3, release v22: healthy [5 machine(s)]
- S7: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 0000000000000f: symptom dependency_down (0.8), cause from api: Web machine is healthy itself (v25 listens on 8080 with the correct api upstream); its 503 comes from the api group, whose ord machines are wedged with all workers busy and health checks timing out.
  - [0000000000000f/log/94] "listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
  - [0000000000000f/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-2 on 00000000000010: symptom dependency_down (0.8), cause from api: Web is healthy itself but its upstream api machines are wedged (workers exhausted, health checks timing out), so web returns 503 upstream unavailable.
  - [00000000000010/log/80] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
  - [00000000000010/log/81] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
- scout-S2-1 on 00000000000005: faulty stopped_by_mistake (0.8): The machine was stopped from outside (requested_stop, exit 130) at 11:01:37Z while it was running v22, and it is not a standby, so it never came back up.
  - [00000000000005/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000005/event/1] "stop stopping (by user)"
- scout-S2-1 on 00000000000007: faulty stopped_by_mistake (0.7): Same signature: stopped from outside at 11:01:37Z (requested_stop, exit 130) while running v22, not a standby.
  - [00000000000007/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000007/event/1] "stop stopping (by user)"
- scout-S2-2 on 00000000000007: intentional standby (0.6): The machine was stopped on purpose (requested_stop, exit 130) as part of the v22 rollout and is a standby, not a fault.
  - [00000000000007/event/0] "exit stopped (by flyd): exit_code=130 oom_killed=false requested_stop=true"
  - [00000000000007/event/1] "stop stopping (by user)"
- scout-S3-1 on 00000000000006: faulty hung_process (0.5): After release v22 the api process starts and logs listening on 8080, but then answers nothing: the health check times out awaiting headers and no new log line appears after 11:01:37Z.
  - [00000000000006/log/56] "api v22: listening on [::]:8080"
  - [00000000000006/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
- scout-S3-1 on 0000000000000d: faulty hung_process (0.5): Same signature: v22 starts and listens on 8080, then the health check times out awaiting headers with nothing logged since 11:01:37Z.
  - [0000000000000d/log/54] "api v22: listening on [::]:8080"
  - [0000000000000d/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
- scout-S3-2 on 0000000000000d: faulty hung_process (0.6): After release v22 started at 11:01:37Z the api process logged that it was listening but then stopped answering: the health check times out awaiting headers and nothing has been logged since, so the process is hung.
  - [0000000000000d/log/54] "api v22: listening on [::]:8080"
  - [0000000000000d/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
- scout-S3-2 on 00000000000006: faulty hung_process (0.5): Same signature as 0000000000000d: release v22 started at 11:01:37Z, logged listening, and then the health check times out with no further logs, so the process is hung.
  - [00000000000006/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [00000000000006/state] "health checks failing since 11:01:37Z"

Claims sent back by the evidence check: 3

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: The three ord api machines (S3) are hung processes on release v22, which works fine on the other api machines (S6), so this is a wedged process needing a restart rather than a bad release. The four stopped api machines (S2) were stopped by mistake and should be started; the web 503s (S1) are depende
- evidence [00000000000006/state] "api-ord-03 (api, ord): started, release v22, memory 256 MB, health checks failing since 11:01:37Z"
- evidence [00000000000006/check/http] "health check http: critical: Get "http://[fdaa:0:1::6]:8080/health": context deadline exceeded (Client.Timeout exceeded "
- evidence [0000000000000d/state] "api-ord-09 (api, ord): started, release v22, memory 256 MB, health checks failing since 11:01:37Z"
- evidence [0000000000000d/check/http] "health check http: critical: Get "http://[fdaa:0:1::d]:8080/health": context deadline exceeded (Client.Timeout exceeded "
- plan: restart_machine on S3
- plan: start_machine on S2
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| restart_machine | 00000000000006 | yes | no | 0 | verified: started; http passing (ok) |
| restart_machine | 0000000000000d | yes | no | 0 | verified: started; http passing (ok) |
| restart_machine | 0000000000000e | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000005 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000007 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 00000000000008 | yes | no | 0 | verified: started; http passing (ok) |
| start_machine | 0000000000000a | yes | no | 0 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 34, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 59 LLM calls, 300,353 tokens, 21 s
