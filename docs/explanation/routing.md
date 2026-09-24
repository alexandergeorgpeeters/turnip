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

## Snapping and the road fallback

- **Road-specific fallback**: centroid-snapping normally picks the single
  geometrically-nearest node across *all* modes, which can land on an
  isolated fragment of a sparser network (rail especially) even when a
  well-connected road option sits right next to it — confirmed on a real
  pair, Australia↔New Zealand, where both centroids' nearest-any-mode node
  was an isolated rail fragment despite both countries having real,
  well-connected ports. When the primary attempt fails, `journey.py` retries
  by forcing each endpoint that snapped outside the main network onto its
  nearest **main-network road** node (adding the real haversine "approach"
  distance) before giving up. The main network is the largest connected
  component (sea + ports); restricting the road KD-tree to it matters: Spain,
  Andorra, Guadeloupe and DR Congo (and, before the hub changes, 8 more
  countries) snapped onto 4-52 node *road* fragments and had **zero** decided
  pairs - together ~9.5% of all pairs, i.e. essentially the whole old "9.6%
  undecidable" - although the main network was only 4-60 km away. The retry
  is refused beyond `MAX_SNAP_APPROACH_KM` (150 km) so a genuinely remote
  point is never teleported onto the network. An endpoint already on the
  main network keeps its original node.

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
