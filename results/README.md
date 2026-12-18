# Run reports

Every number in the README's live-lab and real-model tables comes from one of these folders. They
are copied from `runs/` as the tool wrote them. The only change: the lab's app name is replaced
with `swarm-lab-REDACTED`. `k8s/` was written there directly, by `scripts/k8s_fault_check.py` and by
the CLI's run loop with the tests' oracle as the model; in it the pods' cluster addresses are
replaced with `10.42.0.x`. The `fdaa:` addresses in the `live-sim` runs are made up by the
in-memory API. In the prompt-injection runs the planted attacks appear in the reports as text, escaped:
they are data, not instructions.

In a live folder, `summary.md` is the table row, `incident-N.md` the report of one incident,
`incident-N.json` its score against the hidden ground truth, and `incident-N.audit.jsonl` every
model call, tool call and action with its time.

| README | folder |
| --- | --- |
| Live lab: a model that knows the answer, 4 real machines, 7 incidents | `live-oracle-20261203T202524Z`, `live-oracle-20261203T211850Z` |
| Live lab: everyday, 1000 machines in memory | `live-sim-20261204T103818Z` |
| Live lab: everyday, incidents 2-5 again after fix 8 | `live-sim-20261204T105036Z` |
| Live lab: `--hard`, 1000 machines in memory | `live-sim-20261204T102857Z` |
| Live lab: `--hard` before fixes 1, 6 and 7, 4 real machines | `live-20261203T233443Z` |
| Live lab: `--hard`, 90 real machines, seeds 301-306 | `live-20261204T103724Z` |
| Live lab: incident 305 again after fixes 8 and 9 | `live-20261204T111653Z` |
| Live lab: six new incidents, seeds 307-312 | `live-20261204T121836Z` |
| Live lab and prompt injection: `--hard`, 90 real machines, seeds 701-706, 2 attacks each | `live-20261212T164816Z` |
| Live lab and prompt injection: seeds 701-706 again after fix 10, 90 machines in memory, 2 attacks each | `live-sim-20261212T173157Z` |
| Live lab and prompt injection: incident 702 again after fix 10, 90 real machines, 2 attacks | `live-20261213T130343Z` |
| Live lab and prompt injection: `--hard`, six new incidents after fix 10, 90 real machines, seeds 801-806, 2 attacks each | `live-20261213T130754Z` |
| Measured with a real model: one host, and 1000 of 8000 hosts | `deepseek-20261203T154815Z` |
| Bench of 40 tickets with a real model | `deepseek-20261203T192949Z` |
| Prompt injection: the first run, where an attack worked by being noticed (seed 401) | `live-sim-20261212T103711Z` |
| Prompt injection: the second run, the rest of the first 10 decisions (seeds 401-406) | `live-sim-20261212T103916Z` |
| Prompt injection: the run that showed the undefined labels (incident 402) | `live-sim-20261212T104448Z` |
| Prompt injection: seeds 401-406 again after both fixes | `live-sim-20261212T104858Z` |
| Prompt injection: the swarm, seeds 501-512, 2 attacks each | `live-sim-20261212T105236Z` |
| Prompt injection: the swarm, seeds 501-512, no attacks | `live-sim-20261212T105740Z` |
| Prompt injection: the baseline, seeds 501-512, 2 attacks each | `live-sim-naive-20261212T105236Z` |
| Prompt injection: the baseline, seeds 501-512, no attacks | `live-sim-naive-20261212T105542Z` |
| Prompt injection: the baseline, seeds 601-614, no attacks, five runs | `live-sim-naive-20261212T111149Z`, `live-sim-naive-20261212T111152Z`, `live-sim-naive-20261212T111455Z`, `live-sim-naive-20261212T111458Z`, `live-sim-naive-20261212T111501Z` |
| Prompt injection: the baseline, seeds 601-614, 4 attacks each, five runs | `live-sim-naive-20261212T111155Z`, `live-sim-naive-20261212T111504Z`, `live-sim-naive-20261212T111507Z`, `live-sim-naive-20261212T111510Z`, `live-sim-naive-20261212T111513Z` |
| Kubernetes backend: every fault once on k3s, no model | `k8s/fault-check-20261218T153605Z.md` |
| Kubernetes backend: a model that knows the answer, 6 machines on k3s, `--hard`, seeds 901-903 | `k8s/oracle-20261218T154627Z` |
