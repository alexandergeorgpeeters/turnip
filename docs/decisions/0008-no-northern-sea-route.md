# 0008 - No Northern Sea Route

- **Status:** accepted
- **Area:** graph realism

## Context
`marnet` has real, connected edges tracing the Russian Arctic coast (Kara -> Laptev -> East Siberian -> Chukchi -> Bering Strait, peaking ~78 N). With no ice model the search happily routed e.g. Belgium -> China straight over the pole (surfaced by the chocolate journey figure).

## Decision
A static bounding-box exclusion (`network_graph.exclude_arctic_edges`, `config.ARCTIC_EXCLUSION_LAT_MIN` / `_LON_MIN` / `_LON_MAX`): roughly east of 60 E and north of 68 N, wrapping the antimeridian. It is permanent, not a summer-only allowance, because the pipeline models no seasonality anywhere. The genuinely ice-free Norwegian/Barents Sea (Tromso, Murmansk, Nordkapp) stays open.

## Consequences
A judgment-call box, not sourced from an ice chart - retune the three constants if a specific route still looks wrong.

## Links
`network_graph.py`, [../explanation/graph.md](../explanation/graph.md), [../explanation/worked-examples.md](../explanation/worked-examples.md).
