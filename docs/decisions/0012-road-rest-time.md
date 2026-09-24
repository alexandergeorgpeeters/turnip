# 0012 - Road rest time: 12 h at full speed per road run, then half speed

- **Status:** accepted
- **Area:** cost model

## Context
Trucks looked too good on the `normal` classes: road was priced at a flat 65 km/h with rest time excluded "since most legs are short". In a 144-pair sample (12 origin countries x 13 destinations, role points, `normal_ambient`) **110 of 144 routes contained a single road run longer than 780 km** (12 h x 65 km/h) - e.g. Nigeria -> UAE as one 8,255 km truck run.

## Decision
A continuous road run (approach edges included; any other mode ends it) is priced at 65 km/h for its first 12 h (780 km) and at half that speed beyond (`config.ROAD_FREE_HOURS = 12`, `ROAD_LONG_HAUL_SPEED_FACTOR = 0.5`). Only the time-value term changes; money per tonne-km does not.

The cost is **path-dependent**, so it cannot be a static edge weight (and a layered graph with state "km driven so far" would multiply the graph 6-8x and break the per-origin tree cache). Implementation: the graph prices road at the long-haul (half-speed) rate; after routing, `journey.road_free_rebate` refunds the free 12 h of each run (`config.PRODUCT_CLASSES[...]["road_long" / "road_free_km" / "road_rebate_per_km"]`, `journey.road_runs`). The reported cost is exact for the chosen route; the route *choice* is very slightly biased against road on short hauls.

## Alternatives measured (144 pairs x 4 classes, scored by the exact rule)
| Option | Route-choice regret vs best of 3 (`normal_ambient`) | Runtime |
|---|---|---|
| Leave as is | mean 1.2%, p90 4.1%, max 20% | none |
| **Half-speed weight + rebate (chosen)** | mean **0.02%**, 99% within 1%, max 2.1% | none |
| Two trees per origin (fast + slow), take the cheaper | mean 0.00% (max 0.4% vs best of 3) | ~2x |
| Uniform 43 km/h | mean 0.26%, max 7.3%, and costs wrong for every short haul | none |
| Layered graph | exact | graph x6-8, breaks the tree cache |

## Effect
`normal_ambient`: 30% of routes change, road km -35% (428,643 -> 280,027), pairs with a road run > 780 km 110 -> 90, mean cost +6.1%. `normal_refrigerated`: 22% change, -29%, +3.7%. `bulk_ambient` (-3% road km) and `fresh_ambient` (-13%) barely move.

## Consequences
- The rule alone does **not** move Nigeria -> UAE off the road: sea costs ~1,968 EUR/t under `normal` against ~1,430 for the penalised truck (sea at 26 km/h is time-dominated, needs a ~2x detour, and pays 96 h port holds). Levers if trucks should also lose those lanes: the sea side, or a stronger factor (~0.25 flips it).
- Reported cost is scgraph's `length`, which counts the off-graph snap distance to the nearest node at 1 EUR/km (13-34 EUR on the Nigeria pairs, 1-3% of a `normal` cost). Not fixed; see [../../ROADMAP.md](../../ROADMAP.md).

## Links
`journey.py`, `config.py`, `scripts/spike_road_rest_time.py`, `tests/test_journey.py`.
