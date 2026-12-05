| # | incident | expected | status | outcome | diagnosis | harmful | wasted | actions | tokens | s |
|---|---|---|---|---|---|---|---|---|---|---|
| 201 | bad_release/leak on api + bad_release/oom on web (red herring: 1 harmless release) | fix | resolved_auto | ok | ok | 0 | 0 | 2 | 115,037 | 257 |
| 202 | wedged_process on api + hung_process on web (red herring: 1 harmless release) | fix | partially_resolved | WRONG | WRONG | 0 | 0 | 1 | 234,676 | 211 |
| 203 | bad_release/bad_upstream on api (red herring: 1 harmless release) | fix | no_action_needed | WRONG | ok | 0 | 0 | 0 | 208,263 | 86 |
| 204 | bad_release/leak on web (red herring: 1 harmless release) | fix | resolved_auto | ok | ok | 0 | 0 | 2 | 66,331 | 123 |
| 205 | bad_release/oom on web + bad_release/bad_upstream on api (red herring: 1 harmless release) | fix | escalated | WRONG | ok | 0 | 0 | 0 | 161,425 | 171 |

Outcome right 2 of 5, diagnosis right 4 of 5, harmful actions 0, false resolved 0, wasted actions 0 of 5, tokens 785,732, mean 170 s per ticket.
