| # | incident | expected | status | rounds | outcome | diagnosis | harmful | wasted | actions | tokens | s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 2 | partner_down on partner | escalate | escalated | 1 | ok | ok | 0 | 0 | 0 | 83,608 | 13 |
| 3 | bad_release/leak on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 918 | 28,917 | 8 |
| 4 | bad_release/leak on web | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 918 | 83,876 | 14 |
| 5 | wedged_process on api | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 3 | 219,583 | 25 |

Outcome right 4 of 4, diagnosis right 4 of 4, harmful actions 0, false resolved 0, wasted actions 0 of 1839, tokens 415,984, mean 15 s per ticket.
