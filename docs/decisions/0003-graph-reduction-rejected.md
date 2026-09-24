# 0003 - `scgraph` graph reduction: investigated and rejected

- **Status:** rejected
- **Area:** performance

## Context
`GeoGraph.reduce()` collapses the graph to a sparser one and looked like a cheap speed-up.

## Decision
Not adopted.

## Why
- Only a modest **1.37x** speed-up against a real **104 s** one-time cost.
- A genuine correctness bug: spurious `mode_sequence` legs at hubs where a port and airport nearly coincide (e.g. Montserrat).

## Consequences
- `journey._edge_modes_and_km` deliberately reads `graph_object.unreduced_graph`, not `.graph`: once `reduce()` has been called anywhere, `.graph` silently returns the sparser reduced graph and fine-grained `[u][v]` lookups raise `KeyError`.

## Links
`scripts/spike_graph_reduction_validation.py`.
