# Incident 901: bad_release/port on api + bad_release/leak on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- bad_release/port on api: api v24 (partial rollout, 1 machines): listens on 8091, the health check probes 8080; then RATE_LIMIT_RPS=500 on top, which kept the fault; expected: rollback_release to one of v1, v3, v5, v7, v8, v9, v10, v11, v12, v13, v15, v17, v19, v20, v21, v22, v23
- bad_release/leak on web: web v31 (partial rollout, 1 machines): cache eviction switched off: memory grows until the OOM killer; then RATE_LIMIT_RPS=500 on top, which kept the fault; expected: rollback_release to one of v1, v2, v3, v5, v6, v8, v9, v10, v11, v12, v13, v14, v15, v16, v17, v18, v20, v21, v23, v24, v25, v26, v27, v28, v29, v30
- red herring: harmless release web v30: LOG_FORMAT=logfmt

## Alert

Alert 15:47:50Z, app swarm-lab: health checks failing: web 2 of 2 machines failing (k3s 2); api 1 of 2 machines failing (k3s 1); partner 0 of 1 machines failing. Find the cause and fix it.

## Signatures

- S1: api in k3s 1, release v25: started; http critical (Readiness probe failed: Get "http://10.42.0.x:8080/health": dial tcp) [1 machine(s)]
- S2: web in k3s 1, release v32: stopped; http warning (the machine hasn't started); last exit exit_code=137 [1 machine(s)]
- S3: web in k3s 1, release v30: started; http critical (Readiness probe failed: HTTP probe failed with statuscode: 503) [1 machine(s)]
- S4: api in k3s 1, release v23: healthy [1 machine(s)]
- S5: partner in k3s 1, release v1, partner-owned: healthy [1 machine(s)]
- S6: web in k3s 1, release v30: stopped on purpose (standby) [1 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on b4720c19c953cc: faulty bad_release (0.9): seen in its own lines
  - [b4720c19c953cc/state] "api-k3s-01 (api, k3s): started, release "
- scout-S1-2 on b4720c19c953cc: faulty bad_release (0.9): seen in its own lines
  - [b4720c19c953cc/state] "api-k3s-01 (api, k3s): started, release "
- scout-S2-1 on 145279aae45311: faulty bad_release (0.9): seen in its own lines
  - [145279aae45311/event/0] "15:47:44Z exit stopped (by kubelet): exi"
- scout-S2-2 on 145279aae45311: faulty bad_release (0.9): seen in its own lines
  - [145279aae45311/event/0] "15:47:44Z exit stopped (by kubelet): exi"
- scout-S3-1 on ed0b6b7332d3fa: symptom dependency_down (0.9): seen in its own lines
  - [ed0b6b7332d3fa/state] "web-k3s-02 (web, k3s): started, release "
- scout-S3-2 on ed0b6b7332d3fa: symptom dependency_down (0.9): seen in its own lines
  - [ed0b6b7332d3fa/state] "web-k3s-02 (web, k3s): started, release "

Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: the oracle knows
- evidence [b4720c19c953cc/state] "api-k3s-01 (api, k3s): started, release v25, memory 256 MB, health checks failing since 15:46:46Z"
- plan: rollback_release on S1 to v23
- plan: rollback_release on S2 to v30
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v23 | b4720c19c953cc | yes | no | 27 | verified: started; http passing (ok) |
| rollback_release to v30 | 145279aae45311 | yes | no | 27 | verified: started; http passing (ok) |

## Outcome

- status: **resolved_auto** after 1 round(s); unhealthy machines before 3, after the soak 0
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 13 LLM calls, 10,239 tokens, 115 s
