# The unified journey graph

> **What this is:** how the single multi-modal graph is built - six networks (road, rail, sea, air, waterway, Ro-Ro ferry), the hubs that join them, and which ports and airports exist.
> **Read this when:** you wonder why a route uses a given port or airport, or you change which hubs enter the graph. How the graph is *searched and priced* is in [routing.md](routing.md) and [generalized-cost.md](generalized-cost.md).

One decided route per country pair, found by building a single weighted
graph combining real road, rail, sea, waterway, and air networks and running
one shortest-*cost* search — rather than hand-coding "if same landmass, do X,
else build a 3-leg route via a curated port." This also means port/airport
selection **emerges from the search itself** (e.g. USA→China naturally
routes via a Pacific port, USA→Germany via an Atlantic one) instead of
requiring a curated "representative port per country" table.

## The networks and how they are merged

**How the graph is built** (`src/transport/network_graph.py`,
`src/transport/journey.py`):
- **Road**: `scgraph`'s `world_highways` geograph (real OSM road topology).
- **Rail**: `scgraph`'s `world_railways` (real OSM rail topology, validated
  via `scripts/spike_rail_graph.py`: 787 real disconnected components, not
  one over-connected blob, and never falsely routes across known-impossible
  gaps — Darién Gap, UK–Ireland, Tokyo–Seoul, Havana–Miami, India–China all
  correctly return no path).
- **Sea**: `scgraph`'s `marnet` maritime network.
- **Air**: no real flight-route dataset exists anywhere realistic to
  acquire, so air is a synthetic *hub-and-spoke* graph (OurAirports). The
  ~1,173 `large_airport`s are **hubs**: a complete graph, every pair directly
  connected by a great-circle edge (`× AIR_CIRCUITY_FACTOR`). Medium airports
  are added as **spokes** only where no large airport is within
  `AIRPORT_SECONDARY_MIN_KM` (300 km) or their country has none (~851 of
  4,107), each linked to its `AIR_SPOKE_LINKS` (3) nearest hubs only. A
  complete graph over all ~5,280 airports would be ~27.9M edges and made a
  single per-origin shortest-path tree take ~67 s instead of ~3 s.
- **Inland waterway**: built locally (unlike the other three, which are
  fetched pre-built) from HydroRIVERS v1.0. Which reaches count is
  `WATERWAY_SELECTION`: `"whitelist"` (default) keeps only the river systems
  in `data/raw/navigable_rivers.csv`: exactly the 34 Golden Inland Waterways of
  Wang et al. 2020 (Supplementary Table 4), each up to its own discharge class,
  resolved to HydroRIVERS `MAIN_RIV` ids, optionally clipped to a stretch (the
  `clip` column) - see [decision 0020](../decisions/0020-golden-inland-waterways.md)
  (0017 built the mechanism). `"discharge"` is the
  older global size-class proxy (`ORD_FLOW`, `WATERWAY_MAX_ORD_FLOW`, ≤4 =
  discharge ≥100 m³/s), which cannot tell the Niger or Syr Darya from the Main
  or Oder. (`ORD_FLOW`, not `ORD_CLAS`, despite the name: that field is a
  topological "which branch of the basin" indicator - see `config.py`'s
  comment.)
- **Ro-Ro ferry**: a curated list of freight ferry links (`data/raw/ferry_routes.csv`, tier
  1 = essential, tier 2 = secondary), added after the merges - see "Ro-Ro ferries" below and
  [decision 0021](../decisions/0021-ro-ro-ferry-mode.md).
- The five networks above (road, rail, sea, waterway, air) are merged into one `GeoGraph` via `scgraph`'s
  `merge_with_other_geograph`, connected **only** at real hub coordinates:
  710 World Port Index ports (all Major, Minor ports not deduped away by a
  nearby Major, plus Small ports that have no Major/Minor port within
  `PORT_SECONDARY_MIN_KM`, 200 km, or whose country has none) bridge
  road↔sea and rail↔sea; waterway↔sea uses those same ports **plus** a set of
  inland (river/canal) ports from UN/LOCODE (`inland_ports.py`) — see
  "Inland ports" further down; 2,024 airports (hubs + spokes) bridge road↔air and
  rail↔air. Road, rail and waterway are never merged directly with each
  other — they only meet transitively through a shared port/airport hub
  node (an intentional, realistic proxy for an intermodal terminal).
  - **Inland ports**: the World Port Index is a maritime navigational index
    that structurally excludes real inland river ports (confirmed: Basel,
    Duisburg, Mannheim, Strasbourg, Cologne, Vienna, Budapest, Belgrade are
    absent from it entirely) — without a fix, the waterway mode above was
    never actually usable (empirically confirmed: even the textbook Rhine
    Basel→Rotterdam corridor routed 100% road, 0 km waterway). Fixed with
    UN/LOCODE (UNECE's global, public-domain trade-location registry, which
    carries a "port" function flag WPI doesn't have any equivalent of): a
    UN/LOCODE port-flagged location counts as an inland connection point if
    it snaps within `INLAND_PORT_SNAP_KM` (15 km) of the already-filtered
    waterway network — that proximity check is what turns "any UN/LOCODE
    port" into "specifically a river/canal-connected one," since the
    function flag alone doesn't distinguish sea from river ports. Real
    result: Duisburg, Cologne, Mannheim, Ludwigshafen, Strasbourg and
    Vienna's actual river harbour (Freudenau, not the generic "Vienna" city
    code) all resolve correctly; Basel itself is a known miss — every
    Basel-area UN/LOCODE entry is either missing coordinates entirely or
    missing the port flag, a genuine UN/LOCODE data gap (about a third of
    its port-flagged locations worldwide have no coordinates at all), not
    something this project patches by hand.
  - **Port dedup**: a Minor port is dropped if a Major port — anywhere, not
    just its own country, since real port clusters straddle borders — is
    within `PORT_MINOR_DEDUP_RADIUS_KM` (100 km): before this rule, e.g.
    Rotterdam (Major, NL) and Dordrecht (Minor, NL, 14.7 km away) were both
    candidate hub nodes with nothing to prefer the bigger one, so the router
    picked between them on a marginal road-km difference. A country is never
    left with zero Major/Minor ports by this rule (its best candidate is
    kept if every Minor port would otherwise be dropped by a foreign Major).

## Ro-Ro ferries

A truck drives onto a Ro-Ro ship: no customs, no container handling, hours of check-in instead of the 96 h a seaport hold charges. Modelled as its own mode (`ferry`) and hub type (`ferry_terminal`), because sea + two port holds cannot represent a strait crossing (Great Britain to Ireland is 63-93% road in Comext, [validation](validation.md)).

- **Data**: `data/raw/ferry_routes.csv`, one row per link with both terminals' coordinates, the sailing km (blank = great circle x `FERRY_CIRCUITY`; a stated km below the great circle is rejected; used only when the link has no sea path, see "Sailing path") and a tier. There is no open global Ro-Ro route dataset, so the list is curated like the river whitelist; operators are indicative. `FERRY_TIERS` switches tier 2 off.
- **Construction** (`journey.add_ferry_network`, after the five merges): each terminal becomes a connector node and a ferry node, and the connector joins the nearest road node *of a real road network* (a road-only component of at least `FERRY_MIN_ROAD_COMPONENT_NODES` = 30 nodes) within `FERRY_ROAD_CONNECT_MAX_KM` (50 km). The nearest road node of a port is often a 4-26 node stub that reaches the rest of its country only through a port hub, so joining it would charge the port hold before the first highway. A terminal with no such road in reach is dropped with its links and a warning. Terminals are **not** merged onto the World Port Index connector at the same coordinates: that would charge half the 96 h port hold on each road approach edge, which is exactly what a ferry avoids. Rail is not connected (road Ro-Ro only).
- **Pricing**: no new rule. Ferry edges are priced by mode and the connectors carry the `ferry_terminal` hub fee, so a crossing pays one fee at each terminal (`TRANSFER_TIME_HOURS["ferry_terminal"]` hours x value of time), and both pricing implementations only needed the new mode.
- **Road rest**: a ferry ends a road run, so the 12 h of free full-speed driving restart after a crossing (the crossing is the driver's rest).
- **Validation**: Comext has no ferry code and records a Ro-Ro lorry as road or as sea depending on the lane, so a route that is at least a quarter ferry is predicted as `ferry` and agrees with an observed road or sea; a small ferry hop on a long overland route counts as road ([validation](validation.md)).
- **Sailing path**: each link is a chain of extra `ferry` nodes along the shortest path over the sea network between the terminals' nearest sea nodes (`ferry.route_links_over_sea`, within `FERRY_SEA_SNAP_MAX_KM`), so a ferry never cuts across land and the route is drawn along the water. Its km are the sea path plus the snap legs; the CSV km and `FERRY_CIRCUITY` apply only to a link with no usable sea path, which keeps a straight edge and is listed in a build warning ([0021](../decisions/0021-ro-ro-ferry-mode.md)).
- The graph cache records the ferry network (tiers, CSV hash, circuity, terminal cap, sea snap and detour caps, sea dataset) and rebuilds when it changes.

## Hub connector caps

`scgraph`'s merge joins every hub to the nearest node of every network however far, which made an island or inland port a phantom ferry priced at a land rate: Hawaii to San Francisco as 4,472 km of "rail", Iceland's port to a rail node 1,200 km away, Wuhan and Manaus joined to the sea 800-1,400 km away. After the merges, `journey.prune_long_connector_edges` deletes every connector-to-network edge whose straight length exceeds `HUB_CONNECT_MAX_KM` (road 150, rail 50, waterway 25, sea 250 km; connector-to-connector transfer edges and air are never pruned). The graph cache records the caps and the waterway selection and is rebuilt when they change. Details and measured edge counts: [decision 0016](../decisions/0016-point-snap-and-connector-caps.md).

## Sea: no Northern Sea Route

`marnet` has no seasonal or ice restriction in general. A static exclusion box (`network_graph.exclude_arctic_edges`, `config.ARCTIC_EXCLUSION_*`; nothing else in this pipeline models seasonality, so it is permanent) removes the Russian Arctic seas - Kara, Laptev, East Siberian, Chukchi and the Bering Strait approach, roughly east of 60 E and north of 68 N - so the search can no longer route via the Northern Sea Route. The genuinely ice-free Norwegian/Barents Sea (Tromso, Murmansk, Nordkapp) stays open. Rationale and caveats: [../decisions/0008-no-northern-sea-route.md](../decisions/0008-no-northern-sea-route.md).
