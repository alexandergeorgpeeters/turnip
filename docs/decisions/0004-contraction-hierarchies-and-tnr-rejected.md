# 0004 - Contraction Hierarchies / Transit Node Routing: investigated and rejected

- **Status:** rejected
- **Area:** performance

## Context
Per-crop cultivation (~42k origins, see [0014](0014-per-crop-cultivation.md)) makes per-origin tree building the dominant cost. CH and TNR need one-time preprocessing per product class and then answer arbitrary pairs with no per-origin tree. Both are bundled in the installed `scgraph==3.5.0` (`contraction_hierarchies.py`, `transit_node_routing.py`) and are drop-in swaps for `"cached_shortest_path"` (`algorithm_fn="contraction_hierarchy"` / `"tnr"`, same call signature and `{"path", "length"}` result). CH already unpacks shortcuts to real edges, so `_edge_modes_and_km` would have needed no change.

## Decision
Not adopted - **rejected purely on measured preprocessing cost**.

## Why
- A real CH build on the actual ~1.4M-node combined graph did not finish in 25+ minutes (memory still climbing past ~4.5 GB; killed).
- `scripts/spike_ch_scaling.py` on synthetic grid graphs (a stand-in for sparse road-like connectivity) showed clearly super-linear growth: 4x more nodes took 64x longer, roughly `N^3` between the last two points (100 / 900 / 3,600 nodes). A 1.4M-node build is far beyond any practical wait.
- This is a property of `scgraph`'s pure-Python implementation (no compiled acceleration), not a limit of the algorithms; but with the tooling available it is unusable at this scale.

## Consequences
Per-crop cultivation needs either on-demand routing (the webapp idea in [../../ROADMAP.md](../../ROADMAP.md)), a handful of crop groups, or a faster shortest-path implementation. Origin-node dedup ([0005](0005-origin-node-deduplication.md)) is the cheap win that remained.

## Links
`scripts/spike_ch_tnr_routing.py` (abandoned full-graph spike), `scripts/spike_ch_scaling.py`.
