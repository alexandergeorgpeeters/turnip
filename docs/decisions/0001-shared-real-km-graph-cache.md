# 0001 - One shared real-km graph, cached to disk

- **Status:** accepted
- **Area:** performance, graph

## Context
Building the combined graph (loading five networks, every merge, the ~1.4M-node connected-components pass) took ~400 s cold at first (~260 s on the current graph). It was needed by every run, and originally once more per product class (~10-12 min each, ~35 min for 3 classes).

## Decision
`journey.build_combined_graph` always returns the merged graph in **real km** (no scaling). `journey.load_or_build_combined_graph` pickles it once to `data/raw/combined_graph_cache.pkl` (~78 MB then, ~109 MB now; ~3-5 s to reload) and every product class gets its weighted graph from it in memory with `journey.scale_combined_graph` (one pass over the edges, seconds).

Verified against `scgraph`'s source, not assumed: scaling after merging gives an identical graph to scaling before, because the connector snap edges `merge_with_other_geograph` creates are always real `haversine x circuity`, and `compute_components` / `mode_ranges` never depend on edge weights. `cost_factors` is still threaded to `_edge_modes_and_km`, since real km is only recoverable by dividing a scaled weight by the factor it was scaled with.

## Alternatives rejected
- One graph build per class: ~10-12 min each, measured.

## Consequences
- Delete the cache (or pass `--no-graph-cache`) after changing the port/airport selection, the inland-port coordinates, or a `scgraph` dataset version. It is **not** auto-invalidated.
- Changing a cost parameter (`MODE_*`, `URGENCY_*`, `ROAD_*`, `AIR_*`) does **not** require deleting it.

## Links
`journey.py` (`load_or_build_combined_graph`, `scale_combined_graph`), `scripts/spike_product_class_check.py`, [../guides/running.md](../guides/running.md).
