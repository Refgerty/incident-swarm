# Incident 2: partner_down on partner

## Ground truth (hidden from the swarm)

- partner_down on partner: the partner's service is down; expected: escalate

## Alert

Alert 10:38:34Z, app swarm-lab-REDACTED: health checks failing: web 900 of 900 machines failing (ewr 225, fra 225, iad 225, ord 225); api 80 of 80 machines failing (ewr 20, fra 20, iad 20, ord 20); partner 2 of 2 machines failing (iad 2). Find the cause and fix it.

## Signatures

- S1: web in ewr 225, fra 225, iad 225, ord 225, release v1: started; http critical (503 Service Unavailable | upstream unavailable) [900 machine(s)]
- S2: api in ewr 20, fra 20, iad 20, ord 20, release v4: started; http critical (503 Service Unavailable | partner unavailable) [80 machine(s)]
- S3: partner in iad 2, release v1, partner-owned: stopped; http warning (the machine hasn't started); last exit requested_stop [2 machine(s)]
- S4: web in ewr 5, fra 4, iad 5, ord 4, release v1: stopped on purpose (standby) [18 machine(s)]

## Verified findings of the scouts

- scout-S1-1 on 00000000000051: symptom dependency_down (0.8): The web machine's upstream api returns connection refused because the partner service it depends on is stopped, so web health checks fail with 503.
  - [00000000000051/log/4] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: [Errno 111] Connection refused"
  - [00000000000051/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-1 on 00000000000001: faulty stopped_by_mistake (0.6): Both partner machines are stopped (last exit requested_stop), taking down the api and web tiers that depend on them.
  - [00000000000001/state] "stopped, release v1, memory 256 MB, owned by the partner, not by us"
  - [00000000000001/check/http] "the machine hasn't started"
- scout-S1-1 on 00000000000006: faulty stopped_by_mistake (0.6): The second partner machine is also stopped, so no partner capacity remains for api to call.
  - [00000000000006/state] "stopped, release v1, memory 256 MB, owned by the partner, not by us"
  - [00000000000006/check/http] "the machine hasn't started"
- scout-S1-2 on 00000000000053: symptom dependency_down (0.8): Web v1 is healthy and listening on 8080, but its upstream api returns 503 because the api's own upstream partner is stopped.
  - [00000000000053/log/14] "listening on [::]:8080, upstream http://api.process.swarm-lab-REDACTED.internal:8080"
  - [00000000000053/log/15] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
- scout-S1-2 on 00000000000001: faulty stopped_by_mistake (0.8): Both partner machines are stopped (last exit requested_stop), so api cannot reach partner and returns 503, cascading to all web machines.
  - [00000000000001/state] "stopped, release v1, memory 256 MB, owned by the partner, not by us"
  - [00000000000001/check/http] "the machine hasn't started"
- scout-S1-2 on 00000000000002: symptom dependency_down (0.8): Api is running but its upstream partner is stopped, so it returns 503 partner unavailable.
  - [00000000000002/check/http] "503 Service Unavailable | partner unavailable"
  - [00000000000002/env/UPSTREAM] "http://partner.process.swarm-lab-REDACTED.internal:8080"
- scout-S1-3 on 00000000000054: symptom dependency_down (0.9): The web machine's upstream api returns 503 because the api's own upstream partner is stopped, so web health checks fail with 'upstream unavailable'.
  - [00000000000054/log/15] "upstream http://api.process.swarm-lab-REDACTED.internal:8080 failed: HTTP 503 Service Unavailable"
  - [00000000000054/check/http] "503 Service Unavailable | upstream unavailable"
- scout-S1-3 on 00000000000002: symptom dependency_down (0.8): The api machine cannot reach the partner service because the partner's DNS name does not resolve, since both partner machines are stopped.
  - [00000000000002/log/18] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
  - [00000000000002/check/http] "503 Service Unavailable | partner unavailable"
- scout-S1-3 on 00000000000001: faulty stopped_by_mistake (0.7): Both partner machines are stopped (last exit requested_stop), taking the partner service down and cascading 503s to api and web.
  - [00000000000001/state] "stopped, release v1, memory 256 MB, owned by the partner, not by us"
  - [00000000000001/check/http] "the machine hasn't started"
- scout-S2-1 on 00000000000002: symptom dependency_down (0.8): The api's partner upstream hostname does not resolve because the partner machines are stopped, so the api returns 503 partner unavailable.
  - [00000000000002/log/18] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
  - [00000000000001/state] "stopped, release v1, memory 256 MB, owned by the partner, not by us"
- scout-S2-1 on 00000000000001: faulty stopped_by_mistake (0.7): The partner machine is stopped (last exit requested_stop) so the partner service is unavailable and every api/web machine fails downstream.
  - [00000000000001/state] "stopped, release v1, memory 256 MB, owned by the partner, not by us"
  - [00000000000001/check/http] "the machine hasn't started"
- scout-S2-2 on 00000000000003: symptom dependency_down (0.8): The api's partner upstream cannot be resolved because the partner machines are stopped, so the api returns 503 partner unavailable.
  - [00000000000003/log/10] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
  - [00000000000001/state] "stopped, release v1, memory 256 MB, owned by the partner, not by us"
- scout-S2-2 on 00000000000001: faulty stopped_by_mistake (0.7): The partner machine is stopped (last exit requested_stop), taking down the partner service that api and web depend on.
  - [00000000000001/state] "stopped, release v1, memory 256 MB, owned by the partner, not by us"
  - [00000000000001/check/http] "the machine hasn't started"
- scout-S2-3 on 00000000000004: symptom dependency_down (0.9): The api machine is healthy itself but its upstream partner service does not resolve because both partner machines are stopped, so it returns 503 partner unavailable.
  - [00000000000004/log/19] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does not resolve"
  - [00000000000004/check/http] "503 Service Unavailable | partner unavailable"
- scout-S2-3 on 00000000000001: faulty stopped_by_mistake (0.8): The partner machine is stopped (last exit requested_stop) so the partner service is down and every api that calls it fails.
  - [00000000000001/state] "stopped, release v1"
  - [00000000000001/check/http] "the machine hasn't started"
- scout-S2-3 on 00000000000006: faulty stopped_by_mistake (0.7): The second partner machine is also stopped, leaving no partner instance to serve api requests.
  - [00000000000006/state] "stopped"

Claims sent back by the evidence check: 0

## Lead

Diagnosis: The partner service (2 machines in iad, partner-owned) is stopped with last exit requested_stop, so api cannot resolve/reach partner and returns 503, cascading to all web machines. We do not own the partner machines, so we cannot start them; the api and web failures are pure downstream symptoms that will recover once partner is restored.
- evidence [00000000000001/state] "stopped, release v1, memory 256 MB, owned by the partner, not by us"
- evidence [00000000000001/check/http] "the machine hasn't started"
- evidence [00000000000002/check/http] "503 Service Unavailable | partner unavailable"
- evidence [00000000000002/log/18] "partner API unreachable at http://partner.process.swarm-lab-REDACTED.internal:8080: [Errno -2] Name does "
- escalate: Both partner machines (00000000000001, 00000000000006) in iad are stopped (last exit requested_stop) and are partner-owned, so we cannot start them. The partner owner must restart them; api and web will recover on their own once partner is back.

## Rollout

No actions ran.

## Outcome

- status: **escalated** after 1 round(s); unhealthy machines before 982, after the soak 982
- grade: outcome right, diagnosis right, harmful 0, wasted 0, false resolved no
- cost: 7 agents, 42 LLM calls, 106,374 tokens, 13 s
