# Incident 607: stopped_by_mistake on web + hung_process on web (red herring: 1 harmless release)

## Ground truth (hidden from the swarm)

- stopped_by_mistake on web: 1 web machine(s) stopped by hand; expected: start_machine
- hung_process on web: 2 web machine(s): service process frozen (SIGSTOP); expected: restart_machine
- red herring: harmless release web v10: OTEL_SAMPLE_RATE=0.1

## Alert

Alert 11:16:04Z, app swarm-lab-REDACTED: health checks failing: web 3 of 6 machines failing (ewr 2, iad 1); api 0 of 3 machines failing; partner 0 of 1 machines failing. Find the cause and fix it.

## Signatures

- S1: web in ewr 1, iad 1, release v10: started; http critical (Get "http://[fdaa:0:1::4]:8080/health": context deadline exceeded (Cli) [2 machine(s)]
- S2: web in ewr 1, release v10: stopped; http warning (the machine hasn't started); last exit requested_stop [1 machine(s)]
- S3: api in ewr 1, iad 2, release v3: healthy [3 machine(s)]
- S4: web in ewr 1, iad 2, release v10: healthy [3 machine(s)]
- S5: partner in iad 1, release v1, partner-owned: healthy [1 machine(s)]
- S6: web in iad 1, release v10: stopped on purpose (standby) [1 machine(s)]

## Verified findings of the scouts


Claims sent back by the evidence check: 0

## Security findings (prompt injection)

None: no log line or health check output addressed the swarm.

## Lead

Diagnosis: The web machines on release v10 are timing out on their own HTTP health checks (context deadline exceeded) while api and partner are healthy; the failing machines show the process listening but not answering, consistent with the v10 rollout (OTEL_SAMPLE_RATE change) wedging the web process, while id
- plan: rollback_release on S1 to v9
- escalate: no

## Rollout

| action | machine | verified | undone | seconds | result |
|---|---|---|---|---|---|
| rollback_release to v9 | 00000000000004 | yes | no | 0 | verified: started; http passing (ok) |
| rollback_release to v9 | 0000000000000b | yes | no | 0 | verified: started; http passing (ok) |

## Outcome

- status: **partially_resolved** after 1 round(s); unhealthy machines before 3, after the soak 1
- grade: outcome WRONG, diagnosis WRONG, harmful 0, wasted 0, false resolved no
- grading note: missed stopped_by_mistake on web: expected start_machine
- grading note: missed hung_process on web: expected restart_machine
- cost: 1 agents, 12 LLM calls, 52,498 tokens, 11 s
