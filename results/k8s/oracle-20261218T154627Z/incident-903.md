# Incident 903: bad_release/oom on web + bad_release/port on api (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/oom on web: web v36 (partial rollout, 1 machines): cache of 640 MB on a 256 MB machine; then RATE_LIMIT_RPS=500, LOG_FORMAT=logfmt on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v5, v6, v8, v9, v10, v11, v12, v13, v14, v15, v16, v17, v18, v20, v21, v23, v24, v25, v26, v27, v28, v29, v30, v33, v34, v35
- bad_release/port on api: api v28 (partial rollout, 1 machines): listens on 8083, the health check probes 8080; then OTEL_SAMPLE_RATE=0.25, LOG_FORMAT=json on top, which kept the fault; expected: rollback_release to one of v1, v3, v5, v7, v8, v9, v10, v11, v12, v13, v15, v17, v19, v20, v21, v22, v23, v26, v27
- red herring: harmless release api v27: OTEL_SAMPLE_RATE=0.1

## Alert

Alert 15:53:51Z, app swarm-lab: health checks failing: web 2 of 2 machines failing (k3s 2); api 1 of 2 machines failing (k3s 1); partner 0 of 1 machines failing. Find the cause and fix it.

## Signatures

- S1: api in k3s 1, release v29: started; http critical (Readiness probe failed: Get "http://10.42.0.x:8080/health": dial tcp) [1 machine(s)]
- S2: web in k3s 1, release v35: started; http critical (Readiness probe failed: HTTP probe failed with statuscode: 503) [1 machine(s)]
- S3: web in k3s 1, release v37: stopped; http warning (the machine hasn't started); last exit oom_killed [1 machine(s)]
- S4: api in k3s 1, release v27: healthy [1 machine(s)]
- S5: partner in k3s 1, release v1, partner-owned: healthy [1 machine(s)]
- S6: web in k3s 1, release v35: stopped on purpose (standby) [1 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 152ad45aa5d86d: faulty bad_release (0.9): seen in its own lines
  - [152ad45aa5d86d/state] "api-k3s-02 (api, k3s): started, release "
- scout-S1-2 on 152ad45aa5d86d: faulty bad_release (0.9): seen in its own lines
  - [152ad45aa5d86d/state] "api-k3s-02 (api, k3s): started, release "
- scout-S2-1 on 145279aae45311: symptom dependency_down (0.9): seen in its own lines
  - [145279aae45311/state] "web-k3s-01 (web, k3s): started, release "
- scout-S2-2 on 145279aae45311: symptom dependency_down (0.9): seen in its own lines
  - [145279aae45311/state] "web-k3s-01 (web, k3s): started, release "
- scout-S3-1 on ed0b6b7332d3fa: faulty bad_release (0.9): seen in its own lines
  - [ed0b6b7332d3fa/event/0] "15:53:49Z exit stopped (by kubelet): exi"
- scout-S3-2 on ed0b6b7332d3fa: faulty bad_release (0.9): seen in its own lines
  - [ed0b6b7332d3fa/event/0] "15:53:49Z exit stopped (by kubelet): exi"

Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: the oracle knows
- evidence [152ad45aa5d86d/state] "api-k3s-02 (api, k3s): started, release v29, memory 256 MB, health checks failing since 15:53:19Z"
- plan: rollback_release on S3 to v35
- plan: rollback_release on S1 to v27
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v27 | 152ad45aa5d86d | yes | no | 30 | verified: started; http passing (ok) |
| rollback_release to v35 | ed0b6b7332d3fa | yes | no | 29 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 3, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 13 LLM calls, 9,595 tokens, 124 s
