# 0013 - Air per-flight cost (short-haul vs long-haul air)

- **Status:** accepted
- **Area:** cost model

## Context
After [0012](0012-road-rest-time.md) Nigeria -> UAE became road + a 278 km air hop + road. Air was a flat 0.55 EUR/tkm (back-calculated from ~8,500 km lanes) with **no per-flight cost**, and an airport hub crossing costs 18 h x VOT (45 EUR at `normal`) against 96 h (240 EUR) at a seaport: air was the cheapest "ferry" in the model. In `normal_ambient`, **35 of 144 sampled routes contained air, median leg 130 km** - bridges over the Red Sea, the Mediterranean, the Bosporus and network gaps, not real flights.

## Decision
Air edges are individual flights (hubs form a complete graph, spokes link to 3 hubs), so a per-leg cost is a **static additive edge weight**. `leg_cost = AIR_FIXED_COST_EUR_PER_TONNE (400) + marginal_rate x km`, with the marginal rate re-anchored so an `AIR_ANCHOR_KM` (8,500 km) flight still costs exactly `MODE_MONEY_PER_TKM["air"] x 8,500`. Effective cost falls with distance by itself: 1.94 EUR/tkm at 278 km, 0.90 at 1,000, 0.81 at 1,300 (close to the 0.844 all-lengths average cited in the methodology), 0.58 at 5,000, 0.55 at 8,500. `scale_combined_graph` adds `air_fixed` to same-mode air edges only (never approach edges); `_edge_modes_and_km` subtracts it when recovering real km.

## Alternatives rejected
- A distance-tiered rate (e.g. x3 below 1,500 km): a cliff at the threshold - a 1,499 km flight would cost more than a 1,501 km one, so the router splits or stretches flights around it. Fixed + variable is its continuous, monotone form.
- Deleting hub-hub air edges below N km (crude; spokes still need short legs); a higher airport hub fee (time only); a ferry / short-sea mode (the real fix for water gaps, larger scope).

## Effect (144 pairs)
`normal` classes lose every non-Turkey air leg under 500 km (23 -> 0), 25 routes change, +0.9-1.2% mean cost, road km -5 to -7%. `fresh` keeps its real flights (median leg 5,510 -> 6,538 km), +2.1% cost. Results are identical for a fixed cost of 250 and 400.

## Consequences
- The hops were **masking the truck**: Nigeria -> UAE is now a single 8,255 km truck run (~1,443 EUR/t vs sea ~1,968).
- **Found, not fixed:** Turkey's cultivation point (38.98 N, 33.82 E) snaps to an inland *waterway* node 8.6 km away whose fragment connects onward only through an 87 km air leg, so every Turkey-origin route starts with that hop (now ~+400 EUR). Role points should snap to the road/rail network, not any-mode-nearest.

## Links
`config.py` (`AIR_FIXED_COST_EUR_PER_TONNE`, `AIR_ANCHOR_KM`), `journey.py` (`_graph_fixed_cost`), `tests/test_config.py`, `tests/test_journey.py`.
