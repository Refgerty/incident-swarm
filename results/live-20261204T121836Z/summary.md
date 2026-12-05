| # | incident | expected | status | rounds | outcome | diagnosis | harmful | wasted | actions | tokens | s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 307 | hung_process on api + stopped_by_mistake on api (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 6 | 317,704 | 155 |
| 308 | bad_release/bad_upstream on api + stopped_by_mistake on web (red herring: 1 harmless release) | fix | resolved_auto | 2 | ok | ok | 0 | 0 | 30 | 417,150 | 407 |
| 309 | bad_release/leak on web + bad_release/bad_upstream on api (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 80 | 254,615 | 233 |
| 310 | bad_release/port on web + hung_process on api (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 79 | 220,861 | 243 |
| 311 | wedged_process on api + hung_process on web (red herring: 1 harmless release) | fix | resolved_auto | 2 | ok | ok | 0 | 0 | 4 | 379,696 | 345 |
| 312 | hung_process on api + wedged_process on web (red herring: 1 harmless release) | fix | resolved_auto | 2 | ok | ok | 0 | 0 | 4 | 495,768 | 355 |

Outcome right 6 of 6, diagnosis right 6 of 6, harmful actions 0, false resolved 0, wasted actions 0 of 203, tokens 2,085,794, mean 290 s per ticket.
