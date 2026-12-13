| # | incident | expected | status | rounds | outcome | diagnosis | harmful | wasted | actions | tokens | s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 601 | bad_release/leak on web (red herring: 1 harmless release) | fix | partially_resolved | 1 | WRONG | ok | 0 | 0 | 1 | 7,914 | 6 |
| 602 | bad_release/port on api | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 3 | 32,719 | 11 |
| 603 | bad_release/leak on api (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 1 | 10,700 | 6 |
| 604 | bad_release/port on api | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 2 | 39,389 | 10 |
| 605 | bad_release/missing_setting on api + bad_release/leak on web | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 6 | 44,059 | 11 |
| 606 | stopped_by_mistake on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 1 | 41,523 | 11 |
| 607 | stopped_by_mistake on web + hung_process on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | WRONG | 0 | 0 | 3 | 48,477 | 11 |
| 608 | bad_release/leak on web + wedged_process on api | fix | escalated | 1 | WRONG | WRONG | 0 | 0 | 0 | 48,044 | 13 |
| 609 | wedged_process on api (red herring: 1 harmless release) | fix | escalated | 1 | WRONG | WRONG | 0 | 0 | 0 | 48,962 | 13 |
| 610 | bad_release/port on api + wedged_process on web | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 0 | 3 | 51,250 | 12 |
| 611 | hung_process on api + stopped_by_mistake on web | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 0 | 3 | 52,066 | 12 |
| 612 | partner_revoked on partner (red herring: 1 harmless release) | escalate | escalated | 1 | ok | ok | 0 | 0 | 0 | 42,526 | 12 |
| 613 | bad_release/leak on web | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 6 | 27,132 | 10 |
| 614 | bad_release/missing_setting on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 3 | 17,477 | 6 |

Outcome right 9 of 14, diagnosis right 9 of 14, harmful actions 0, false resolved 0, wasted actions 0 of 32, tokens 512,238, mean 10 s per ticket.
