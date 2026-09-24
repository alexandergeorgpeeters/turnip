# 0005 - Origin-node deduplication

- **Status:** accepted
- **Area:** performance

## Context
`cached_shortest_path`'s tree cache is keyed by graph **node index** (confirmed by reading `scgraph`'s source), but the pipeline grouped and evicted by **point identity** (`alpha_2`). Two distinct origin points that snap to the same node - e.g. two role points that both fall back to their country's centroid (`config.POINT_MIN_WEIGHTED_CELLS`) - each paid for an independent tree build, because the first point's tree was evicted before the second's group ran.

## Decision
Cluster `_group_pairs_by_origin`'s output by shared node index **before** dispatch (`_cluster_origin_groups_by_node`, `_compute_journeys_for_node_cluster`; both the sequential and `--workers N` paths). Every point sharing a node is processed back-to-back with **one** eviction at the end of the cluster.

## Consequences
- A pure performance fix, covered by correctness-preserving tests. The win scales with how many per-crop points collapse onto shared nodes.
- Node clustering shares trees but not lookups; coordinate-level dedup for per-crop runs is in [0014](0014-per-crop-cultivation.md).

## Links
`journey.py`, `tests/test_journey.py`.
