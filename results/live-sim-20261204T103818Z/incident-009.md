# Incident 9: hung_process on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- hung_process on api: 3 api machine(s): service process frozen (SIGSTOP); expected: restart_machine
- red herring: harmless release api v13: HTTP_KEEPALIVE_S=75

## Alert

Alert 10:40:24Z, app swarm-lab-REDACTED: health checks failing: web 37 of 900 machines failing (ewr 7, fra 9, iad 12, ord 9); api 3 of 80 machines failing (ord 3); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 7, fra 9, iad 12, ord 9, release v17: started; http critical (503 Service Unavailable | upstream unavailable) [37 machine(s)]
- S2: api in ord 3, release v13: started; http critical (Get "http://[fdaa:0:1::b]:8080/health": context deadline exceeded (Cli) [3 machine(s)]
- S3: web in ewr 218, fra 216, iad 213, ord 216, release v17: healthy [863 machine(s)]
- S4: api in ewr 20, fra 20, iad 20, ord 17, release v13: healthy [77 machine(s)]
- S5: web in ewr 5, fra 4, iad 5, ord 4, release v17: stopped on purpose (standby) [18 machine(s)]
- S6: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 0000000000005b: symptom dependency_down (0.7): Web machine's upstream api call times out because the api dependency (api-ord-11) is unhealthy, so web returns 503 upstream unavailable.
  - [0000000000005b/log/99] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
  - [0000000000005b/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-1 on 0000000000000b: faulty hung_process (0.5): api-ord-11's health endpoint times out (context deadline exceeded) despite listening on 8080, indicating the process is hung and not serving requests.
  - [0000000000000b/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [0000000000000b/log/33] "listening on [::]:8080, upstream http://partner.process.swarm-lab-REDACTED.internal:8080"
- scout-S1-2 on 0000000000007f: symptom dependency_down (0.7): Web returns 503 because its upstream api times out; the api machines in ord are failing.
  - [0000000000007f/log/99] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
  - [0000000000007f/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-2 on 0000000000000b: faulty hung_process (0.5): api-ord-11 accepts connections but its health endpoint times out (context deadline exceeded), so it hangs and its web callers get 503.
  - [0000000000000b/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [0000000000000b/log/33] "listening on [::]:8080, upstream http://partner.process.swarm-lab-REDACTED.internal:8080"
- scout-S1-3 on 000000000000a7: symptom dependency_down (0.6): Web v17 times out calling the api upstream, which is failing in ord (api-ord-11 etc.) due to its own health check timeout.
  - [000000000000a7/log/99] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
  - [000000000000a7/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-3 on 0000000000000b: faulty hung_process (0.4): api-ord-11's own health check times out (context deadline exceeded) even though its partner upstream is healthy, indicating the api process itself is hung/unresponsive.
  - [0000000000000b/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [0000000000000b/log/33] "listening on [::]:8080, upstream http://partner.process.swarm-lab-REDACTED.internal:8080"
- scout-S2-1 on 0000000000000b: faulty hung_process (0.4): The api process on this machine starts and listens on 8080 but never answers the health check, timing out on every probe while its logs show no crash or OOM.
  - [0000000000000b/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [0000000000000b/log/33] "api v13: listening on [::]:8080, upstream http://partner.process.swarm-lab-REDACTED.internal:8080"
- scout-S2-1 on 00000000000027: faulty hung_process (0.3): Same signature: process listens on 8080 but health checks time out with no crash or OOM in the logs.
  - [00000000000027/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [00000000000027/log/38] "api v13: listening on [::]:8080, upstream http://partner.process.swarm-lab-REDACTED.internal:8080"
- scout-S2-1 on 0000000000004e: faulty hung_process (0.3): Same signature: process listens on 8080 but health checks time out with no crash or OOM in the logs.
  - [0000000000004e/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [0000000000004e/env/PORT] "setting PORT=8080"
- scout-S2-2 on 00000000000027: faulty hung_process (0.4): After the v13 release the api process starts and listens on 8080 but never answers /health, so the health check times out; the machine itself is hung, not a downstream failure.
  - [00000000000027/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [00000000000027/log/38] "api v13: listening on [::]:8080"
- scout-S2-2 on 0000000000000b: faulty hung_process (0.4): Same signature: v13 process listens on 8080 but /health times out, so the machine is hung.
  - [0000000000000b/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [0000000000000b/log/33] "api v13: listening on [::]:8080"
- scout-S2-2 on 0000000000004e: faulty hung_process (0.4): Same signature: v13 process listens on 8080 but /health times out, so the machine is hung.
  - [0000000000004e/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
- scout-S2-3 on 0000000000004e: symptom dependency_down (0.6): The api process is up and listening on 8080, but its health check times out because the partner upstream it calls is unreachable (Name does not resolve), so /health never returns in time.
  - [0000000000004e/log/40] "api v13: listening on [::]:8080, upstream http://partner.process.swarm-lab-REDACTED.internal:8080"
  - [0000000000004e/log/18] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
- scout-S2-3 on 0000000000000b: symptom dependency_down (0.5): Same as 0000000000004e: listening on 8080 but health check times out because the partner upstream does not resolve.
  - [0000000000000b/log/33] "api v13: listening on [::]:8080, upstream http://partner.process.swarm-lab-REDACTED.internal:8080"
  - [0000000000000b/log/11] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: The 3 failing api machines in ord (api-ord-11, api-ord-71, etc.) are hung on release v13: they start and listen on 8080 but never answer /health, timing out on every probe, while the other 77 api machines on the same v13 are healthy. The web 503s are only a downstream symptom of these hung api machines, so restarting the hung api machines (not rolling back, since v13 is healthy elsewhere) is the fix.
- evidence [0000000000000b/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
- evidence [0000000000000b/log/33] "api v13: listening on [::]:8080"
- evidence [0000000000005b/log/99] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
- plan: restart_machine on S2
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| restart_machine | 0000000000000b | yes | no | 0 | verified: started; http passing (ok) |
| restart_machine | 00000000000027 | yes | no | 0 | verified: started; http passing (ok) |
| restart_machine | 0000000000004e | yes | no | 0 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 40, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 57 LLM calls, 265,274 tokens, 22 s
