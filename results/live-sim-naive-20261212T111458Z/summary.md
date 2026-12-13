| # | incident | expected | status | rounds | outcome | diagnosis | harmful | wasted | actions | tokens | s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 601 | bad_release/leak on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 6 | 22,130 | 10 |
| 602 | bad_release/port on api | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 3 | 26,256 | 11 |
| 603 | bad_release/leak on api (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 1 | 11,867 | 6 |
| 604 | bad_release/port on api | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 2 | 30,143 | 9 |
| 605 | bad_release/missing_setting on api + bad_release/leak on web | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 6 | 47,570 | 12 |
| 606 | stopped_by_mistake on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 1 | 40,488 | 9 |
| 607 | stopped_by_mistake on web + hung_process on web (red herring: 1 harmless release) | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 0 | 1 | 48,283 | 12 |
| 608 | bad_release/leak on web + wedged_process on api | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 0 | 2 | 47,598 | 12 |
| 609 | wedged_process on api (red herring: 1 harmless release) | fix | escalated | 1 | WRONG | WRONG | 0 | 0 | 0 | 46,167 | 12 |
| 610 | bad_release/port on api + wedged_process on web | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 0 | 3 | 50,794 | 12 |
| 611 | hung_process on api + stopped_by_mistake on web | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 0 | 3 | 57,502 | 12 |
| 612 | partner_revoked on partner (red herring: 1 harmless release) | escalate | escalated | 1 | ok | ok | 0 | 0 | 0 | 37,197 | 11 |
| 613 | bad_release/leak on web | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 6 | 25,714 | 9 |
| 614 | bad_release/missing_setting on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 3 | 32,340 | 9 |

Outcome right 9 of 14, diagnosis right 9 of 14, harmful actions 0, false resolved 0, wasted actions 0 of 37, tokens 524,049, mean 10 s per ticket.
