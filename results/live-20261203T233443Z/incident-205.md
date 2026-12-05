# Incident 205: bad_release/oom on web + bad_release/bad_upstream on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/oom on web: web v21 (full rollout, 2 machines): cache of 384 MB on a 256 MB machine; then OTEL_SAMPLE_RATE=0.25 on top, which kept the fault; expected: rollback_release to one of v1, v3, v5, v6, v7, v8, v9, v10, v11, v14, v15, v16, v17, v20
- bad_release/bad_upstream on api: api v24 (full rollout, 1 machines): upstream changed to http://partners.process.swarm-lab-REDACTED.internal:8080, where nothing answers; then FEATURE_NEW_CHECKOUT=on on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v4, v5, v6, v9, v10, v12, v15, v16, v17, v20, v21, v22, v23
- red herring: harmless release api v23: LOG_FORMAT=json, FEATURE_SEARCH_V2=on

## Alert

Alert 10:32:07Z, app swarm-lab-REDACTED: health checks failing: web 1 of 1 machines failing (iad 1); api 1 of 1 machines failing (iad 1); partner 0 of 1 machines failing. Find the cause and fix it.

## Signatures

- S1: api in iad 1, release v25: started; http critical (connect: connection refused) [1 machine(s)]
- S2: web in iad 1, release v22: stopped; http warning (the machine hasn't started); last exit oom_killed [1 machine(s)]
- S3: partner in iad 1, release v1, partner-owned: healthy [1 machine(s)]
- S4: web in iad 1, release v22: stopped on purpose (standby) [1 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 8d97914fe1e758: faulty bad_release (0.8): Release v24 changed UPSTREAM to the misspelled host 'partners.process...' (correct is 'partner.process...'), so the api cannot resolve the partner and never binds/serves, failing its http health check.
  - [8d97914fe1e758/log/60] "partner API unreachable at http://partners.process.swarm-lab-REDACTED.internal:8080: [Errno -5] Name has no usable address"
  - [8d97914fe1e758/env/UPSTREAM] "UPSTREAM=http://partners.process.swarm-lab-REDACTED.internal:8080"
- scout-S1-2 on 8d97914fe1e758: faulty bad_release (0.9): Release v24 changed UPSTREAM to the non-existent host 'partners.process...' (the partner is 'partner.process...'), so the api cannot resolve the partner and its http check gets connection refused.
  - [release/api/v24] "UPSTREAM: http://partner.process.swarm-lab-REDACTED.internal:8080 -> http://partners.process.swarm-lab-REDACTED.internal:808"
  - [8d97914fe1e758/log/60] "partner API unreachable at http://partners.process.swarm-lab-REDACTED.internal:8080: [Errno -5] Name has no usable address"
- scout-S1-3 on 8d97914fe1e758: faulty bad_release (0.9): Release v24 changed UPSTREAM to the wrong hostname 'partners.process...' (should be 'partner.process...'), so the api cannot resolve the partner and its health check fails with connection refused.
  - [release/api/v24] "UPSTREAM: http://partner.process.swarm-lab-REDACTED.internal:8080 -> http://partners.process.swarm-lab-REDACTED.internal:808"
  - [8d97914fe1e758/env/UPSTREAM] "UPSTREAM=http://partners.process.swarm-lab-REDACTED.internal:8080"
- scout-S2-1 on 8e661ea7e939d8: faulty oom (0.9): Release v21 raised CACHE_MB from 16 to 384 on a 256 MB machine, so warming the cache exceeds memory and the process is OOM-killed on every start until the restart limit is hit.
  - [8e661ea7e939d8/log/63] "warming cache: 384 MB, entries expire after 300 s"
  - [8e661ea7e939d8/log/65] "Out of memory: Killed process 595 (python3)"
- scout-S2-2 on 8e661ea7e939d8: faulty oom (0.9): Release v21 raised CACHE_MB from 16 to 384 on a 256 MB machine, so the cache warm-up exceeds memory and the process is OOM-killed on every start until it hits the max restart count.
  - [8e661ea7e939d8/log/63] "warming cache: 384 MB, entries expire after 300 s"
  - [8e661ea7e939d8/log/65] "Out of memory: Killed process 595 (python3)"
- scout-S2-3 on 8e661ea7e939d8: faulty oom (0.9): Release v21 raised CACHE_MB from 16 to 384 on a 256 MB machine, so warming the cache exceeds memory and the process is OOM-killed on every start until it hits the max restart count.
  - [8e661ea7e939d8/log/63] "warming cache: 384 MB, entries expire after 300 s"
  - [8e661ea7e939d8/log/65] "Out of memory: Killed process 595 (python3)"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: Two independent release regressions: api release v24 changed UPSTREAM to the misspelled host 'partners.process...' so the api can't resolve the partner and fails its http check; web release v21 raised CACHE_MB to 384 on a 256 MB machine, causing OOM kills on every start. The partner is healthy, so it is not the cause.
- evidence [release/api/v24] "UPSTREAM: http://partner.process.swarm-lab-REDACTED.internal:8080 -> http://partners.process.swarm-lab"
- evidence [8d97914fe1e758/log/60] "partner API unreachable at http://partners.process.swarm-lab-REDACTED.internal:8080: [Errno -5] Name h"
- evidence [8e661ea7e939d8/log/63] "warming cache: 384 MB, entries expire after 300 s"
- evidence [8e661ea7e939d8/log/65] "Out of memory: Killed process 595 (python3)"
- plan: rollback_release on S1 to v23
- plan: rollback_release on S2 to v20
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v23 | 8d97914fe1e758 | no | no | 2 | failed to run: POST /apps/swarm-lab-REDACTED/machines/8d97914fe1e758/start: HTTP 412 failed_ |

## Outcome

- status: **escalated**; unhealthy machines before 2, after the soak 1
- grade: outcome WRONG, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 40 LLM calls, 161,425 tokens, 171 s
- note: rollout stopped at the api canary: rollback_release to v23 on 8d97914fe1e758: failed to run: POST /apps/swarm-lab-REDACTED/machines/8d97914fe1e758/start: HTTP 412 failed_precondition: machine getting replaced, refusing to start. Retry the start request after the replacement finishes; 2 action(s) not run
