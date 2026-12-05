# Run reports

Every number in the README's live-lab and real-model tables comes from one of these folders. They
are copied from `runs/` as the tool wrote them. The only change: the lab's app name is replaced
with `swarm-lab-REDACTED`. The `fdaa:` addresses in the 1000-machine runs are made up by the
in-memory API.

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
| Measured with a real model: one host, and 1000 of 8000 hosts | `deepseek-20261203T154815Z` |
| Bench of 40 tickets with a real model | `deepseek-20261203T192949Z` |
