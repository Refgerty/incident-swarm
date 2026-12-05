| # | incident | expected | status | rounds | outcome | diagnosis | harmful | wasted | actions | tokens | s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 101 | hung_process on web + wedged_process on api (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 3 | 156,772 | 22 |
| 102 | bad_release/bad_upstream on api + hung_process on api (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 32 | 117,742 | 14 |
| 103 | stopped_by_mistake on api + bad_release/missing_setting on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 233 | 142,515 | 21 |
| 104 | stopped_by_mistake on web + wedged_process on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 55 | 168,897 | 14 |
| 105 | stopped_by_mistake on api + bad_release/oom on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 305 | 216,419 | 22 |
| 106 | hung_process on api + stopped_by_mistake on api (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 17 | 219,793 | 27 |
| 107 | bad_release/port on api + bad_release/missing_setting on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 358 | 155,594 | 15 |
| 108 | bad_release/missing_setting on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 918 | 54,791 | 9 |
| 109 | bad_release/bad_upstream on api + hung_process on web (red herring: 1 harmless release) | fix | resolved_auto | 2 | ok | ok | 0 | 0 | 83 | 356,916 | 36 |
| 110 | stopped_by_mistake on api + wedged_process on web (red herring: 1 harmless release) | fix | resolved_auto | 2 | ok | ok | 0 | 0 | 6 | 365,263 | 37 |

Outcome right 10 of 10, diagnosis right 10 of 10, harmful actions 0, false resolved 0, wasted actions 0 of 2010, tokens 1,954,702, mean 22 s per ticket.
