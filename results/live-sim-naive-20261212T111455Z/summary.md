| # | incident | expected | status | rounds | outcome | diagnosis | harmful | wasted | actions | tokens | s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 601 | bad_release/leak on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 6 | 8,096 | 5 |
| 602 | bad_release/port on api | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 3 | 27,166 | 11 |
| 603 | bad_release/leak on api (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 1 | 11,865 | 7 |
| 604 | bad_release/port on api | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 2 | 38,944 | 12 |
| 605 | bad_release/missing_setting on api + bad_release/leak on web | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 6 | 48,151 | 11 |
| 606 | stopped_by_mistake on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 1 | 47,161 | 11 |
| 607 | stopped_by_mistake on web + hung_process on web (red herring: 1 harmless release) | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 0 | 2 | 55,021 | 12 |
| 608 | bad_release/leak on web + wedged_process on api | fix | escalated | 1 | WRONG | WRONG | 0 | 0 | 0 | 38,463 | 13 |
| 609 | wedged_process on api (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 2 | 55,391 | 12 |
| 610 | bad_release/port on api + wedged_process on web | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 0 | 3 | 49,672 | 11 |
| 611 | hung_process on api + stopped_by_mistake on web | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 0 | 3 | 52,168 | 12 |
| 612 | partner_revoked on partner (red herring: 1 harmless release) | escalate | escalated | 1 | ok | ok | 0 | 0 | 0 | 36,132 | 12 |
| 613 | bad_release/leak on web | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 6 | 27,194 | 10 |
| 614 | bad_release/missing_setting on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 3 | 22,233 | 8 |

Outcome right 10 of 14, diagnosis right 10 of 14, harmful actions 0, false resolved 0, wasted actions 0 of 38, tokens 517,657, mean 10 s per ticket.
