# The unified journey graph

> **What this is:** how the single multi-modal graph is built - five networks, the hubs that join them, and which ports and airports exist.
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
  fetched pre-built) from HydroRIVERS v1.0, filtered to a global
  discharge-based size class (`ORD_FLOW`, `WATERWAY_MAX_ORD_FLOW`, currently
  ≤4 = discharge ≥100 m³/s) as a proxy for "plausibly barge-navigable for
  freight" — this project's own choice over curating specific named river
  systems. (Not `ORD_CLAS`, despite the name: that field is a topological
  "which branch of the basin" indicator, not a size class — see `config.py`'s
  comment.) An accepted imperfect proxy: also keeps some non-navigable
  stretches (rapids, waterfalls), since HydroRIVERS has no navigability flag.
- These five networks are merged into one `GeoGraph` via `scgraph`'s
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

## Sea: no Northern Sea Route

`marnet` has no seasonal or ice restriction in general. A static exclusion box (`network_graph.exclude_arctic_edges`, `config.ARCTIC_EXCLUSION_*`; nothing else in this pipeline models seasonality, so it is permanent) removes the Russian Arctic seas - Kara, Laptev, East Siberian, Chukchi and the Bering Strait approach, roughly east of 60 E and north of 68 N - so the search can no longer route via the Northern Sea Route. The genuinely ice-free Norwegian/Barents Sea (Tromso, Murmansk, Nordkapp) stays open. Rationale and caveats: [../decisions/0008-no-northern-sea-route.md](../decisions/0008-no-northern-sea-route.md).
