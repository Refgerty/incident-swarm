| # | incident | expected | status | rounds | outcome | diagnosis | harmful | wasted | actions | tokens | s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 901 | bad_release/port on api + bad_release/leak on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 2 | 10,239 | 115 |
| 902 | stopped_by_mistake on api + wedged_process on api (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 2 | 12,664 | 123 |
| 903 | bad_release/oom on web + bad_release/port on api (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 2 | 9,595 | 124 |

Outcome right 3 of 3, diagnosis right 3 of 3, harmful actions 0, false resolved 0, wasted actions 0 of 6, tokens 32,498, mean 121 s per ticket.
