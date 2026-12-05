# Incident 310: bad_release/port on web + hung_process on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/port on web: web v22 (full rollout, 76 machines): listens on 8096, the health check probes 8080; then HTTP_KEEPALIVE_S=30 on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v6, v7, v8, v9, v10, v13, v14, v15, v16, v17, v18, v21
- hung_process on api: 3 api machine(s): service process frozen (SIGSTOP); expected: restart_machine
- red herring: harmless release api v32: HTTP_KEEPALIVE_S=75

## Alert

Alert 12:41:54Z, app swarm-lab-REDACTED: health checks failing: web 70 of 70 machines failing (ewr 23, iad 24, ord 23); api 3 of 12 machines failing (ewr 1, iad 2); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 23, iad 24, ord 23, release v23: started; http critical (connect: connection refused) [70 machine(s)]
- S2: api in ewr 1, iad 2, release v32: started; http critical (context deadline exceeded (Client.Timeout exceeded while awaiting head) [3 machine(s)]
- S3: api in ewr 3, iad 2, ord 4, release v32: healthy [9 machine(s)]
- S4: web in ewr 2, iad 2, ord 2, release v23: stopped on purpose (standby) [6 machine(s)]
- S5: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 85d5e2f4ed5398: faulty wrong_port (0.8): Release v22 changed PORT from 8080 to 8096, but the http health check still probes port 8080, so the app listens on 8096 while checks get connection refused on 8080.
  - [85d5e2f4ed5398/log/95] "listening on [::]:8096"
  - [85d5e2f4ed5398/log/92] "Health check 'http' on port 8080 is in a 'warning' state."
- scout-S1-2 on 185d52dc02e018: faulty wrong_port (0.8): Release v22 changed PORT from 8080 to 8096, but the http health check still probes port 8080, so every web machine refuses connections on the checked port.
  - [185d52dc02e018/check/http] "critical: connect: connection refused"
  - [185d52dc02e018/log/97] "web v23: listening on [::]:8096"
- scout-S1-3 on 822d90a7491e48: faulty wrong_port (0.9): Release v22 changed PORT from 8080 to 8096, but the health check still probes port 8080, so the web process listens on 8096 while checks get connection refused on 8080.
  - [822d90a7491e48/env/PORT] "setting PORT=8096"
  - [822d90a7491e48/log/96] "listening on [::]:8096"
- scout-S1-3 on d8d2129c965968: faulty hung_process (0.5): api-ewr-02 stopped answering: health check times out awaiting headers with nothing logged after the failure mark, indicating a hung process.
  - [d8d2129c965968/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [d8d2129c965968/log/99] "Health check 'http' on port 8080 has failed."
- scout-S2-1 on d8d2129c965968: faulty hung_process (0.5): The api process stopped answering HTTP after 12:41:21Z with nothing logged since the failure began, indicating a hung process rather than a dependency or config problem.
  - [d8d2129c965968/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [d8d2129c965968/log/99] "Health check 'http' on port 8080 has failed. Your app is not responding properly."
- scout-S2-1 on 8e64d9b7193778: faulty hung_process (0.5): Same signature: process stopped responding to HTTP health checks after 12:41:13Z with no log output after the failure mark.
  - [8e64d9b7193778/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [8e64d9b7193778/log/99] "Health check 'http' on port 8080 has failed. Your app is not responding properly."
- scout-S2-1 on 857274db4554d8: faulty hung_process (0.5): Same signature: process stopped responding to HTTP health checks after 12:41:16Z with no log output after the failure mark.
  - [857274db4554d8/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
- scout-S2-2 on 8e64d9b7193778: faulty hung_process (0.6): The api process stopped answering after a machine exec at 12:41:10Z; health checks time out awaiting headers with nothing logged since the failure began, indicating a hung process rather than a dependency or release problem.
  - [8e64d9b7193778/log/98] "machine exec: running command"
  - [8e64d9b7193778/log/99] "Health check 'http' on port 8080 has failed. Your app is not responding properly."
- scout-S2-2 on d8d2129c965968: faulty hung_process (0.5): Same pattern: process stopped responding after a machine exec at 12:41:10Z, health checks time out awaiting headers with no logs after the failure mark.
  - [d8d2129c965968/log/98] "machine exec: running command"
  - [d8d2129c965968/log/99] "Health check 'http' on port 8080 has failed. Your app is not responding properly."
- scout-S2-3 on 857274db4554d8: faulty hung_process (0.6): The api process stopped responding after 12:40:25Z (no logs since, health check times out awaiting headers) while its partner upstream is healthy, so the process itself is hung.
  - [857274db4554d8/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [857274db4554d8/log/96] "api v32: gc: collected 35758 objects in 25 ms"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: Release v22 of web changed PORT from 8080 to 8096 but the http health check still probes 8080, so all 70 web machines refuse connections on the checked port; the 3 failing api machines are hung processes that stopped answering after a machine exec, unrelated to the web port change.
- evidence [822d90a7491e48/env/PORT] "setting PORT=8096"
- evidence [822d90a7491e48/log/96] "listening on [::]:8096"
- evidence [822d90a7491e48/log/97] "Health check 'http' on port 8080 has failed."
- evidence [8e64d9b7193778/log/98] "machine exec: running command"
- plan: rollback_release on S1 to v21
- plan: restart_machine on S2
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| restart_machine | d8d2129c965968 | yes | no | 34 | verified: started; http passing (ok) |
| restart_machine | 8e64d9b7193778 | yes | no | 35 | verified: started; http passing (ok) |
| restart_machine | 857274db4554d8 | yes | no | 35 | verified: started; http passing (ok) |
| rollback_release to v21 | 85d5e2f4ed5398 | yes | no | 26 | verified: started; http passing (ok) |
| rollback_release to v21 | 185d52dc02e018 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v21 | 822d90a7491e48 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v21 | 83e407f7947258 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v21 | 867e32be110d18 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v21 | 841145a27352e8 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v21 | 897335c6245d98 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v21 | 8d0edecede0258 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v21 | 8e5e39b79de108 | yes | no | 28 | verified: started; http passing (ok) |

... and 67 more (67 verified)

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 73, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 49 LLM calls, 220,861 tokens, 243 s
