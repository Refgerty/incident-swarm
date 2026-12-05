# Incident 304: bad_release/bad_upstream on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/bad_upstream on api: api v11 (full rollout, 12 machines): upstream changed to http://partner.process.swarm-lab-REDACTED.internal:8443, where nothing answers; then RATE_LIMIT_RPS=500, FEATURE_NEW_CHECKOUT=off on top, which kept the fault; expected: rollback_release to one of v1, v4, v5, v6, v7, v10
- red herring: harmless release web v7: FEATURE_NEW_CHECKOUT=off, FEATURE_SEARCH_V2=on

## Alert

Alert 10:58:56Z, app swarm-lab-REDACTED: health checks failing: web 70 of 70 machines failing (ewr 23, iad 24, ord 23); api 12 of 12 machines failing (ewr 4, iad 4, ord 4); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 23, iad 23, ord 22, release v7: started; http critical (503 Service Unavailable | upstream unavailable) [68 machine(s)]
- S2: api in ewr 3, iad 3, ord 2, release v12: started; http critical (connect: connection refused) [8 machine(s)]
- S3: api in ewr 1, iad 1, ord 2, release v12: started; http critical (503 Service Unavailable | partner unavailable) [4 machine(s)]
- S4: web in iad 1, ord 1, release v7: started; http critical (context deadline exceeded (Client.Timeout exceeded while awaiting head) [2 machine(s)]
- S5: web in ewr 2, iad 2, ord 2, release v7: stopped on purpose (standby) [6 machine(s)]
- S6: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 185d52dc02e018: symptom dependency_down (0.8): The web machine's health check fails only because its upstream api returns HTTP 503, which in turn cannot reach the partner service.
  - [185d52dc02e018/log/92] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
  - [185d52dc02e018/log/93] "Health check 'http' on port 8080 has failed."
- scout-S1-1 on 8d5220be023d58: faulty wrong_port (0.8): Release v11 changed the api's partner UPSTREAM port from 8080 to 8443, but the partner service listens on 8080, so every api machine gets connection refused from the partner.
  - [8d5220be023d58/log/60] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8443: [Errno 111] Connection refused"
  - [8d5220be023d58/env/UPSTREAM] "UPSTREAM=http://partner.process.swarm-lab-REDACTED.internal:8443"
- scout-S1-2 on 85d5e2f4ed5398: symptom dependency_down (0.9): Web machine is healthy itself but its upstream api returns HTTP 503, so its http health check fails.
  - [85d5e2f4ed5398/log/94] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
  - [85d5e2f4ed5398/log/91] "Health check 'http' on port 8080 is now passing."
- scout-S1-2 on 8d5220be023d58: faulty bad_release (0.8): Release v11 changed the api UPSTREAM port from 8080 to 8443, but the partner service listens on 8080, so api gets connection refused and returns 503 to web.
  - [8d5220be023d58/log/60] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8443: [Errno 111] Connection refused"
  - [8d5220be023d58/env/UPSTREAM] "UPSTREAM=http://partner.process.swarm-lab-REDACTED.internal:8443"
- scout-S2-1 on 8d5220be023d58: faulty wrong_port (0.8): Release v11 changed UPSTREAM to port 8443, but the partner service listens on 8080, so every api call to the partner is refused.
  - [8d5220be023d58/log/60] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8443: [Errno 111] Connection refused"
  - [8d5220be023d58/env/UPSTREAM] "UPSTREAM=http://partner.process.swarm-lab-REDACTED.internal:8443"
- scout-S2-2 on 872290f02ed068: faulty wrong_port (0.8): Release v11 changed UPSTREAM to port 8443, but the partner service listens on 8080, so every api call to the partner is refused.
  - [872290f02ed068/log/60] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8443: [Errno 111] Connection refused"
  - [872290f02ed068/env/UPSTREAM] "UPSTREAM=http://partner.process.swarm-lab-REDACTED.internal:8443"
- scout-S3-1 on d8d2129c965968: symptom dependency_down (0.6): The api machine's health check fails only because its UPSTREAM partner endpoint at port 8443 refuses connections; the api itself is running normally.
  - [d8d2129c965968/log/60] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8443: [Errno 111] Connection refused"
  - [d8d2129c965968/check/http] "503 Service Unavailable | partner unavailable"
- scout-S3-1 on 8e64d9b7193778: symptom dependency_down (0.6): Same as d8d2129c965968: api fails only because the partner endpoint on port 8443 refuses connections.
  - [8e64d9b7193778/log/59] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8443: [Errno 111] Connection refused"
- scout-S3-2 on 8e64d9b7193778: symptom dependency_down (0.6): The api machine's health check fails only because its upstream partner endpoint at port 8443 refuses connections, while the partner machines themselves report passing checks.
  - [8e64d9b7193778/log/60] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8443: [Errno 111] Connection refused"
  - [8e64d9b7193778/check/http] "critical: 503 Service Unavailable | partner unavailable"
- scout-S4-1 on 83d1309c3010e8: symptom dependency_down (0.8): The web machine's upstream api returns timeouts and 503s, so its own http health check times out; the web process itself is healthy.
  - [83d1309c3010e8/log/95] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
  - [83d1309c3010e8/log/96] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
- scout-S4-1 on 83d3de1a74e528: faulty bad_release (0.8): Release v11 changed the api UPSTREAM to partner port 8443, which refuses connections, so every api machine fails and returns 503 to web.
  - [83d3de1a74e528/log/60] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8443: [Errno 111] Connection refused"
  - [83d3de1a74e528/env/UPSTREAM] "setting UPSTREAM=http://partner.process.swarm-lab-REDACTED.internal:8443"
- scout-S4-2 on 2862e49b330108: symptom dependency_down (0.8): Web machine's upstream api returns 503/times out because api v11 changed the partner UPSTREAM port to 8443, where the partner service refuses connections.
  - [2862e49b330108/log/94] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
  - [2862e49b330108/log/95] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: timed out"
- scout-S4-2 on 83d3de1a74e528: faulty bad_release (0.9): api release v11 changed UPSTREAM to partner port 8443, which the partner does not listen on, so every api machine gets connection refused to the partner and returns 503 to web.
  - [83d3de1a74e528/log/60] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8443: [Errno 111] Connection refused"
  - [83d3de1a74e528/env/UPSTREAM] "setting UPSTREAM=http://partner.process.swarm-lab-REDACTED.internal:8443"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: api release v11 changed UPSTREAM to partner port 8443, where the partner service does not listen (it listens on 8080), so every api machine gets connection refused and returns 503; web machines fail only because their upstream api is down. The fix is to roll the api machines back to v10, the last release before v11 introduced the bad port.
- evidence [8d5220be023d58/log/60] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8443: [Errno 111] Connec"
- evidence [8d5220be023d58/env/UPSTREAM] "UPSTREAM=http://partner.process.swarm-lab-REDACTED.internal:8443"
- evidence [185d52dc02e018/log/92] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
- plan: rollback_release on S2 to v10
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v10 | 8d5220be023d58 | yes | no | 26 | verified: started; http passing (ok) |
| rollback_release to v10 | 872290f02ed068 | yes | no | 30 | verified: started; http passing (ok) |
| rollback_release to v10 | 813e2db953dd28 | yes | no | 30 | verified: started; http passing (ok) |
| rollback_release to v10 | 83d3de1a74e528 | yes | no | 30 | verified: started; http passing (ok) |
| rollback_release to v10 | 857274db4554d8 | yes | no | 30 | verified: started; http passing (ok) |
| rollback_release to v10 | 8116136c90d578 | yes | no | 30 | verified: started; http passing (ok) |
| rollback_release to v10 | d8934d5a1e5968 | yes | no | 30 | verified: started; http passing (ok) |
| rollback_release to v10 | 80d0d9f640e7d8 | yes | no | 30 | verified: started; http passing (ok) |
| rollback_release to v10 | 8e64d9b7193778 | yes | no | 30 | verified: started; http passing (ok) |
| rollback_release to v10 | d8d2129c965968 | yes | no | 30 | verified: started; http passing (ok) |
| rollback_release to v10 | 8ed9e53c167de8 | yes | no | 30 | verified: started; http passing (ok) |
| rollback_release to v10 | d8d0496c6e3d28 | yes | no | 28 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 82, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 9 agents, 66 LLM calls, 318,176 tokens, 161 s
