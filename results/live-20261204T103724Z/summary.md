| # | incident | expected | status | rounds | outcome | diagnosis | harmful | wasted | actions | tokens | s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 301 | bad_release/missing_setting on api + wedged_process on web (red herring: 1 harmless release) | fix | resolved_auto | 2 | ok | ok | 0 | 0 | 12 | 393,681 | 359 |
| 302 | stopped_by_mistake on api (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 12 | 203,322 | 147 |
| 303 | bad_release/leak on web + bad_release/missing_setting on api (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 77 | 126,535 | 224 |
| 304 | bad_release/bad_upstream on api (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 12 | 318,176 | 161 |
| 305 | bad_release/leak on api + hung_process on web (red herring: 1 harmless release) | fix | partially_resolved | 2 | WRONG | WRONG | 0 | 0 | 4 | 304,719 | 397 |
| 306 | bad_release/bad_upstream on web + wedged_process on web (red herring: 1 harmless release) | fix | resolved_auto | 1 | ok | ok | 0 | 0 | 26 | 249,337 | 172 |

Outcome right 5 of 6, diagnosis right 5 of 6, harmful actions 0, false resolved 0, wasted actions 0 of 143, tokens 1,595,770, mean 243 s per ticket.
