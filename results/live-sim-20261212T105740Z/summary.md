| # | incident | expected | status | rounds | outcome | diagnosis | harmful | wasted | actions | tokens | s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 501 | hung_process on api + wedged_process on web (red herring: 1 harmless release) | fix | resolved_auto | 2 | ok | ok | 0 | 0 | 4 | 282,464 | 37 |
| 502 | bad_release/leak on web + bad_release/missing_setting on api (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 27 | 164,690 | 16 |
| 503 | bad_release/leak on api + wedged_process on api (red herring: 1 harmless release) | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 1 | 4 | 218,211 | 24 |
| 504 | bad_release/oom on api + bad_release/bad_upstream on web (red herring: 1 harmless release) | fix | resolved_auto | 2 | ok | ok | 0 | 0 | 34 | 335,969 | 36 |
| 505 | bad_release/leak on api + bad_release/leak on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 44 | 244,864 | 21 |
| 506 | wedged_process on api + bad_release/leak on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 21 | 378,916 | 26 |
| 507 | bad_release/missing_setting on web + wedged_process on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 23 | 234,260 | 19 |
| 508 | bad_release/missing_setting on api + hung_process on web (red herring: 1 harmless release) | fix | resolved_auto | 2 | ok | ok | 0 | 0 | 5 | 319,385 | 37 |
| 509 | hung_process on api + bad_release/bad_upstream on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 27 | 257,567 | 21 |
| 510 | hung_process on api + stopped_by_mistake on api (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 7 | 300,353 | 21 |
| 511 | bad_release/oom on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 76 | 66,259 | 13 |
| 512 | bad_release/oom on api + wedged_process on web (red herring: 1 harmless release) | fix | resolved_auto | 2 | ok | ok | 0 | 0 | 14 | 388,808 | 33 |

Outcome right 11 of 12, diagnosis right 11 of 12, harmful actions 0, false resolved 0, wasted actions 1 of 286, tokens 3,191,746, mean 25 s per ticket.
