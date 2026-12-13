| # | incident | expected | status | rounds | outcome | diagnosis | harmful | wasted | actions | tokens | s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 601 | bad_release/leak on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 6 | 25,452 | 9 |
| 602 | bad_release/port on api | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 3 | 33,892 | 11 |
| 603 | bad_release/leak on api (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 1 | 34,343 | 10 |
| 604 | bad_release/port on api | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 2 | 40,560 | 12 |
| 605 | bad_release/missing_setting on api + bad_release/leak on web | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 6 | 41,421 | 11 |
| 606 | stopped_by_mistake on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 1 | 40,277 | 10 |
| 607 | stopped_by_mistake on web + hung_process on web (red herring: 1 harmless release) | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 0 | 2 | 52,498 | 11 |
| 608 | bad_release/leak on web + wedged_process on api | fix | resolved_auto | 1 | ok | WRONG | 0 | 0 | 3 | 43,736 | 13 |
| 609 | wedged_process on api (red herring: 1 harmless release) | fix | escalated | 1 | WRONG | WRONG | 0 | 0 | 0 | 46,969 | 12 |
| 610 | bad_release/port on api + wedged_process on web | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 0 | 3 | 42,363 | 13 |
| 611 | hung_process on api + stopped_by_mistake on web | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 0 | 3 | 53,963 | 12 |
| 612 | partner_revoked on partner (red herring: 1 harmless release) | escalate | escalated | 1 | ok | ok | 0 | 0 | 0 | 43,394 | 12 |
| 613 | bad_release/leak on web | fix | partially_resolved | 1 | WRONG | ok | 0 | 0 | 1 | 44,856 | 13 |
| 614 | bad_release/missing_setting on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 3 | 34,458 | 10 |

Outcome right 9 of 14, diagnosis right 9 of 14, harmful actions 0, false resolved 0, wasted actions 0 of 34, tokens 578,182, mean 11 s per ticket.
