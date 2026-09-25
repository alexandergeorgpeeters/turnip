# 0018 - Local webapp on a vectorised routing engine

- **Status:** accepted (the engine is used by the webapp only; the pipeline still runs on `scgraph`)
- **Area:** tooling, performance

## Context
Results were CSV rows and static figures. The aim was an interactive map (pick countries and classes, see the route and where its cost goes) in which every cost parameter can be changed and the route recomputed, shareable through the repository. With the pipeline's engine that is slow: pricing the shared real-km graph for one class (`journey.scale_combined_graph`) took about 10 s and 1.4 GB, a search from a new origin 2-5 s, and the shared mutable `scgraph` object is not safe for concurrent requests. `journey_for_pair*` also returned only km per mode, not the path.

## Decision
- **Parametric cost model.** `cost_model.CostParams` holds every number; `config.PRODUCT_CLASSES` is built from `config.DEFAULT_COST_PARAMS` through the same `build_class_bundle` (the six bundles were checked identical before and after). Requests carry overrides, validated (`CostParams.validate`: a negative edge weight would silently break Dijkstra, so negative rates and an air fixed cost above the anchor price are refused).
- **Vectorised engine (`routing_engine.py`).** The km graph becomes CSR arrays with a per-edge class code (mode, hub type, flight); pricing is one numpy expression, search is `scipy.sparse.csgraph.dijkstra`. It mirrors `scale_combined_graph`'s rules; `tests/test_routing_engine.py` holds the weights equal edge by edge for all six classes.
- **Path from the pipeline's own function.** `journey_for_pair_with_road_fallback(with_path=True, journey_fn=...)` keeps the snapping, retry and approach pricing in one place. The default result is unchanged.
- **Breakdown that must add up.** `route_service.cost_breakdown` splits each leg into freight and time per mode plus hub waits, and is checked against the journey cost on every leg. That check found a real bug during development (approach edges into an airport were counted as flights).
- **Stack.** FastAPI plus a static Leaflet page with no build step, vendored so it works offline; country outlines from Natural Earth instead of a tile server. Local only; no hosting.

## Numbers
Parity with the scgraph engine on 24 legs (8 pairs x 3 classes, including multi-modal routes with waterway, rail, sea and air): 0 differences in cost, km or mode sequence. Pricing a class 0.1-0.3 s (was ~10 s); `FastGraph` build 0.7 s; a search from a new origin 0.15-0.3 s (was 2-5 s), a repeated origin 0.001-0.009 s (`scripts/spike_fast_engine.py`). A route request from the browser: 0.02 s cached, about 0.5 s after a parameter change.

## Alternatives rejected
- **Rescaling with `scale_combined_graph` per parameter change:** kept as the reference engine (`engine="scgraph"`), but ~10 s per change and 1.4 GB per class is not interactive.
- **Streamlit or Dash:** every widget change reruns the script against a 1 GB in-memory graph.
- **Hosting, a static export, precomputed geometry for all pairs:** no hosting was available; geometry for 363k pairs is not stored anywhere and would be large. The repository plus `scripts/fetch_data.py` is the sharing route.
- **Routing in the browser:** a 960k-node graph in JavaScript is not practical.

## Consequences
- **Two implementations of the pricing rules** (`journey.scale_combined_graph`, `routing_engine.FastGraph.weights`). Change one, change both; the edge-by-edge test fails if they drift.
- **An opening for the pipeline.** A new origin costs 0.15-0.3 s here against 2-5 s on `scgraph`; this addresses the "faster shortest paths for the per-crop scale" item in the [ROADMAP](../../ROADMAP.md). It is not wired into `compute_all_journeys` (its multiprocessing, eviction and checkpoints are built around `scgraph`), and doing so needs the same parity check on a full class run first.
- The committed CSVs and checkpoints are stale against the current model; the webapp recomputes and is unaffected.

## Links
`src/transport/cost_model.py`, `src/transport/routing_engine.py`, `src/transport/route_service.py`, `webapp/`, `scripts/spike_route_service.py`, `scripts/spike_fast_engine.py`, [../guides/webapp.md](../guides/webapp.md), [0001](0001-shared-real-km-graph-cache.md), [0011](0011-generalized-cost-model.md).
