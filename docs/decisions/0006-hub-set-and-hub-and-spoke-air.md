# 0006 - Hub set: connect all countries, and hub-and-spoke air

- **Status:** accepted
- **Area:** graph coverage

## Context
Coverage was 90.4% of country pairs. 12 countries had **zero** decided pairs (Spain, Andorra, Guadeloupe, DR Congo, Haiti, Anguilla, Dominica, Guernsey, Jersey, Timor-Leste, Aland, St Pierre & Miquelon) - ~9.5% of all pairs, essentially the whole old "9.6% undecidable".

## What the cause was (not what was first assumed)
Not missing ports: Spain, Haiti and Guadeloupe already had Major/Minor ports and large airports. The cause was **centroid snapping onto isolated network fragments** (Spain -> a 4-node road fragment, Andorra 41, Guadeloupe 52, DR Congo 12 nodes) while the main network was only 4-60 km away.

## Decision
1. **Road fallback** (`journey.build_mode_kdtree`, `journey_for_pair_with_road_fallback`): when the primary attempt is `no_path`, retry with each endpoint that snapped outside the main network forced onto its nearest road node of the *main* (largest connected) network; keep an endpoint already on it; refuse snaps beyond `config.MAX_SNAP_APPROACH_KM` (150 km). Details: [../explanation/routing.md](../explanation/routing.md).
2. **Hub set:** Small ports only where no Major/Minor port is within `PORT_SECONDARY_MIN_KM` (200 km) or the country has none (Guatemala's Small ports are 887 km from the nearest Major/Minor port; GT->DE road leg 1,384 -> 633 km) - 812 ports. Large airports are complete-graph hubs; medium airports (851 of 4,107, only where no large airport is within `AIRPORT_SECONDARY_MIN_KM` = 300 km or the country has none) are **spokes** linked to their `AIR_SPOKE_LINKS` = 3 nearest hubs - 2,024 airports, 1.38M air edges (was 27.9M).

## The wrong turn, kept as a lesson
The first attempt added every Small port and medium airport (1,499 ports, 5,280 airports). Air is a complete graph, so 5,280 airports = ~27.9M edges (92% of the whole graph): one per-origin tree went from ~3 s to ~67 s and a full run from ~3 min to ~1.5 h (plus a 449 MB cache and ~2.8 GB/process). Build time and memory had been measured, but not per-origin tree time. Hence `scripts/spike_graph_scale_check.py`, to run **after any change to which hubs enter the graph**.

## Consequences
- Measured: cold build ~260 s, cache 78 MB, ~1.35 GB/process, first tree 2-3 s per origin, full run 6.6 min with 2 workers. 0 pairs lost, 5,788 newly decided; 34,214 of 54,482 previously decided pairs changed (mean total km 11,261 -> 11,075), but 81% by <10% and only 0.9% by >50%.
- 354 pairs that used no sea before now do (mean +50% km), e.g. Eritrea->Cameroon 4,119 km road -> 12,800 km with a sea leg: an artifact of the then-untuned sea cost factor, superseded by [0011](0011-generalized-cost-model.md).
- Ports were later reduced 812 -> 710 by [0009](0009-minor-port-dedup.md).

## Links
`ports.py`, `airports.py`, `network_graph.build_air_geograph`, `scripts/spike_graph_scale_check.py`, [../explanation/graph.md](../explanation/graph.md).
