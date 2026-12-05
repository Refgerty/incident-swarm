# Incident 303: bad_release/leak on web + bad_release/missing_setting on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/leak on web: web v4 (partial rollout, 68 machines): cache eviction switched off: memory grows until the OOM killer; then OTEL_SAMPLE_RATE=0.1 on top, which kept the fault; expected: rollback_release to one of v1, v2, v3
- bad_release/missing_setting on api: api v8 (partial rollout, 9 machines): renamed PARTNER_KEY_REF to PARTNER_KEY_URI; the code still reads PARTNER_KEY_REF; then OTEL_SAMPLE_RATE=0.25, LOG_FORMAT=json on top, which kept the fault; expected: rollback_release to one of v1, v4, v5, v6, v7
- red herring: harmless release api v7: OTEL_SAMPLE_RATE=0.25, RATE_LIMIT_RPS=200

## Alert

Alert 10:53:11Z, app swarm-lab-REDACTED: health checks failing: web 68 of 70 machines failing (ewr 23, iad 22, ord 23); api 9 of 12 machines failing (ewr 3, iad 3, ord 3); partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 23, iad 22, ord 21, release v5: stopped; http warning (the machine hasn't started); last exit oom_killed [66 machine(s)]
- S2: api in ewr 3, iad 3, ord 3, release v9: stopped; http warning (the machine hasn't started); last exit exit_code=78 [9 machine(s)]
- S3: web in ord 2, release v5: stopped; http warning (the machine hasn't started) [2 machine(s)]
- S4: web in ewr 2, iad 2, ord 2, release v3: stopped on purpose (standby) [6 machine(s)]
- S5: api in ewr 1, iad 1, ord 1, release v7: healthy [3 machine(s)]
- S6: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]
- S7: web in iad 2, release v3: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on d893431f0915d8: faulty bad_release (0.9): Release v4 set CACHE_TTL_S to 0, disabling cache eviction, so the request cache grows unbounded until the 256 MB machine is OOM-killed and hits its max restart count.
  - [d893431f0915d8/log/84] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
  - [d893431f0915d8/log/88] "memory pressure: request cache holds 96 MB and keeps growing"
- scout-S1-2 on 897335c6245d98: faulty bad_release (0.9): Release v4 set CACHE_TTL_S to 0, disabling cache eviction, so the request cache grows unbounded and the process is OOM-killed repeatedly until it hits max restarts.
  - [release/web/v4] "CACHE_TTL_S: 300 -> 0"
  - [897335c6245d98/log/83] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
- scout-S2-1 on d8d2129c965968: faulty missing_setting (0.9): Release v8 unset PARTNER_KEY_REF (renaming it to PARTNER_KEY_URI) while REQUIRED_SETTINGS still lists PARTNER_KEY_REF, so the api refuses to start with exit code 78.
  - [d8d2129c965968/log/68] "FATAL: required setting PARTNER_KEY_REF is not set; refusing to start"
  - [d8d2129c965968/log/70] "Main child exited normally with code: 78"
- scout-S2-2 on 813e2db953dd28: faulty missing_setting (0.9): Release v8 renamed PARTNER_KEY_REF to PARTNER_KEY_URI, but the app still requires PARTNER_KEY_REF, so it refuses to start with exit code 78.
  - [813e2db953dd28/log/90] "FATAL: required setting PARTNER_KEY_REF is not set; refusing to start"
  - [813e2db953dd28/env/REQUIRED_SETTINGS] "REQUIRED_SETTINGS=PAYMENTS_DSN,PARTNER_KEY_REF"
- scout-S3-1 on 826491a7744218: faulty oom (0.9): Release v4 set CACHE_TTL_S to 0, disabling cache eviction so the request cache grows unbounded until the 256 MB machine is OOM-killed and left stopped.
  - [826491a7744218/log/81] "warming cache: 16 MB, entries expire after 0 s (eviction disabled)"
  - [826491a7744218/log/85] "memory pressure: request cache holds 96 MB and keeps growing"
- scout-S3-2 on 2862562c061658: faulty oom (0.9): Release v4 set CACHE_TTL_S to 0 (eviction disabled), so the request cache grows unbounded and the 256 MB machine is OOM killed, leaving it stopped.
  - [2862562c061658/log/84] "memory pressure: request cache holds 48 MB and keeps growing"
  - [2862562c061658/log/85] "Out of memory: Killed process 595 (python3)"
- scout-S3-2 on 826491a7744218: faulty oom (0.8): Same v4 CACHE_TTL_S=0 change disables cache eviction, causing OOM kill and the machine staying stopped.
  - [826491a7744218/state] "stopped, release v5, memory 256 MB"
  - [826491a7744218/env/CACHE_TTL_S] "setting CACHE_TTL_S=0"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: Web machines on release v5 (which kept v4's CACHE_TTL_S=0) OOM-kill because cache eviction is disabled, and api machines on v9 (which kept v8's rename of PARTNER_KEY_REF to PARTNER_KEY_URI) refuse to start with exit 78 since REQUIRED_SETTINGS still lists PARTNER_KEY_REF. Roll web back to v3 and api back to v7, the last releases before the bad changes.
- evidence [release/web/v4] "CACHE_TTL_S: 300 -> 0"
- evidence [d893431f0915d8/log/89] "Out of memory: Killed process 595 (python3)"
- evidence [release/api/v8] "PARTNER_KEY_REF: vault://partner/api-key -> (unset)"
- evidence [d8d2129c965968/log/68] "FATAL: required setting PARTNER_KEY_REF is not set; refusing to start"
- plan: rollback_release on S1 to v3
- plan: rollback_release on S3 to v3
- plan: rollback_release on S2 to v7
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v7 | d8d2129c965968 | yes | no | 26 | verified: started; http passing (ok) |
| rollback_release to v7 | 813e2db953dd28 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v7 | 8d5220be023d58 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v7 | 8116136c90d578 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v7 | 857274db4554d8 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v7 | 8e64d9b7193778 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v7 | d8934d5a1e5968 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v7 | 80d0d9f640e7d8 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v7 | d8d0496c6e3d28 | yes | no | 28 | verified: started; http passing (ok) |
| rollback_release to v3 | d893431f0915d8 | yes | no | 26 | verified: started; http passing (ok) |
| rollback_release to v3 | 897335c6245d98 | yes | no | 26 | verified: started; http passing (ok) |
| rollback_release to v3 | 85e357a4951338 | yes | no | 26 | verified: started; http passing (ok) |

... and 65 more (65 verified)
- blocked: rollback_release to v3 on 826491a7744218: another action already targets it
- blocked: rollback_release to v3 on 2862562c061658: another action already targets it
- blocked: rollback_release to v3 on 897335c6245d98: another action already targets it
- blocked: rollback_release to v3 on 84137db2ed0d08: another action already targets it
- blocked: rollback_release to v3 on 89d52ec6160638: another action already targets it
- blocked: rollback_release to v3 on 84391dc2d46248: another action already targets it
- blocked: rollback_release to v3 on 85e357a4951338: another action already targets it
- blocked: rollback_release to v3 on 8750d4f09e7548: another action already targets it
- blocked: rollback_release to v3 on 8e2d92c7201478: another action already targets it
- blocked: rollback_release to v3 on 867e32be110d18: another action already targets it
- blocked: rollback_release to v3 on d893431f0915d8: another action already targets it
- blocked: rollback_release to v3 on 86217efee055e8: another action already targets it

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 77, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 34 LLM calls, 126,535 tokens, 224 s
