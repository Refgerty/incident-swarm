# Incident 109: bad_release/bad_upstream on api + hung_process on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/bad_upstream on api: api v14 (full rollout, 80 machines): upstream changed to http://partners.process.swarm-lab-REDACTED.internal:8080, where nothing answers; then LOG_FORMAT=logfmt, FEATURE_SEARCH_V2=on on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v6, v7, v8, v11, v12, v13
- hung_process on web: 3 web machine(s): service process frozen (SIGSTOP); expected: restart_machine
- red herring: harmless release web v22: FEATURE_NEW_CHECKOUT=on

## Alert

Alert 10:31:36Z, app swarm-lab-REDACTED: health checks failing: web 900 of 900 machines failing (ewr 225, fra 225, iad 225, ord 225); api 80 of 80 machines failing (ewr 20, fra 20, iad 20, ord 20); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 223, fra 224, iad 225, ord 225, release v22: started; http critical (503 Service Unavailable | upstream unavailable) [897 machine(s)]
- S2: api in ewr 20, fra 20, iad 20, ord 20, release v15: started; http critical (503 Service Unavailable | partner unavailable) [80 machine(s)]
- S3: web in ewr 2, fra 1, release v22: started; http critical (Get "http://[fdaa:0:1::122]:8080/health": context deadline exceeded (C) [3 machine(s)]
- S4: web in ewr 5, fra 4, iad 5, ord 4, release v22: stopped on purpose (standby) [18 machine(s)]
- S5: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]
- R2.S1: web in ewr 2, fra 1, release v22: started; http critical (Get "http://[fdaa:0:1::122]:8080/health": context deadline exceeded (C) [3 machine(s)]
- R2.S2: web in ewr 223, fra 224, iad 225, ord 225, release v22: healthy [897 machine(s)]
- R2.S3: api in ewr 20, fra 20, iad 20, ord 20, release v13: healthy [80 machine(s)]
- R2.S4: web in ewr 5, fra 4, iad 5, ord 4, release v22: stopped on purpose (standby) [18 machine(s)]
- R2.S5: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 00000000000052: symptom dependency_down (0.9): Web machine's upstream api returns HTTP 503 because the api group's UPSTREAM was changed to the unresolvable host partners.process.swarm-lab-REDACTED.internal in release v14.
  - [00000000000052/log/62] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
  - [00000000000002/log/44] "partner API unreachable at http://partners.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
- scout-S1-1 on 00000000000002: faulty bad_release (0.9): Release v14 changed the api UPSTREAM to the wrong hostname partners.process... (should be partner.process...), so api cannot resolve the partner and returns 503.
  - [00000000000002/log/44] "partner API unreachable at http://partners.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
  - [release/api/v14] "UPSTREAM: http://partner.process.swarm-lab-REDACTED.internal:8080 -> http://partners.process.swarm-lab-REDACTED.internal:8080"
- scout-S1-2 on 00000000000053: symptom dependency_down (0.8): Web v22 fails only because its upstream api returns 503, which in turn cannot resolve the partner hostname 'partners.process...' set by api release v14.
  - [00000000000053/log/59] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
  - [00000000000053/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-2 on 00000000000002: faulty bad_release (0.9): api release v14 changed UPSTREAM to the non-resolving host 'partners.process.swarm-lab-REDACTED.internal', so every api machine fails to reach the partner and returns 503.
  - [00000000000002/log/44] "partner API unreachable at http://partners.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
  - [00000000000002/env/UPSTREAM] "UPSTREAM=http://partners.process.swarm-lab-REDACTED.internal:8080"
- scout-S2-1 on 00000000000002: faulty bad_release (0.9): Release v14 changed UPSTREAM to the misspelled host 'partners.process...' which does not resolve, so the api cannot reach the partner and returns 503.
  - [release/api/v14] "UPSTREAM: http://partner.process.swarm-lab-REDACTED.internal:8080 -> http://partners.process.swarm-lab-REDACTED.internal:8080"
  - [00000000000002/log/44] "partner API unreachable at http://partners.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
- scout-S2-2 on 00000000000003: faulty bad_release (0.9): Release v14 changed UPSTREAM to the misspelled host 'partners.process...' which does not resolve, so the api cannot reach the partner and returns 503.
  - [release/api/v14] "UPSTREAM: http://partner.process.swarm-lab-REDACTED.internal:8080 -> http://partners.process.swarm-lab-REDACTED.internal:8080"
  - [00000000000003/log/41] "partner API unreachable at http://partners.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
- scout-S3-1 on 00000000000122: symptom dependency_down (0.6): Web's health check times out because its upstream api is failing (api returns 503 partner unavailable), which traces to the api release v14 changing UPSTREAM to the unresolvable host partners.process.swarm-lab-REDACTED.internal.
  - [00000000000122/check/http] "context deadline exceeded"
  - [00000000000122/log/41] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: [Errno 111] Connection refused"
- scout-S3-1 on 00000000000002: faulty bad_release (0.8): Api release v14 changed UPSTREAM to partners.process.swarm-lab-REDACTED.internal which does not resolve, so every api machine returns 503 partner unavailable and web health checks fail.
  - [00000000000002/log/44] "partner API unreachable at http://partners.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
  - [00000000000002/check/http] "503 Service Unavailable | partner unavailable"
- scout-S3-2 on 000000000001aa: symptom dependency_down (0.8): Web health check times out because its upstream api machines return 503 (partner unavailable), which stems from api v14/v15 pointing UPSTREAM at the unresolvable host 'partners.process...' instead of 'partner.process...'.
  - [000000000001aa/check/http] "context deadline exceeded"
  - [000000000001aa/log/65] "listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S3-2 on 00000000000002: faulty bad_release (0.8): api v14/v15 release set UPSTREAM to the misspelled host 'partners.process.swarm-lab-REDACTED.internal' which does not resolve, so api returns 503 partner unavailable and web health checks time out.
  - [00000000000002/log/44] "partner API unreachable at http://partners.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
  - [00000000000002/env/UPSTREAM] "UPSTREAM=http://partners.process.swarm-lab-REDACTED.internal:8080"
- scout-S1-1 on 00000000000122: faulty hung_process (0.5): The web process on v22 starts and listens on 8080 but never answers /health, so the HTTP health check times out; the same hang affects the other two machines of this signature.
  - [00000000000122/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [00000000000122/log/60] "web v22: listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S1-1 on 000000000001aa: faulty hung_process (0.5): Same signature: v22 listens on 8080 but the health check times out, indicating the process hangs after startup.
  - [000000000001aa/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [000000000001aa/log/65] "web v22: listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S1-1 on 000000000002cc: faulty hung_process (0.5): Same signature: v22 listens on 8080 but the health check times out, indicating the process hangs after startup.
  - [000000000002cc/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [000000000002cc/log/56] "web v22: listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
- scout-S1-2 on 000000000001aa: symptom dependency_down (0.4): Web v22 starts and listens on 8080, but its health check times out because the api upstream it calls is unreachable from this machine (earlier logs show 'Connection refused'/'Name does not resolve' to api.process.swarm-lab-REDACTED.internal), while the api group itself reports healthy.
  - [000000000001aa/log/65] "web v22: listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
  - [000000000001aa/log/35] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: [Errno 111] Connection refused"
- scout-S1-2 on 00000000000122: symptom dependency_down (0.4): Same as 000000000001aa: v22 listens on 8080 but health check times out because the api upstream is unreachable from this machine, while the api group is healthy.
  - [00000000000122/log/60] "web v22: listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
  - [00000000000122/log/41] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: [Errno 111] Connection refused"
- scout-S1-3 on 000000000002cc: faulty hung_process (0.4): The web process on v22 started and logged listening on port 8080, but its HTTP health endpoint never responds (context deadline exceeded), indicating a hung/unresponsive process rather than a dependency failure since api and partner are healthy.
  - [000000000002cc/check/http] "context deadline exceeded (Client.Timeout exceeded while awaiting headers)"
  - [000000000002cc/log/56] "web v22: listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"

Claims sent back by the evidence check: 1

## Lead

Diagnosis: api release v14 changed UPSTREAM from partner.process.swarm-lab-REDACTED.internal to the misspelled, unresolvable partners.process.swarm-lab-REDACTED.internal, so every api machine returns 503 partner unavailable; web machines fail only because their upstream api is down. Partner machines are healthy, so the fix is to roll the api group back to the last release before v14. Round 2: The three remaining S1 web machines run the same release v22 with the same settings as 897 healthy web machines, so v22 is not the cause; their process starts and listens on 8080 but never answers /health, i.e. a hung process on those specific machines. The earlier upstream 'Connection refused'/'Name does not resolve' lines are history from before the api fix, and the api group is now healthy.
- evidence [00000000000002/log/44] "partner API unreachable at http://partners.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does"
- evidence [release/api/v14] "UPSTREAM: http://partner.process.swarm-lab-REDACTED.internal:8080 -> http://partners.process.swarm-lab-REDACTED"
- evidence [00000000000002/env/UPSTREAM] "UPSTREAM=http://partners.process.swarm-lab-REDACTED.internal:8080"
- evidence [00000000000053/log/59] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
- plan: rollback_release on S2 to v13
- plan: restart_machine on R2.S1
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v13 | 00000000000002 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v13 | 00000000000003 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v13 | 00000000000005 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v13 | 00000000000006 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v13 | 00000000000007 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v13 | 00000000000008 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v13 | 00000000000009 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v13 | 0000000000000a | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v13 | 0000000000000b | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v13 | 0000000000000c | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v13 | 0000000000000d | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v13 | 0000000000000e | yes | no | 0 | verified: started; http passing (ok) |

... and 71 more (71 verified)

## Outcome

- status: **resolved_auto** after 2 round(s); unhealthy machines before 980, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 11 agents, 75 LLM calls, 356,916 tokens, 36 s
