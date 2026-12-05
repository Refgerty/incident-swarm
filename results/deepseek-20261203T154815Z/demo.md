# T-001: Degraded host host-041

- Status: **resolved_auto**
- Root cause: mtu_mismatch
- Hosts (1): host-041
- Guardrails: 0 rejected claims, 0 rollbacks, 0 approval decisions
- Cost: 4 agents, 13 LLM calls, 18575 tokens, 26.21 s

## Evidence

- `host-041/proxy#2`: "upstream timeout: GET /download/archive.tar.gz (response 1.8 MB)"
- `host-041/proxy#4`: "upstream timeout: GET /download/archive.tar.gz?mirror=1 (response 1.8 MB)"

## Actions

| # | action | host | level | approved | executed | verified | rolled back | reason |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | set_mtu | host-041 | auto | - | yes | yes | no | verified |


# Postmortem draft: T-001: Degraded host host-041

> Draft written by the incident swarm from its audit log. A person reviews it before anything is posted.

## Summary

- Status: resolved_auto
- Root cause: mtu_mismatch
- 1 affected host (1 healthy afterwards)
- Time to mitigate: 26.21 s
- Agents: 4, model calls: 13, tokens: 18575
- Human decisions: 0

## Impact

- Regions: ams
- Machines: 8 started, 2 stopped, 0 pending
- Machines with local volumes: 1
- Apps: 10 distinct: app-0017, app-0091, app-0111, app-0145, app-0147, app-0180, app-0218, app-0228, app-0274, app-0301

## Timeline

| t (s) | event |
| --- | --- |
| 0.000 | ticket opened: Degraded host host-041 |
| 0.000 | plan: 1 host in scope, 3 scouts |
| 26.209 | investigation done: 3 findings verified, 0 rejected, root cause mtu_mismatch on 1 host |
| 26.209 | canary: set_mtu on host-041: verified |
| 26.209 | ticket done: resolved_auto |

## Root cause and evidence

- `host-041/proxy#2`: "upstream timeout: GET /download/archive.tar.gz (response 1.8 MB)"
- `host-041/proxy#4`: "upstream timeout: GET /download/archive.tar.gz?mirror=1 (response 1.8 MB)"

## What the swarm did

| action | hosts | level | verified | rolled back |
| --- | --- | --- | --- | --- |
| set_mtu | 1 | auto | 1 | 0 |

## Follow-ups for people

None.

## Status page draft

**Resolved**: Large downloads through the proxy timed out in ams between 21:14 and 21:15 UTC. We fixed it on all affected hosts and keep monitoring.

## Incident log draft

2026-12-02 21:14-21:15 UTC, ams: the interface MTU exceeded the path MTU on 1 host(s). The swarm ran set_mtu on 1 host(s) (canary only): 1 verified, 0 rolled back, 0 human decisions. No follow-ups.

