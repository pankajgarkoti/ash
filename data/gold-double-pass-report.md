# gold double-pass report (29 Nov 2026)

Four independent blind agents relabelled all 3,297 gold lines without seeing the first-pass labels.

| metric | value |
|---|---:|
| total lines | 3297 |
| agreement | 2934 (89.0%) |
| disagreements | 363 |
| query/command-only agreement | 328/328 (100.0%) |

## Blind label counts

| label | first pass | blind pass |
|---|---:|---:|
| excluded | 2482 | 2744 |
| mixed | 356 | 193 |
| query | 259 | 176 |
| command | 172 | 169 |
| out_of_scope | 28 | 15 |

## Disagreement pairs

| first → blind | n |
|---|---:|
| mixed → excluded | 214 |
| query → excluded | 52 |
| query → mixed | 47 |
| out_of_scope → excluded | 14 |
| excluded → mixed | 13 |
| mixed → query | 12 |
| command → mixed | 4 |
| excluded → query | 3 |
| excluded → out_of_scope | 2 |
| out_of_scope → query | 1 |
| mixed → command | 1 |

## Genuine owner decisions (query/command disagreements)

These are the load-bearing conflicts. Mixed/excluded differences can be resolved by a third-agent tie-break later; these cannot.

