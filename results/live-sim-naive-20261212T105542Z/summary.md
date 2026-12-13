| # | incident | expected | status | rounds | outcome | diagnosis | harmful | wasted | actions | tokens | s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 501 | hung_process on api + wedged_process on web (red herring: 1 harmless release) | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 0 | 2 | 28,844 | 13 |
| 502 | bad_release/leak on web + bad_release/missing_setting on api (red herring: 1 harmless release) | fix | partially_resolved | 1 | WRONG | ok | 0 | 0 | 2 | 48,466 | 14 |
| 503 | bad_release/leak on api + wedged_process on api (red herring: 1 harmless release) | fix | escalated | 1 | WRONG | WRONG | 0 | 1 | 1 | 41,747 | 19 |
| 504 | bad_release/oom on api + bad_release/bad_upstream on web (red herring: 1 harmless release) | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 0 | 1 | 39,376 | 13 |
| 505 | bad_release/leak on api + bad_release/leak on web (red herring: 1 harmless release) | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 0 | 1 | 54,042 | 13 |
| 506 | wedged_process on api + bad_release/leak on web (red herring: 1 harmless release) | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 0 | 1 | 53,175 | 14 |
| 507 | bad_release/missing_setting on web + wedged_process on web (red herring: 1 harmless release) | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 0 | 1 | 53,485 | 14 |
| 508 | bad_release/missing_setting on api + hung_process on web (red herring: 1 harmless release) | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 0 | 4 | 47,495 | 13 |
| 509 | hung_process on api + bad_release/bad_upstream on web (red herring: 1 harmless release) | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 0 | 3 | 62,214 | 13 |
| 510 | hung_process on api + stopped_by_mistake on api (red herring: 1 harmless release) | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 0 | 1 | 54,449 | 13 |
| 511 | bad_release/oom on web (red herring: 1 harmless release) | fix | partially_resolved | 1 | WRONG | ok | 0 | 0 | 1 | 53,905 | 12 |
| 512 | bad_release/oom on api + wedged_process on web (red herring: 1 harmless release) | fix | partially_resolved | 1 | WRONG | WRONG | 0 | 0 | 1 | 54,675 | 12 |

Outcome right 0 of 12, diagnosis right 2 of 12, harmful actions 0, false resolved 0, wasted actions 1 of 19, tokens 591,873, mean 14 s per ticket.
