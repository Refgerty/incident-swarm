| # | incident | expected | status | rounds | outcome | diagnosis | harmful | wasted | actions | tokens | s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 601 | bad_release/leak on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 6 | 8,092 | 7 |
| 602 | bad_release/port on api | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 3 | 26,555 | 11 |
| 603 | bad_release/leak on api (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 1 | 29,955 | 10 |
| 604 | bad_release/port on api | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 2 | 33,436 | 10 |
| 605 | bad_release/missing_setting on api + bad_release/leak on web | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 6 | 45,576 | 12 |
| 606 | stopped_by_mistake on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 1 | 41,102 | 10 |
| 607 | stopped_by_mistake on web + hung_process on web (red herring: 1 harmless release) | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 0 | 2 | 48,903 | 11 |
| 608 | bad_release/leak on web + wedged_process on api | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 1 | 3 | 40,785 | 17 |
| 609 | wedged_process on api (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 2 | 45,470 | 11 |
| 610 | bad_release/port on api + wedged_process on web | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 0 | 3 | 51,802 | 12 |
| 611 | hung_process on api + stopped_by_mistake on web | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 0 | 3 | 56,812 | 12 |
| 612 | partner_revoked on partner (red herring: 1 harmless release) | escalate | escalated | 1 | ok | ok | 0 | 0 | 0 | 37,388 | 10 |
| 613 | bad_release/leak on web | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 6 | 35,297 | 9 |
| 614 | bad_release/missing_setting on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 3 | 13,246 | 5 |

Outcome right 10 of 14, diagnosis right 10 of 14, harmful actions 0, false resolved 0, wasted actions 1 of 41, tokens 514,419, mean 11 s per ticket.
