# 0002 - Per-origin shortest-path tree, multiprocessing, and tree eviction

- **Status:** accepted
- **Area:** performance

## Context
The full run originally took ~3 hours serial (one bidirectional Dijkstra per pair).

## Decision
- `algorithm_fn="cached_shortest_path"` in `journey_for_pair`: one shortest-path tree per origin, reused for every destination from it - ~17.76x faster per query.
- Per-country node-index reuse (`journey._build_country_node_index`) and batched checkpoint writes (`journey._BatchedJsonlWriter`) cut redundant KD-tree lookups and per-write I/O.
- `--workers N` dispatches by **origin country**, not by pair, so each worker's tree is fully reused and never split across processes.
- **Tree eviction** (`journey._evict_origin_cache`): each origin's tree is evicted the moment its destination group is done (origins are never revisited).

## The memory bug that forced eviction
A `--workers 8` full run crashed (45% of pairs failed with `MemoryError`): `cached_shortest_path`'s per-origin tree cache had no eviction - ~33 MB per origin, unbounded, multiplied by worker count. After the fix memory stays flat per process regardless of run length (~1.35 GB per process on the current graph).

## Consequences
- Full centroid run: ~3 hours -> ~3 minutes (confirmed on a real `--workers 8` run); 6.6 min with `--workers 2` on the current graph.
- Budget `workers x ~1.4 GB` RAM.

## Links
`journey.py`, `scripts/spike_cached_shortest_path_validation.py`, `spike_multiprocessing_validation.py`, `spike_journey_efficiency.py`; git `2d6d970`..`39eac5a`.
