# incident-swarm

A prototype of incident response in which every ticket gets its own lead agent, and the lead
starts as many sub-agents as the incident needs: three competing read-only scouts for a single
host, one scout per host when a whole region is affected. Scouts must cite log lines, and the lead
checks every citation in code before it believes a claim. Fixes go out as a canary and then in
growing batches; each one is verified and rolled back automatically if it did not fix the problem,
and a ticket is only called resolved when every host it touched passes every health check.

Reversible fixes can run on their own (autonomy profile `first`); people decide what touches
customer data or cannot be undone, and get a postmortem draft at the end. An alert storm from one
cause becomes one ticket and one swarm. Everything runs offline against a simulated fleet with 12
fault kinds, from a full disk to a wedged host agent, a lagging state replica, a stale private
network peer and failing hardware, so the whole flow can be tested in seconds. Then it is measured
with a real model: an incident on 1000 hosts took 1040 agents and 106 seconds, ended with every
host healthy and no person involved, and cost about 0.26 USD in tokens.

Last, a live lab runs a swarm on real machines through a cloud's machines API. A chaos injector
breaks a three-tier app on 90 micro-VMs at random, often in two places at once and behind a decoy
release, and every ticket is graded against the hidden truth. Of the first six hard incidents,
five were fixed with nobody involved; after the change the sixth taught, it was fixed too, and so
were six new ones. No run made a machine worse (see
[Live lab](#live-lab-real-machines-random-incidents)).

## Why

Most on-call time goes into investigation: reading logs, checking disks, comparing hosts. That
work scales badly with people and well with agents, as long as the agents cannot do damage.

- Agents do the investigation and the fix.
- Verification, rollback, budgets and the audit log are code, not prompt instructions. The model
  is never trusted: what it claims is checked against the logs, and what it changes is checked
  against the host.
- A person is asked only for actions that touch customer data or cannot be undone. A stricter
  profile (`earned`) also asks for routine actions until they have earned trust.

## How a ticket flows

```
alerts ─> grouped by region and failing checks ─> one ticket per group (alert storms, below)
ticket ─> lead (orchestrator)
            │ scope: hint hosts + hosts with error lines in the ticket's region
            │ plan:  up to 3 hosts -> 3 scouts per host (storage / network / services focus)
            │        more hosts    -> 1 scout per host (capped by the agent budget)
            ▼
  scout   scout   scout   ...   scout     read-only tools, each in its own conversation,
    │       │       │             │       all running in parallel
    ▼       ▼       ▼             ▼
  evidence check (code): the line exists, the quote matches it exactly, right host, known kind
            │ claims that fail are dropped and counted
            ▼
  root cause = most common verified kind; hosts without it stay open for a person
            ▼
  fixers: one per 25 affected hosts, in parallel; one proposal per host,
          catalog actions with exact parameters only
            ▼
  policy per action: AUTO | APPROVAL (asked once per ticket and action) | DENY
            ▼
  canary, 1 host ──fails──> rolled back, rollout stops, ticket escalated, action demoted
            │ verified
  batches of 10, 100, 1000, ... ──fails──> that host rolled back, rollout stops at once
            │ verified
  health re-check of every fixed host ──a problem left──> partially_resolved, named in the notes
            │
  ladder updated; report, audit log and postmortem draft written
```

## Guardrails

| guardrail | what it does |
| --- | --- |
| read-only scouts | scouts can only call inspection tools; no tool changes anything |
| evidence check | every finding cites log line ids with exact quotes; code checks them before anything else happens |
| canary, then growing batches | the first fix runs alone, then batches of 10, 100, 1000 and so on; the first failed verification stops the rollout at once, even in the middle of a batch |
| fixer shards | each fixer gets the findings of up to 25 hosts and may propose only for those hosts; anything else it proposes is dropped and counted |
| precheck, verify and roll back | every action checks that it can run, then that the problem it targets is gone and no new problem appeared, and is undone otherwise |
| policy levels | unknown actions are denied; customer-data and irreversible actions always wait for a person, under every autonomy profile |
| autonomy profiles | `earned`: a reversible action starts at APPROVAL and moves to AUTO after 3 clean approved runs; `first`: it starts at AUTO. Under both, one failure at AUTO demotes it |
| budgets | per-ticket caps on agents, LLM calls, tokens and seconds, settable per run; once a cap is hit the ticket stays stopped, and no waiting agent makes another model call; when the agent cap cuts the scouts, one slot per 25 scouted hosts is kept for the fixers |
| kill switch | a file named `STOP` in the working directory stops every agent at its next step and the rollout before its next action |
| follow-ups for people | a verified fix can still leave work for a person: draining a host with failing hardware names the repair and every machine pinned to a local volume, and the ticket stays `partially_resolved` |
| honest status | `resolved_*` only when every scouted host is explained, every affected host got a fix, every fix verified, nothing is left for a person and every fixed host passes every health check afterwards, not only the one its action targeted |
| audit log | every LLM call, tool call, approval, canary, batch and result is one JSONL event with wall time and seconds since the ticket opened |
| postmortem draft | the audit log becomes a timeline, an impact summary, a customer-facing status page draft and an internal incident-log entry; a person reviews them; the swarm never posts anything |

## Fault kinds

Seven kinds any fleet has, and five of a platform that runs customer micro-VMs: a host agent that
starts and stops machines, a per-host replica of cluster state that the proxy routes from,
WireGuard peers to the region's gateways, machine images cached on the host, and hardware
reporting machine-check errors. A scout must find both a log line and a structural fact from a
tool before it may claim a kind.

| kind | what the scout must find | action | level: earned / first |
| --- | --- | --- | --- |
| inode_exhaustion | "no space left on device", a mount with inodes ≥ 99% used | `grow_volume` | approval / auto |
| deleted_open_file | "/" ≥ 95% used and a process holding a deleted file | `truncate_deleted_file` | approval / auto |
| mtu_mismatch | "upstream timeout" on large responses, interface MTU above the path MTU | `set_mtu` | approval / auto |
| crashed_service | "Killed process" or an exited service | `restart_service` | approval / auto |
| bad_config_deploy | errors that start right after a config deploy | `rollback_config` | approval / auto |
| cert_expired | "certificate has expired" | `renew_cert` | approval / auto |
| customer_volume_errors | "EXT4-fs error" on a customer volume | `restore_customer_volume` | approval / approval |
| image_cache_full | "/" ≥ 95% used, cached images ≥ 50% of it, machines stuck pending | `reclaim_images` | approval / auto |
| host_agent_wedged | "heartbeat overdue", agent heartbeat older than 60 s | `restart_host_agent` | approval / auto |
| state_lag | "not found in local state", replica more than 30 s behind | `resync_state` | approval / auto |
| wireguard_peer_stale | "handshake failed", a peer without a handshake for 180 s | `reset_wireguard_peer` (peer) | approval / auto |
| host_hardware_fault | "[Hardware Error]" and a hardware error count above 0 | `drain_host` | approval / auto |

`drain_host` stops placing machines on the host and moves its machines without volumes away.
Machines with local volumes cannot move without their data, so they stay, and the ticket names
them for a person:

```
- host-082: repair host-082 (5 hardware errors), then turn placement back on; 1 machine(s) with
  local volumes stay on host-082: m-0082-00; move them together with their owners
```

`reimage_host` (irreversible) has no fault kind and is never chosen unless nothing else fits.
`python -m incident_swarm kinds` prints this table from the code.

## Autonomy profiles

The same 40 tickets with the same seed under both profiles (bench below):

| | `earned` | `first` |
| --- | --- | --- |
| tickets resolved with no human decision | 12.5% | 72.5% |
| tickets that needed an approval | 75% | 2.5% |
| human decisions | 30 | 1 |
| tickets fixed completely | 82.5% | 82.5% |
| resolved but not fixed | 0 | 0 |

The profile changes who presses the button, not what gets fixed: diagnosis, fixes and rollbacks are
the same. The one decision under `first` is a customer volume, which always waits for a person.
`earned` is for a team that wants to watch the first runs of every action; it promotes an action
after 3 clean approvals, so the share of tickets resolved without a person grows as it runs
(0% → 10% → 20% → 20% per block of 10 tickets here).

## Alert storms

When one fault hits many hosts, monitoring fires one alert per host. Without grouping, every alert
becomes its own ticket: three hypothesis scouts and a fixer for one host, and its own change with
no canary across the storm. `storm` groups the alerts by region and failing checks, the way an
alert manager groups by alert name and region, and runs one swarm per group:

```bash
python -m incident_swarm storm --kind state_lag --autonomy first
```

| | grouped | one swarm per alert |
| --- | --- | --- |
| alerts | 30 | 30 |
| swarms | 1 | 30 |
| agents | 32 | 120 |
| model calls | 142 | 450 |
| tokens | 200,364 | 609,715 |
| hosts healthy after | 30/30 | 30/30 |
| human decisions (`earned`) | 1 | 3 |

The grouped swarm scouts each host once, makes one canary and grows batches across the whole
storm, and gives people one incident with 29 linked alerts.

## Postmortem drafts

`demo --postmortem` prints a draft after the ticket report, built only from the audit log and the
fleet before and after. From the smoke test with a real model (below):

```
| t (s)  | event                                                                          |
| 0.000  | ticket opened: Degraded host host-041                                          |
| 0.000  | plan: 1 host in scope, 3 scouts                                                |
| 26.209 | investigation done: 3 findings verified, 0 rejected, root cause mtu_mismatch on 1 host |
| 26.209 | canary: set_mtu on host-041: verified                                          |
| 26.209 | ticket done: resolved_auto                                                     |
```

> **Resolved**: Large downloads through the proxy timed out in ams between 21:14 and 21:15 UTC.
> We fixed it on all affected hosts and keep monitoring.

> 2026-12-02 21:14-21:15 UTC, ams: the interface MTU exceeded the path MTU on 1 host(s). The swarm
> ran set_mtu on 1 host(s) (canary only): 1 verified, 0 rolled back, 0 human decisions. No
> follow-ups.

The status page draft never names a host, a machine, a tool or an internal component. The draft
also has an impact section (regions, machines by state, machines with local volumes, apps), the
cited evidence, an actions table and the follow-ups.

## Fan-out

The lead starts one agent per affected host. Below, a bad config deploy hits 1 to 100 hosts of a
1000-host fleet. The scripted brain answers instantly, so every LLM call gets a **simulated**
latency of 1 second (a model of latency, not a measurement):

```bash
python -m incident_swarm scale --sizes 1,10,50,100 --sim-latency 1.0 --parallelism 128
```

| affected hosts | agents | LLM calls | seconds, 128 parallel | seconds, 16 parallel | seconds, one at a time |
| --- | --- | --- | --- | --- | --- |
| 1 | 4 | 16 | 6.05 | 6.03 | 16.11 |
| 10 | 11 | 51 | 6.07 | 6.07 | 51.37 |
| 50 | 52 | 252 | 6.07 | 21.15 | 253.95 |
| 100 | 104 | 504 | 6.07 | 36.26 | 506.91 |

Every incident was fully fixed. With enough parallel slots, the time is set by the number of LLM
rounds one scout needs (five here, plus one for the fixers), not by the size of the incident: one
scout at a time, the same 100-host incident takes 507 seconds instead of 6. The work itself
(LLM calls, tokens) still grows with the number of hosts, so cost scales linearly while time does
not. The 50- and 100-host incidents get 2 and 4 fixers (one per 25 hosts), working in parallel.

In this simulation, actions, batches and approval waits take no time. In production, every batch
adds the time its verification takes, and every approval adds the time a person needs to answer,
so the flat line above is the investigation part, not the whole incident.

## Thousands of hosts

One incident of 1000 and one of 5000 affected hosts on a 40,000-host fleet, with the default
budget, up to 1000 agents at once and the same simulated 1 second per LLM call:

```bash
python -m incident_swarm scale --hosts 40000 --sizes 1000,5000 --parallelism 1000 \
  --sim-latency 1.0 --price-in 0.15 --price-out 0.6
```

| affected hosts | agents | LLM calls | failed calls | tokens | seconds | fixed | status | cost, USD |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1000 | 1040 | 5040 | 0 | 7,279,409 | 6.41 | yes | resolved_with_approval | 1.18 |
| 5000 | 5200 | 25200 | 0 | 36,456,486 | 27.65 | yes | resolved_with_approval | 5.92 |

- 1000 scouts and 40 fixers (one per 25 hosts); a fixer's context does not grow with the incident.
- The fix rolls out in growing waves: the canary, then 10, 100 and the remaining 889 hosts
  (1, 10, 100, 1000 and 3889 at 5000 hosts). The first failed verification stops the rollout
  at once.
- 1000 agents at once take a 1000-host incident in one round of scouts; 5000 hosts take five.
- `resolved_with_approval`: under the default profile `earned`, a person approves the action once
  for the whole ticket; under `first` the same run ends `resolved_auto`.
- The cost column is the scripted brain's token estimate at 0.15 / 0.6 USD per million prompt /
  completion tokens, as if no prompt token were cached: an upper bound. The real numbers are in
  "Measured with a real model".
- Default budget per ticket: 10,000 agents, 100,000 LLM calls, 100 million tokens and 30
  minutes, a ceiling for incidents of several thousand hosts rather than a target. `--max-agents`,
  `--max-llm-calls`, `--max-tokens` and `--max-seconds` change it for a run.

## Measured with a real model

Two runs with a real model (`--llm deepseek`, thinking off) under autonomy `first`, with the same
code and guardrails as everywhere else, from `scripts/deepseek_measure.sh` (reports in
`results/deepseek-20261203T154815Z`):

| run | hosts | agents | model calls | failed calls | tokens | seconds | result |
| --- | --- | --- | --- | --- | --- | --- | --- |
| one host, MTU mismatch | 1 of 100 | 4 | 13 | - | 18,575 | 26.2 | resolved_auto |
| one incident, state replicas lagging | 1000 of 8000 | 1040 | 3049 | 0 | 4,257,998 | 105.7 | resolved_auto, all 1000 hosts healthy |

- The large incident: 1000 scouts, one per host, 128 at a time, and 40 fixers; then a canary and
  batches of 10, 100 and 889 hosts. Every fix verified, nothing rolled back, no person asked.
- The same small ticket took 17.0 seconds in an earlier run: the model's latency varies from run to
  run, so one number is not a benchmark.
- At the provider's cache-miss price (0.15 / 0.6 USD per million prompt / completion tokens), the
  large incident's tokens cost at most 0.75 USD. The account balance fell by 0.26 USD over both
  runs together (1.05 to 0.79, read again once it had caught up: the provider's balance lags the
  spend by tens of minutes, and a first reading right after the run showed only half of it). Most
  prompt tokens were served from the provider's prompt cache, which costs far less. The balance,
  not the estimate, is the real spend.
- The real model needed fewer turns than the scripted brain: for the same incident, the offline
  estimate is 4757 calls and 6.76 million tokens. The scripted numbers elsewhere in this README
  are therefore on the high side.
- The token cap was 8000 per affected host (8 million for the ticket); the incident used about half.
- Two runs are not a benchmark of diagnosis quality. They show that the whole flow, from 1040
  separate conversations to the verified rollout, works with a real model at this scale.

A bench of 40 tickets with the same real model (`BENCH_TICKETS=40 BENCH_HOSTS=1000`, autonomy
`first`, a 1000-host fleet, 10% of tool calls failing on purpose, run
`results/deepseek-20261203T192949Z`): the diagnosis was right on 40 of 40 tickets and every affected
host was fixed; 34 tickets (85%) ended without a person, 3 needed a person's approval of an
action, none was resolved without being fixed, and 7 claims with quotes that were not in
the cited lines were sent back. Per ticket: 7 agents on average (85 at most), 21.7 model calls,
30,583 tokens, a median of 4.25 seconds, at most 0.0052 USD at cache-miss prices. The fault kinds
are the twelve known ones, and the prompts name what each looks like: this measures whether a real
model keeps to the evidence rules and the protocol, not open-ended diagnosis. The live lab below
is the harder test.

## Live lab: real machines, random incidents

The offline fleet above knows its twelve fault kinds by name. The live lab does not. A small
three-tier app runs on real micro-VMs, managed through the cloud's machines REST API, and a chaos
injector breaks it at random. The swarm gets only the page a person would get ("web 39 of 900
machines failing (ewr 7, fra 10, ...)"). It reads the machines, their health checks, events, logs,
settings and deploy history, decides, and acts through the same API. The same code also runs
against an in-memory copy of that API, recorded from the real one, which holds any number of
machines.

```
web (N machines, some standby) ──> api (M machines) ──> partner (owned by "someone else": look, never touch)
```

- **Incidents** come from a seed and have a ground truth the swarm never sees. There is a bad
  release in five flavours: a required setting renamed, removed or newly required; a cache
  bigger than the machine; a port nobody probes; cache eviction switched off, which leaks until the
  OOM killer; an upstream address with a typo. There are also a frozen process (SIGSTOP), a wedged
  worker pool, machines stopped by hand, and a partner that revoked our credentials or went down.
  A rollout covers every machine, part of them or one region. Red-herring releases land just before
  the fault. Harmless releases on top of a bad one keep the fault. About a third of the incidents
  have two faults at once. `--hard` stacks all of it: two faults of ours whenever the lab has room,
  always a red herring, and always a release on top of a bad one.
- **Investigation.** Machines are grouped by symptom signature, and read-only scouts investigate
  each signature. A scout's first message already holds its machine's state and its logs, with a
  mark where its health checks started failing. Every tool result tells the scout how many calls it
  has left, and after the eighth only the answer is accepted. The lead names the cause and the
  smallest fix.
- **Code checks the plan.** Evidence quotes must appear in the lines they cite. No action may touch
  a partner, healthy or standby machine, and none may run without evidence from the signature
  itself. A rollback of a release that has passing checks on other machines of the group is sent
  back to the lead once: such a release is rarely the cause. So is a decision that rests on log
  lines written before the failure and not since: they belong to an earlier problem. And so is a
  plan that leaves a failing machine alone as a symptom while everything it calls passes: it cannot
  be failing because of them.
- **Rollout.** The deepest layer is fixed first (partner, api, web). Each layer starts with one
  canary, then batches of 10 that grow tenfold. Each wave is verified together: fresh, passing
  checks on 4 polls 5 seconds apart, and a start since the action, all within 120 seconds. A change
  that does not verify is undone and the rollout stops.
- **Rounds.** After a soak of 60 seconds, machines that still fail start another round with a
  fresh snapshot, but only if every fix of the round was verified, nobody was called and fewer
  than three rounds have run. A fault hidden behind another one shows up there: a frozen web
  process behind a broken api looks like a symptom until the api is fixed.
- **Grading** compares each ticket with the ground truth. It records whether the outcome was right
  (the lab is healthy after the soak, or a partner fault was handed to a person with nothing
  touched) and whether the diagnosis was right (the expected action on every faulty signature,
  nothing done to symptoms only). It also counts harmful actions (a machine fine before and broken
  after), wasted actions and false "resolved" verdicts.

### Results

Every row uses a real model (DeepSeek, thinking off, autonomy `first`), except the first: there a
model that knows the hidden truth answers, which tests the executor on its own. The fixes named
are the numbered lessons below; fixes 8 and 9 came last, and only the rows that say so include
them. Time runs from the alert to the verdict, the 60-second soak included; on real machines most
of it is spent waiting for machines to restart and pass their checks. Reports, scores and audit
logs of every row are in [`results/`](results/README.md).

| run | machines | incidents | outcome right | diagnosis right | harmful actions | false "resolved" | tokens per incident | time per incident |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| a model that knows the answer | 4 real | 7 | 7 | 7 | 0 | 0 | - | 2-4 min |
| everyday | 1000 in memory | 10 | 9 | 9 | 0 | 0 | 154,000 | 17 s |
| everyday, incidents 2-5 again after fix 8 | 1000 in memory | 4 | 4 | 4 | 0 | 0 | 104,000 | 15 s |
| `--hard` | 1000 in memory | 10 | 10 | 10 | 0 | 0 | 195,000 | 22 s |
| `--hard`, before fixes 1, 6 and 7 | 4 real | 5 | 2 | 4 | 0 | 0 | 157,000 | 2.8 min |
| `--hard` | 90 real | 6 | 5 | 5 | 0 | 0 | 266,000 | 4.1 min |
| `--hard`, incident 305 again after fixes 8 and 9 | 90 real | 1 | 1 | 1 | 0 | 0 | 300,000 | 6.2 min |
| `--hard`, six new incidents after fixes 8 and 9 | 90 real | 6 | 6 | 6 | 0 | 0 | 348,000 | 4.8 min |

- On 90 real machines, one incident took 82 machines down at once (304: a wrong upstream port on
  all 12 api machines, and the 70 web machines that call them), and another hit 77 machines with
  two faults (303: a leaking release on 68 web machines and a renamed setting on 9 api machines).
  In both, every fix went out canary first and was verified, and no machine was sick after the
  soak. Incident 301 needed a second round for three wedged web machines behind a broken api. The
  miss (305) is lesson 9: round 1 rolled back the leaking api release, but in round 2 the lead left
  two frozen web machines to a person. After fix 9 the same incident ran again on the same
  machines: round 1 rolled back the api release, and round 2 restarted the two web machines, which
  had logged nothing since they stopped answering while every api machine passed.
- Then six new incidents ran on the same machines (seeds 307 to 312). All six had two faults at
  once, and all six were fixed with nobody involved: 203 actions, none wasted. In 309 a leaking web
  release and a wrong upstream on four api machines had 74 machines failing at the alert; both
  releases were rolled back, canary first. Three needed a second round. In 311 and 312 a frozen or
  wedged process hid behind the other fault, the kind 305 missed, and in round 2 the lead restarted
  those machines without being sent back. In 308 the 26 web machines stopped by hand were started
  in round 2, after the api fix.
- The everyday miss (incident 5) is lesson 8: three api machines with a wedged worker pool, and
  errors in their logs from the partner outage of incident 2. The lead blamed those and called a
  person. After fix 8, incidents 2 to 5 ran again in order, so the old errors were there again;
  this time scouts called them history and the lead restarted the three machines.
- Two hard incidents on 1000 machines needed a second round: a frozen web process or a wedged
  worker pool behind a broken api only showed once the api was fixed.
- No run made a healthy machine sick or called an incident resolved that was not.

### What the runs taught

The in-memory API was first written from the documentation, and the swarm was first tried with a
model that knows the answer. Real machines and a real model found nine things that were wrong or
not handled. Each is now copied in the in-memory API or handled in code, and pinned by a test.

From the real machines:

1. **A machine is busy for a moment after an update.** It reports `stopped`, then `created` while
   the new version comes up, and a start sent in that window is refused with HTTP 412 ("machine
   getting replaced"). Two of the first five real incidents were graded wrong only because of
   this: the diagnosis was right, the fix was sent, and its start was refused at the canary. In one
   of them the platform started the machine anyway and the lab healed, but the swarm reported that
   it had done nothing. Now the executor waits for the machine to settle and retries a start
   refused as busy. Verification decides the rest, and undoes the change if the machine does not
   end up running.
2. **An update starts a new event list.** The OOM kills before the update are gone from it, so the
   last exit is read from the events since the last launch, never from older history.
3. **A health check's timestamp moves only when its status changes, and an update sets every check
   back to "warning" first.** So a check that passes after a fix carries a time after the fix,
   which is what verification asks for. The in-memory API at first kept the old time across a
   restart and reported 8 healthy machines as not verified.
4. **A crash between a deploy and saving the lab lost the release history.** The lab is saved
   after every deploy now.

From the real model:

5. **It read until it ran out of steps.** Every tool result now says how many calls are left, the
   scout's first message already holds its machine and logs, and after the last call only the
   answer is accepted. On the same three incidents, the right outcomes went from one to three,
   with 2.3 times fewer tokens.
6. **It rolled back a release that ran fine on 77 other machines.** A rollback of a release with
   passing machines elsewhere in its group is sent back to the lead once, with those machines
   named.
7. **It took a fault hidden behind another for a symptom.** A frozen web process behind a broken
   api looks like a symptom until the api is fixed. Rounds find it.
8. **It blamed errors from an earlier incident.** Logs outlive incidents: an api whose partner
   was down minutes earlier still shows those errors when its worker pool wedges now. The model
   read them as the cause and called a person instead of restarting three machines. Now the logs
   carry a mark where the machine's checks started failing, and an error found only above it is
   called history. The mark is what helped: in the rerun the scouts called the old errors history
   on their own. Code also sends a decision that rests on such lines back once, as a safety net;
   it has not had to fire yet.
9. **It called a frozen machine a symptom of a dependency that had recovered.** On real machines,
   two web machines still timed out in round 2, after the api under them was fixed; the lead said
   they would recover by themselves and called a person. Now scouts and lead are told that a
   check that times out with nothing logged since is a process that no longer answers, and that a
   machine failing while everything it calls passes has a cause of its own. Code also sends back
   once a plan that leaves such a machine alone, as a safety net. In the rerun of 305 and in the
   six new incidents the lead got it right without being sent back.

```bash
# 1000 machines on the in-memory API, a real model
.venv/bin/python -m incident_swarm live run --sim --hard --incidents 10 --seed 101 --llm deepseek \
    --web 900 --api 80 --partner 2 --standby 18 --regions iad,ewr,ord,fra
# real machines: create the lab, run incidents, stop the machines (--destroy deletes them)
.venv/bin/python -m incident_swarm live provision --web 70 --api 12 --partner 2 --standby 6 --regions iad,ewr,ord
.venv/bin/python -m incident_swarm live run --hard --incidents 6 --seed 301 --llm deepseek
.venv/bin/python -m incident_swarm live teardown
```

The API token is read from the environment or a file under `~/.config/incident-swarm`. It is never
printed, and an app-scoped token keeps a buggy caller away from every other app. Each run writes a
report per incident (ground truth, alert, signatures, verified findings, the lead's plan, every
action with its verification, the grade) plus its audit log and a summary, under `runs/`.

## Quick start

Python 3.12, no third-party packages at run time (pytest for the tests).

```bash
python3.12 -m venv .venv && .venv/bin/pip install -e . pytest
.venv/bin/python -m incident_swarm kinds
.venv/bin/python -m incident_swarm demo --kind state_lag --hosts 1000 --affected 100 --autonomy first --postmortem
.venv/bin/python -m incident_swarm demo --kind host_hardware_fault --autonomy first --postmortem
.venv/bin/python -m incident_swarm storm --kind state_lag --autonomy first
.venv/bin/python -m incident_swarm bench --tickets 40 --hosts 1000 --seed 7 --out runs/bench
```

`demo` prints one ticket report (and the postmortem draft with `--postmortem`); `storm` compares
grouped and ungrouped alerts; `bench` prints the summary below and writes `results.json`,
`summary.md`, `audit.jsonl` and `ladder.json` to `--out`. Every command takes
`--autonomy earned|first` (default `earned`).

## Bench results

```bash
python -m incident_swarm bench --tickets 40 --hosts 1000 --seed 7 --out runs/bench
```

40 tickets on a 1000-host fleet, drawn from all 12 kinds: about 10% hit a customer volume, about
20% are fleet-wide (20 to 120 hosts of one region), the rest hit 1 or 2 hosts. The scripted scouts
make a mistake on 10% of hosts (a made-up quote, or a wrong fault kind backed by real log lines). A
simulated person approves an action only if it is the right action for a truly affected host (it
judges the first proposal of each action). The ladder carries over between tickets.

| metric | `earned` | `first` |
| --- | --- | --- |
| tickets | 40 | 40 |
| diagnosis_correct_pct | 87.5 | 87.5 |
| fixed_pct | 82.5 | 82.5 |
| hosts_fixed_pct | 89.5 | 89.5 |
| resolved_without_human_pct | 12.5 | 72.5 |
| needed_approval_pct | 75 | 2.5 |
| escalated_pct | 12.5 | 12.5 |
| wrong_fixes_caught | 0 | 0 |
| claims_rejected | 17 | 17 |
| agents_mean | 6.9 | 6.9 |
| agents_max | 84 | 84 |
| llm_calls_mean | 30.3 | 30.3 |
| tokens_mean | 42,418 | 42,418 |
| human_decisions | 30 | 1 |
| human_decisions_without_ladder | 35 | 35 |
| tickets_left_for_people | 10 | 10 |
| hosts_left_for_people | 14 | 14 |
| resolved_but_not_fixed | 0 | 0 |
| llm_errors | 0 | 0 |

What it shows:

- The root cause was right in 35 of 40 tickets, and in all 15 tickets of the five platform kinds.
  The 5 wrong diagnoses are single-host tickets where the seeded scout mistakes won: no valid fix
  followed, nothing changed on the host, and each ticket went to a person.
- 17 false claims were stopped by the evidence check. No executed fix had to be rolled back in this
  run (`wrong_fixes_caught`); the canary and batch rollbacks are exercised by the tests.
- No ticket was reported as resolved while an affected host was still broken
  (`resolved_but_not_fixed`).
- 10 tickets with 14 hosts are left for a person: the 5 wrong diagnoses, 3 hardware faults (the
  host is drained; the repair and the volume machines are follow-ups), and 2 fleet-wide tickets in
  which a few hosts had an unprovable diagnosis, listed instead of guessed at.

## Cost, time and human effort

The bench reports the three numbers a business case needs:

1. **Cost per ticket** (`cost_usd_per_ticket`): prompt tokens times the input price plus
   completion tokens times the output price, summed over every LLM call of the ticket (from the
   audit log). Prices come from `--price-in` and `--price-out` in USD per million tokens; no
   vendor price is built in. The scripted brain's token counts are estimates and its default cost
   is zero. With a real model the counts come from the API's usage field, and the cost is an upper
   bound when the provider discounts cached prompt tokens.
2. **Time to resolution** (`seconds` per ticket): with a real model this is measured; with the
   scripted brain only `--sim-latency` makes it meaningful, as in the fan-out table above.
3. **Human effort** (`human_decisions` against `human_decisions_without_ladder`): approval
   questions actually asked, against one question per ticket and action if every action needed a
   person. The work the agents did not finish is counted separately (`tickets_left_for_people`,
   `hosts_left_for_people`), because it still needs a person.

`llm_errors` counts model calls that failed after the client's retries (and agents that crashed).
If it is not 0, tickets ended early, so cost and time are understated: fix the cause and rerun.

Measuring with a real model (the key is read from the macOS Keychain or the environment and never
printed):

```bash
zsh scripts/deepseek_measure.sh                  # smoke test, bench, scale in parallel and one at a time
KIND=state_lag AUTONOMY=first zsh scripts/deepseek_measure.sh deepseek 1000   # smoke test + 1000 hosts
zsh scripts/deepseek_measure.sh balance          # the account balance, free
zsh scripts/deepseek_measure.sh scripted 1000    # any of the above offline, free (dry run)
```

The script picks the peak or off-peak price, prints the account balance before and after (the
difference is the real spend), and stops after the smoke test if the balance is empty or the key
is rejected. Every ticket runs under a budget: 1 million tokens and 10 minutes in the small steps,
a token cap per affected host in the large incident. A model that talks more than expected stops
its ticket rather than draining the balance.

## Real models

- `--llm deepseek` or `--llm deepseek:<model>`: an OpenAI-compatible API with the key in
  `DEEPSEEK_API_KEY`; thinking is disabled because every turn is a short JSON reply.
- `--llm ollama:<model>`: a local model through Ollama's OpenAI-compatible endpoint.
- Rate limits, server errors and dropped connections are retried with pauses that double up to 30
  seconds. The remote API gets 7 retries, about 90 seconds in all, so a short network drop does not
  fail an agent; a longer one shows up in `llm_errors`.
- Every agent has its own conversation. The system prompts in `prompts.py` carry the JSON protocol,
  the rules, a runbook line per fault kind (symptom, the tool that confirms it, the details the
  fixer needs) and the kind-to-action table. The parser accepts what real models tend to send, such
  as numbers as details or details placed inside an evidence item, and drops what it cannot verify.
- The scripted brain measures the guardrails and the orchestration, not model quality. Diagnosis
  accuracy, cost and latency have to be measured with the model you plan to run.

## Mapping to real infrastructure

| prototype | production |
| --- | --- |
| one scout = one conversation in a thread | one agent per sandbox or micro-VM, created for the ticket and destroyed after it |
| read-only tools | read-only APIs: logs, metrics, host inventory, deploy history |
| host agent heartbeat | the per-host daemon that starts and stops customer machines |
| state replica lag | the per-host copy of cluster state that the edge proxy routes from |
| WireGuard peers `gw-<region>-N` | the host's tunnels to the region's private network gateways |
| image cache on "/" | machine images the host has pulled and keeps for the next start |
| hardware errors, placement flag | machine-check errors, and the scheduler's switch for new machines on the host |
| machines with a local volume | machines that cannot move without their data: never moved automatically |
| catalog actions with precheck, verify and rollback | playbooks with the same three steps, run by the platform rather than by the agent |
| no credentials in prompts | credentials injected outside the agent (a proxy or broker), so the agent has nothing to leak |
| JSONL audit log | the audit trail attached to the ticket |
| postmortem draft | the review document, the status page update and the incident log entry, posted by a person |
| `STOP` file | a global kill switch for the person on call |
| simulated approver | an approve button in the ticket or chat, asked once per ticket and action |

## Limitations

- In the offline fleet, hosts, faults and logs are simulated, and the platform faults are
  modelled on their symptoms, not on any vendor's code. The live lab runs on real machines, but its
  app is small, its faults come from one injector with a fixed list of kinds, and the swarm can
  only restart, start, roll back or resize machines. Real incidents are messier still.
- The scripted brain follows fixed rules and makes random mistakes at a fixed rate per host, so
  the three hypothesis scouts on one host always agree. With a real model, their different focuses
  are what should make them disagree when it matters.
- Token counts and latency are estimates unless a real model is used. Real-model numbers come
  from two offline incidents, a bench of 40 tickets and the live lab runs; the bench table below
  comes from the scripted brain.
- The live lab runs are few: they show that the flow works on real machines and with a real
  model, not an error rate. A model can still be wrong in ways no run has shown. The guardrails
  bound what a wrong decision can do (canary, verification, undo, nothing on healthy machines);
  they do not make the diagnosis right.
- Offline, one root cause per ticket: hosts with a different verified cause are reported, not
  fixed, and a second, unrelated problem on a fixed host keeps the ticket `partially_resolved`. The
  live swarm fixes every verified cause and looks again in rounds.
- `drain_host` does not model where the moved machines go or whether other hosts have room.
- Alert grouping uses region and failing checks. Two causes with the same symptom in one region
  (two ways to fill "/") land in one group; the swarm fixes the most common cause and names the
  other hosts for a person.
- Actions inside a batch run one after another; batches limit the blast radius, they do not add
  speed.
- Trust on the ladder is per action only; a real system would also scope it by service and region.
- The simulated person answers once per action, judging the action's first proposal, and that
  answer covers every host of the ticket. A real approver should see the whole host list.
- The bench checks the affected hosts only; it does not yet check that no other host changed.
- Here 1000 agents are 1000 threads in one process. In production each would be its own sandbox,
  and the model provider's rate limits decide how many can run at once.
- The token and call caps are checked when a call is charged, so with many scouts in flight a
  ticket can pass its cap by up to one call per running scout before it stops.
- The simulated person always answers, so `awaiting_approval` never appears in the bench; it is
  for a real approver who has not answered yet.
- An agent whose model call is waiting out a network drop sees `STOP` only after that call
  returns or gives up, up to about 90 seconds later. The rollout still checks `STOP` before
  every action.

## Tests and coverage

```bash
.venv/bin/python -m pytest -q        # 670 tests, under a minute
.venv/bin/python tools/cov.py        # line coverage per module, no extra packages
```

Coverage at the time of writing: 97% of lines overall; every module above 85%.

## License

MIT, see [LICENSE](LICENSE).
