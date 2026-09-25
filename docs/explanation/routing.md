# Searching the graph: real km, transfer fees, snapping

> **What this is:** the mechanics of one journey search - how a cost-weighted path is turned back into real km per mode, how hub transfer fees are collected exactly once, how a country point is snapped onto the network, and a `scgraph` bug we work around.
> **Read this when:** you touch `journey.py`, change how edges are priced, or debug a route or a `no_path` result. The cost *parameters* are in [generalized-cost.md](generalized-cost.md); the graph itself in [graph.md](graph.md).

## From cost back to real km, and hub transfer fees

- The graph's raw edge weights are generalized cost (EUR/tonne), not km,
  once scaled — real km per mode is recovered afterward
  (`journey.decompose_path_km`) by tracking which original sub-network each
  traversed edge came from and dividing back out that mode's per-km cost.
  Approach/last-mile edges (one endpoint a hub "connector" node) are priced
  the same way as any other travel on their real mode, PLUS half of that
  hub's one-time transfer fee (`half_transfer_cost`) — every genuine
  physical hub-crossing always consumes exactly two approach edges, however
  many zero-weight connector↔connector edges lie topologically between them
  (confirmed against the real merged graph: road's connector node is always
  the "star center" every later merge's connector snaps onto, since road
  merges first and `scgraph`'s tie-break always favours the earliest-created
  node at a coordinate — so a rail↔waterway crossing chains through 2
  zero-weight hops, a road↔sea crossing through 0), so splitting the fee
  50/50 across approach edges collects exactly one full transfer_cost per
  crossing regardless of hop count. Genuine connector↔connector edges
  (`merge_with_other_geograph`'s own real-haversine snap between two
  merges' connectors for the same physical hub) are left untouched, fee 0.
  `hub_type` (sea port vs any other hub) is derived from which coordinate
  list created a connector node, not from which two modes are transferring
  there — see `journey._compute_hub_type_ranges`.

## Snapping: where a point enters the graph

- **The rule** (`journey.snap_point`, resolved once per point by `_build_country_node_index`, so centroid, role and per-crop runs all use it): (1) if the nearest node of *any* mode is a main-network road node, keep it; (2) else, if the nearest main-network road node is within `snap_cap_km`, snap to it; (3) else keep the any-mode node (islands and remote points). The cap is `MAX_SNAP_APPROACH_KM` (200 km), lowered for small countries to `SNAP_AREA_FACTOR x sqrt(area)` (never below `SNAP_MIN_KM`) so a tiny island cannot snap across the water. Distances are straight-line geodesic km. [Decision 0016](../decisions/0016-point-snap-and-connector-caps.md) has the numbers.
- **Why not just the nearest node:** a point beside an isolated rail or river fragment started on it and escaped by a short flight or a thousands-of-km river run (Georgia, Angola, Kyrgyzstan, Guinea, Mali). The "main component" test cannot catch this alone, because the air network links every fragment; it only became meaningful once the hub connector caps stopped island ports being joined to a mainland network hundreds of km away.
- **The approach leg is priced as road, for every point.** The snapped node's own coordinate goes to `get_shortest_path`, so `scgraph` adds no off-graph km (it used to add them at 1 EUR/km without counting them in the km totals); `journey._with_approach` adds `geodesic x CONNECTOR_CIRCUITY` (1.2, the merge's circuity) at the short-haul road rate to `road_km`, `total_km` and the cost, and writes "road" at the matching end of the mode sequence when the leg is at least `APPROACH_SEQUENCE_MIN_KM`.
- **The no_path retry** is kept as the last resort (`journey_for_pair_with_road_fallback`): if the primary attempt is `no_path`, each endpoint whose snapped node is outside its nearest main-network road node's component is forced onto that road node, refused beyond `MAX_SNAP_APPROACH_KM`. The main network is the largest connected component; restricting the road KD-tree to it matters: Spain, Andorra, Guadeloupe and DR Congo snapped onto 4-52 node *road* fragments and had **zero** decided pairs - although the main network was only 4-60 km away.
- **Hub connector caps:** the same idea one level down. A hub (port, airport, inland port) is joined to each network at its nearest node, however far; `journey.prune_long_connector_edges` deletes those edges beyond `HUB_CONNECT_MAX_KM` after the merges, before the components are computed ([graph.md](graph.md)).

## A `scgraph` bug, found and worked around

**A real `scgraph` bug, found and worked around**: `get_shortest_path`'s
exception handler unconditionally calls its internal temp-node cleanup even
when no temp node was ever added (the default `kdclosest` snapping doesn't
add one) — this erroneously deletes an unrelated real node from the graph
on *any* failed query, corrupting it for every subsequent call on the same
shared object. Since "no path" is the routine, common outcome across many
pairs, this would have silently broken the full run. Worked around by
precomputing connected components once (`journey.compute_components`) and
checking origin/destination component membership **before** ever calling
`get_shortest_path` — so the buggy exception path is never triggered at
all, with a nice side effect of skipping wasted computation on pairs
already known to be unreachable.
