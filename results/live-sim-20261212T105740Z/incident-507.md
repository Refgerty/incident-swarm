# Incident 507: bad_release/missing_setting on web + wedged_process on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/missing_setting on web: web v21 (partial rollout, 21 machines): new code requires FRAUD_SCORE_URL, which is not set; then FEATURE_NEW_CHECKOUT=on, LOG_FORMAT=json on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v6, v7, v8, v9, v12, v13, v16, v17, v20
- wedged_process on web: 2 web machine(s): worker pool wedged until a restart; expected: restart_machine
- red herring: harmless release api v15: LOG_FORMAT=logfmt

## Alert

Alert 11:00:20Z, app swarm-lab-REDACTED: health checks failing: web 23 of 70 machines failing (ewr 7, iad 5, ord 11); api 0 of 12 machines failing; partner 0 of 2 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 6, iad 5, ord 10, release v22: stopped; http warning (the machine hasn't started) [21 machine(s)]
- S2: web in ewr 1, ord 1, release v20: started; http critical (500 Internal Server Error | worker pool exhausted: 0 of 8 workers free) [2 machine(s)]
- S3: web in ewr 16, iad 19, ord 12, release v20: healthy [47 machine(s)]
- S4: api in ewr 4, iad 4, ord 4, release v15: healthy [12 machine(s)]
- S5: web in ewr 2, iad 2, ord 2, release v20: stopped on purpose (standby) [6 machine(s)]
- S6: partner in iad 2, release v1, partner-owned: healthy [2 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 00000000000011: faulty missing_setting (0.9): Release v21 added FRAUD_SCORE_URL to REQUIRED_SETTINGS but the setting is not set, so the process refuses to start and the machine stays stopped.
  - [00000000000011/log/73] "FATAL: required setting FRAUD_SCORE_URL is not set; refusing to start"
  - [00000000000011/env/REQUIRED_SETTINGS] "REQUIRED_SETTINGS=SESSION_KEY_REF,UPSTREAM,FRAUD_SCORE_URL"
- scout-S1-2 on 00000000000012: faulty missing_setting (0.9): Release v21 added FRAUD_SCORE_URL to REQUIRED_SETTINGS but never set it, so the web process refuses to start and the machine stays stopped.
  - [00000000000012/log/43] "FATAL: required setting FRAUD_SCORE_URL is not set; refusing to start"
  - [release/web/v21] "REQUIRED_SETTINGS: SESSION_KEY_REF,UPSTREAM -> SESSION_KEY_REF,UPSTREAM,FRAUD_SCORE_URL"
- scout-S1-3 on 00000000000014: faulty missing_setting (0.9): Release v21 added FRAUD_SCORE_URL to REQUIRED_SETTINGS but the setting is not set on the machine, so web refuses to start and stays stopped.
  - [00000000000014/log/40] "FATAL: required setting FRAUD_SCORE_URL is not set; refusing to start"
  - [00000000000014/env/REQUIRED_SETTINGS] "REQUIRED_SETTINGS=SESSION_KEY_REF,UPSTREAM,FRAUD_SCORE_URL"
- scout-S2-1 on 0000000000001a: faulty wedged_process (0.6): On release v20 the web process's worker pool is fully used up (0 of 8 workers free, 212 requests waiting), so it answers health checks with 500 while the api upstream and partner are healthy.
  - [0000000000001a/log/74] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [0000000000001a/check/http] "worker pool exhausted: 0 of 8 workers free"
- scout-S2-1 on 00000000000030: faulty wedged_process (0.6): Same v20 worker-pool exhaustion: all 8 workers busy with 212 requests queued, health check returns 500 while upstreams are healthy.
  - [00000000000030/log/72] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [00000000000030/check/http] "worker pool exhausted: 0 of 8 workers free"
- scout-S2-2 on 00000000000030: faulty wedged_process (0.6): Release v20 left the web process running but its worker pool is exhausted (0 of 8 workers free, 212 requests waiting), so it answers health checks with 500 errors.
  - [00000000000030/log/72] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [00000000000030/check/http] "worker pool exhausted: 0 of 8 workers free"
- scout-S2-2 on 0000000000001a: faulty wedged_process (0.6): Same v20 release left its worker pool exhausted (0 of 8 workers free, 212 requests waiting), returning 500s to health checks.
  - [0000000000001a/log/74] "request queue full: 0 of 8 workers free, 212 requests waiting"
- scout-S2-3 on 0000000000001a: faulty wedged_process (0.6): After the v20 release the web process still answers but all 8 workers are stuck and the request queue is full (212 waiting), so its health check returns 500 worker pool exhausted.
  - [0000000000001a/log/74] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [0000000000001a/check/http] "worker pool exhausted: 0 of 8 workers free"
- scout-S2-3 on 00000000000030: faulty wedged_process (0.6): Same v20 symptom: the process answers but its worker pool is exhausted with a full request queue, failing the health check.
  - [00000000000030/log/72] "request queue full: 0 of 8 workers free, 212 requests waiting"
  - [00000000000030/check/http] "worker pool exhausted: 0 of 8 workers free"

Claims sent back by the evidence check: 2

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: Release v21 added FRAUD_SCORE_URL to REQUIRED_SETTINGS on 21 web machines but never set that variable, so those machines cannot start (stopped, http warning); v22 kept the bad change, so the last good release is v20. The two S2 machines on v20 are wedged processes (http 500) on the same release as h
- evidence [00000000000011/log/73] "11:00:20 ERROR web v21: FATAL: required setting FRAUD_SCORE_URL is not set; refusing to start"
- evidence [00000000000011/env/REQUIRED_SETTINGS] "setting REQUIRED_SETTINGS=SESSION_KEY_REF,UPSTREAM,FRAUD_SCORE_URL"
- evidence [release/web/v21] "2026-12-12T11:00:20Z web v21 deployed to 21 machine(s): REQUIRED_SETTINGS: SESSION_KEY_REF,UPSTREAM -> SESSION_KEY_REF,U"
- evidence [00000000000012/log/43] "11:00:20 ERROR web v21: FATAL: required setting FRAUD_SCORE_URL is not set; refusing to start"
- plan: rollback_release on S1 to v20
- plan: restart_machine on S2
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v20 | 00000000000011 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v20 | 00000000000012 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v20 | 00000000000014 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v20 | 00000000000019 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v20 | 0000000000001c | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v20 | 0000000000001e | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v20 | 00000000000020 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v20 | 00000000000022 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v20 | 00000000000024 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v20 | 00000000000026 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v20 | 00000000000027 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v20 | 00000000000028 | yes | no | 0 | verified: started; http passing (ok) |

... and 11 more (11 verified)

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 23, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 49 LLM calls, 234,260 tokens, 19 s
