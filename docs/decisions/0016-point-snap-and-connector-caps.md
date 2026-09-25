# 0016 - Point snap onto the road network, and hub connector caps

- **Status:** accepted
- **Area:** graph realism, routing

## Context
The first full rerun of all six classes showed routes that came from how points and hubs attach to the graph, not from the network data.
- A point entered the graph at the nearest node of **any** mode. 119 of 246 country centroids and 302 of 738 role points landed on a waterway, rail, sea, air or connector node (194 role points had a road node within 50 km). The "main component" check could not catch it: the air network links every fragment, so a rail or river fragment counted as "main". Georgia snapped to a Georgian rail fragment and escaped it by a 244 km flight; Angola to a rail fragment, then a 780 km flight and a 3,327 km road run across Central Africa to Port Sudan (2,534 EUR/t against 1,387 from the road network); Kyrgyzstan and Guinea started on a river (1,916 km and 3,853 km).
- `scgraph`'s `merge_with_other_geograph` joins every hub to the nearest node of every network with **no distance cap**: Hawaii to San Francisco as 4,472 km of "rail", Iceland's port to a rail node 1,208 km away (Iceland to GB in `normal` was road, rail, road with no sea leg), the UAE 945 km, Wuhan and Manaus joined to the sea 800-1,400 km away. Phantom ferries priced at a land rate.
- The point-to-network approach was priced by `scgraph` at 1 EUR/km and left out of the km totals.

## Decision
1. **`journey.snap_point`**: keep the nearest any-mode node if it is a main-network road node; else snap to the nearest main-network road node if it is within `snap_cap_km`; else keep the any-mode node (islands, remote points). `snap_cap_km = min(MAX_SNAP_APPROACH_KM, max(SNAP_MIN_KM, SNAP_AREA_FACTOR x sqrt(area)))` with 200 km, 25 km and 2.0. Straight-line geodesic km. Resolved once per point in `_build_country_node_index`, so centroid, role and per-crop runs all inherit it.
2. **The approach leg is priced as road for every point**: the snapped node's coordinate goes to `get_shortest_path` (no off-graph km), and `geodesic x 1.2` at the short-haul road rate is added to `road_km`, `total_km` and the cost, with "road" written into the sequence for legs of at least 1 km. The no_path road retry stays as a last resort.
3. **`prune_long_connector_edges`** after the merges: connector-to-network edges over `HUB_CONNECT_MAX_KM` (road 150, rail 50, waterway 25, sea 250 km straight-line) are deleted. The graph cache stores the caps and the waterway selection and is rebuilt when they differ.

## Numbers
- Centroids switching to a road node by cap: 25 km 29, 50 km 48, 100 km 64, 150 km 69, 200 km 72. 200 also rescues Botswana (151 km), Turkmenistan (157), Mongolia, Australia, Sudan; Canada (498 km) stays a centroid `no_path` (its role points route). The area guard excludes exactly Bonaire (road 125 km) and the British Virgin Islands (113 km) on the 246 centroids.
- Connector edges over the cap, of the total: road 49 of 3,367 at 150; rail 182 of 1,610 at 50; waterway about 410 of 2,895 at 25; sea about 80 of 769 at 250. Only AQ, CX, FK, FM, GL, MP, SH and VU lose every seaport road link.
- Entry nodes after the change (`scripts/spike_snap_and_caps.py`): centroids on a road node 158 -> 208 of 246, on rail 31 -> 1, on a waterway 5 -> 0; role points on road 495 -> 649 of 738, on rail 103 -> 0, on a waterway 8 -> 0. The rest are islands and remote points. Every snapped node resolves back to itself when its coordinate is handed to `scgraph` (0 of 984 do not).
- Motivating routes to Belgium (`normal_ambient`): Georgia road only, 668 EUR/t (was rail, flight, rail, road, 1,172); Angola road, sea, road, 1,552 (was 2,534); Kyrgyzstan road, waterway, rail, road, 1,038 (was 1,831); Guinea road, sea, road, 1,143 (was 1,975); Iceland road, sea, road, 736 (was road, rail, road, 621 with no sea leg).
- 28 origins x all destinations, `normal_ambient`. Before (5,575 pairs, primary attempt only, so the ~10% that needed the road fallback are missing): air leg 22.5%, waterway over 2,000 km 5.2%, road over 5,000 km 6.2%, median 1,661 EUR/t. After (6,615 pairs): air leg 11.4%, waterway over 2,000 km 0.0%, road over 5,000 km 10.3%, median 1,583. Not like for like, but the direction is clear: the flights and river runs are gone, and the very long road hauls did not go away, they moved onto the road network (Mali -> China 13,314 km, CAR -> China 12,281 km). That is the terminal-time / sea-speed question in the ROADMAP, now to be judged on clean routes.

## Alternatives rejected
- A road component size threshold (at least 100 or 1,000 nodes): island road networks are small components, so Cuba, Guadeloupe or Dominica would be treated as fragments and snapped hundreds of km away.
- A flat 150 km cap: leaves Botswana and Turkmenistan unroutable by 1-7 km.
- Snapping only when the any-mode node is off the main component: never fires, because air connects everything.
- Dropping hub-approach edges by pruning hubs by country or by hand: not systematic.

## Consequences
- Checkpoints (`journeys_pairs_*.jsonl`) and committed outputs are stale after this change; the graph cache rebuilds itself (about 10-12 minutes).
- `road_km` now includes the point-to-node approach at both ends, so totals move by a few km to tens of km for every pair, and the cost by 1-3% where the approach was long.
- Small islands with no road network in the data keep an any-mode entry (sea or air node). The same rule gives Canada's centroid (498 km from a road) a sea entry 164 km away in Hudson Bay, so it now routes at centroid level, by a route no truck would take; the role points are the meaningful Canadian points. Mali's centroid (road 230 km, beyond the cap) enters at an airport 132 km away.

## Links
`journey.py` (`snap_point`, `snap_cap_km`, `_with_approach`, `journey_for_pair_with_road_fallback`, `prune_long_connector_edges`, `_network_fingerprint`), `config.py` (`MAX_SNAP_APPROACH_KM`, `SNAP_MIN_KM`, `SNAP_AREA_FACTOR`, `CONNECTOR_CIRCUITY`, `HUB_CONNECT_MAX_KM`), `scripts/spike_snap_and_caps.py`, [../explanation/routing.md](../explanation/routing.md), [../explanation/graph.md](../explanation/graph.md).
