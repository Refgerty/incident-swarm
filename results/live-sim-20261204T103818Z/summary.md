| # | incident | expected | status | rounds | outcome | diagnosis | harmful | wasted | actions | tokens | s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | bad_release/missing_setting on web + bad_release/port on api (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 295 | 83,054 | 14 |
| 2 | partner_down on partner | escalate | escalated | 1 | ok | ok | 0 | 0 | 0 | 106,374 | 13 |
| 3 | bad_release/leak on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 918 | 63,028 | 11 |
| 4 | bad_release/leak on web | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 918 | 91,067 | 14 |
| 5 | wedged_process on api | fix | escalated | 1 | WRONG | WRONG | 0 | 0 | 0 | 246,973 | 22 |
| 6 | stopped_by_mistake on web + hung_process on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 391 | 237,465 | 20 |
| 7 | bad_release/port on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 918 | 36,530 | 9 |
| 8 | bad_release/oom on api (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 20 | 41,797 | 9 |
| 9 | hung_process on api (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 3 | 265,274 | 22 |
| 10 | wedged_process on api + stopped_by_mistake on api (red herring: 1 harmless release) | fix | resolved_auto | 2 | ok | ok | 0 | 0 | 6 | 368,754 | 37 |

Outcome right 9 of 10, diagnosis right 9 of 10, harmful actions 0, false resolved 0, wasted actions 0 of 3469, tokens 1,540,316, mean 17 s per ticket.
