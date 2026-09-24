# transport

For every pair of ISO 3166-1 countries, decides one realistic multi-modal
**journey** — e.g. "France→Brazil: 42km road + 8,400km sea + 15km road" —
for use in Foodture's food-LCA transport-emission calculations. Built by
running a single cheapest-*cost* search over a unified graph combining real
road, rail, sea, waterway, and air networks, rather than leaving mode
selection to a downstream consumer.

## Journey: a unified multi-modal graph

One decided route per country pair, found by building a single weighted
graph combining real road, rail, sea, waterway, and air networks and running
one shortest-*cost* search — rather than hand-coding "if same landmass, do X,
else build a 3-leg route via a curated port." This also means port/airport
selection **emerges from the search itself** (e.g. USA→China naturally
routes via a Pacific port, USA→Germany via an Atlantic one) instead of
requiring a curated "representative port per country" table.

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
  "Inland ports" below; 2,024 airports (hubs + spokes) bridge road↔air and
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
- Each network's edges are priced under a **generalized cost** model (see
  `generalized_cost_methodology.md` for the full derivation and literature
  citations) rather than a flat "prefer this mode" multiplier: every edge's
  weight is `km × [money_per_km(mode) × reefer_multiplier(mode, temperature)
  + VOT(urgency) / speed(mode)]`, a real EUR-per-tonne figure combining
  freight cost and the time-value of the cargo, plus a one-time
  `transfer_time(hub_type) × VOT(urgency)` fee at every mode-change hub (18h
  at any hub, 96h at a real sea port — `config.py`'s `MODE_SPEED_KMH`,
  `MODE_MONEY_PER_TKM`, `MODE_REEFER_SURCHARGE`, `URGENCY_VOT_EUR_PER_TONNE_HOUR`,
  `TRANSFER_TIME_HOURS`). This is what makes the search prefer rail over a
  marginally shorter road route, cheap sea legs over expensive long-haul
  road/air, and — new versus a flat multiplier — genuinely favour fewer,
  cheaper mode changes, matching real-world modal-choice economics.
  - **Road rest time**: one continuous road run (any other mode ends it) is
    priced at 65 km/h for its first 12 h (780 km) and at half that speed
    beyond (`config.ROAD_FREE_HOURS`, `ROAD_LONG_HAUL_SPEED_FACTOR`; money per
    tonne-km is unchanged, only the time-value term doubles). The cost is
    path-dependent, so it cannot be a static edge weight: the graph prices road
    at the half-speed rate so the router avoids long truck runs, and
    `journey.road_free_rebate` refunds the free 12 h of each run on the chosen
    route, so the reported `total_cost_eur_per_tonne` is exact for that route
    at no extra routing cost. Effect on a 144-pair sample: `normal` classes
    lose 29-35% of their road km (+4-6% mean cost), `bulk`/`fresh` barely move
    (`python scripts/spike_road_rest_time.py` shows individual routes).
  - **Air per-flight cost**: every air edge is one flight leg (hub-and-spoke
    graph), so each carries a fixed `config.AIR_FIXED_COST_EUR_PER_TONNE` (400
    EUR/tonne) on top of a per-km rate lowered so an 8,500 km flight costs what
    it always did. Cost per tonne-km therefore falls with flight distance (~1.9
    at 278 km, ~0.9 at 1,000 km, 0.55 at 8,500 km) and short "air hops" over
    straits or network gaps no longer win (`normal` classes: no route outside
    Turkey keeps an air leg under 500 km; `fresh` keeps its real flights at
    +2% cost).
  - **Product classes**: cargo varies along 3 independent axes — **mode**
    (5: road/rail/sea/air/waterway, already per-edge), **urgency** (3:
    bulk/normal/fresh, the VOT), **temperature** (2: ambient/refrigerated, a
    surcharge on the money term only) — giving `config.PRODUCT_CLASSES`'s 6
    urgency×temperature classes (e.g. `bulk_ambient`, `fresh_refrigerated`),
    all peers: no class is a privileged "default" written to its own
    untagged file. scgraph bakes edge weights in before the search runs and
    has no per-query custom weight hook, so each class genuinely needs its
    own *weighted* graph, not just a different price tag at query time — but
    that graph is built cheaply: `journey.build_combined_graph` returns the
    merged network in real km (no scaling at all), cached to disk ONCE and
    shared by every class, and `journey.scale_combined_graph` produces each
    class's weighted graph from that shared km graph with one cheap pass
    over the edges. `bulk`'s near-zero VOT lets its cheap sea/rail/waterway
    EUR/tkm dominate (rail/sea/waterway favoured, air near-prohibitive);
    `fresh`'s high VOT (a literature-anchored estimate for highly
    perishable cargo, this model's single most judgment-heavy number) makes
    air/road's speed worth paying for; `refrigerated` adds a per-mode
    surcharge to the money term (sea's is largest — reefer *containers* are
    common but still pricier per slot than dry cargo; air's is zero — it
    already prices at a premium with no separate reefer tier). Route with
    `python scripts/run_pipeline.py --stage journey --product-class
    {<urgency>_<temperature>,all}` → `data/output/transport_distances_by_class.csv`
    (centroid legs only for now — not yet combined with role legs).
- **No ice model on most of the sea network** — `marnet` still has no
  seasonal/ice restriction in general, but a static (non-seasonal — nothing
  else in this pipeline models seasonality) exclusion box removes the
  Russian Arctic seas specifically (Kara, Laptev, East Siberian, Chukchi, the
  Bering Strait approach — roughly east of 60°E and north of 68°N), so the
  search can no longer route via the Northern Sea Route. The genuinely
  ice-free Norwegian/Barents Sea (Tromsø, Murmansk, Nordkapp) stays open.
- The graph's raw edge weights are generalized cost (EUR/tonne), not km,
  once scaled — real km per mode is recovered afterward
  (`journey.decompose_path_km`) by tracking which original sub-network each
  traversed edge came from and dividing back out that mode's per-km cost.
  Approach/last-mile edges (one endpoint a hub "connector" node) are priced
  the same way as any other travel on their real mode, PLUS half of that
  hub's one-time transfer fee (`half_transfer_cost`) — every genuine
  physical hub-crossing always consumes exactly two approach edges, however
  many zero-weight connector↔connector edges lie topologically between them
  (confirmed against the real merged graph: road's connector node is always
  the "star center" every later merge's connector snaps onto, since road
  merges first and `scgraph`'s tie-break always favours the earliest-created
  node at a coordinate — so a rail↔waterway crossing chains through 2
  zero-weight hops, a road↔sea crossing through 0), so splitting the fee
  50/50 across approach edges collects exactly one full transfer_cost per
  crossing regardless of hop count. Genuine connector↔connector edges
  (`merge_with_other_geograph`'s own real-haversine snap between two
  merges' connectors for the same physical hub) are left untouched, fee 0.
  `hub_type` (sea port vs any other hub) is derived from which coordinate
  list created a connector node, not from which two modes are transferring
  there — see `journey._compute_hub_type_ranges`.
- **Road-specific fallback**: centroid-snapping normally picks the single
  geometrically-nearest node across *all* modes, which can land on an
  isolated fragment of a sparser network (rail especially) even when a
  well-connected road option sits right next to it — confirmed on a real
  pair, Australia↔New Zealand, where both centroids' nearest-any-mode node
  was an isolated rail fragment despite both countries having real,
  well-connected ports. When the primary attempt fails, `journey.py` retries
  by forcing each endpoint that snapped outside the main network onto its
  nearest **main-network road** node (adding the real haversine "approach"
  distance) before giving up. The main network is the largest connected
  component (sea + ports); restricting the road KD-tree to it matters: Spain,
  Andorra, Guadeloupe and DR Congo (and, before the hub changes, 8 more
  countries) snapped onto 4-52 node *road* fragments and had **zero** decided
  pairs - together ~9.5% of all pairs, i.e. essentially the whole old "9.6%
  undecidable" - although the main network was only 4-60 km away. The retry
  is refused beyond `MAX_SNAP_APPROACH_KM` (150 km) so a genuinely remote
  point is never teleported onto the network. An endpoint already on the
  main network keeps its original node.
- Self-distance (origin == destination): computed per country from its land
  area, modeling the country as a circular disk — the mean distance between
  two uniformly-random points in a disk of area A is `r = sqrt(A/π)`,
  `mean ≈ 0.9054·r ≈ 0.5108·sqrt(A)`. Used directly as the self-journey's
  `journey_road_km` (no port/airport routing applies intra-country). Falls
  back to a flat 500km (`SELF_DISTANCE_FALLBACK` in `config.py`) if a
  country's area is unavailable.
- Validated via `scripts/spike_merge_mechanics.py` (tiny synthetic graphs —
  confirms the merge/node-index bookkeeping and a real `scgraph` bug, see
  below), `scripts/spike_road_graph.py`, `scripts/spike_sea_graph.py`
  (`world_highways`/`marnet` connectivity, no false positives across
  known-impossible pairs), and `scripts/spike_journey_integration.py`
  (small-scale, real end-to-end runs).

**A real `scgraph` bug, found and worked around**: `get_shortest_path`'s
exception handler unconditionally calls its internal temp-node cleanup even
when no temp node was ever added (the default `kdclosest` snapping doesn't
add one) — this erroneously deletes an unrelated real node from the graph
on *any* failed query, corrupting it for every subsequent call on the same
shared object. Since "no path" is the routine, common outcome across many
pairs, this would have silently broken the full run. Worked around by
precomputing connected components once (`journey.compute_components`) and
checking origin/destination component membership **before** ever calling
`get_shortest_path` — so the buggy exception path is never triggered at
all, with a nice side effect of skipping wasted computation on pairs
already known to be unreachable.

## Country coverage

`pycountry`'s ISO 3166-1 list (249 officially assigned codes) is the
authoritative country list, joined to centroid + area data from
`countryinfo` by alpha-2 code. 246 of 249 are covered:

- 3 excluded: **AQ** (Antarctica), **BV** (Bouvet Island), **UM** (US Minor
  Outlying Islands) — uninhabited / no meaningful trade relevance, and
  `countryinfo` has no centroid data for them.
- 10 countries `countryinfo` also lacked a centroid for were **not** dropped
  — manually supplied approximate centroids instead (see
  `MANUAL_CENTROIDS` in `src/transport/config.py`), since they're real,
  populated trade partners: AX, BL, BQ, CW, MF, **PS (Palestine)**, SX, TC,
  VG, VI.
- Separately, 18 countries `countryinfo` lacked *area* data for (a
  different, only partially-overlapping set — mostly small territories, e.g.
  Guadeloupe/French Guiana/Réunion have centroids fine but no area) were
  backfilled with approximate land-area figures from Wikipedia (see
  `MANUAL_AREAS` in `src/transport/config.py`), used for the self-distance
  formula above.

Full detail in `data/raw/reconciliation_report.json` (generated by
`country_list.py`).

## Role-specific legs: cultivation, processing, consumption

A product's chain has three located roles - **cultivation (C)**,
**processing (P)**, **consumption (U)** - and none of them sits at a country's
geometric centre (US cropland is not at the US centroid; Canada's population
hugs its southern border). Besides the centroid matrix above, the pipeline
can therefore route between **role points**: one raster-derived point per
`(country, role)` that replaces the centroid.

| Role | Raster (weight per 0.05° cell) |
|---|---|
| Cultivation | CROPGRIDS v1.08 harvested area, summed over all 173 crops (ha) |
| Processing | EMC/GHS-BUILT-S non-residential built-up surface, R2025A epoch 2022 (m²) |
| Consumption | GHS-POP R2023A epoch 2020 (people) |

Cells are attributed to countries with Natural Earth 1:10m *map units*
(keyed by `ISO_A2_EH`, so territories such as French Guiana or Réunion stay
separate from their parent; geoBoundaries CGAZ merges them and lacks 49 of
our 246 countries). Epochs differ (2020/2022) - harmless at country-point
precision, recorded here rather than hidden.

![Country centroid versus raster-derived role points for France, the USA and Russia](docs/figures/role_points_fr_us_ru.png)

*Left to right: the country centroid used until now, then the cultivation,
processing and consumption rasters each with its representative point (filled
dot), the centroid (ring) and the shift. Colours are per-km² intensity on a log
scale per panel. Regenerate with `python scripts/plot_role_points_figure.py`
(needs `requirements-raster.txt`); an SVG with embedded raster layers sits next
to the PNG. A second version, `docs/figures/role_points_in_br_ng.png`
(`--preset in_br_ng`), shows three major producers whose cultivation,
processing and consumption points do not align - India, Brazil and Nigeria
(harvested-area rank 1, 4 and 6) - with the other two roles' points as small
grey dots.*

**The method end to end, for one product at a time.** Each figure follows a product
through three countries: a raster point per stop (the insets), joined by the route
the pipeline decides for each leg. The cultivation point uses the crop-specific
CROPGRIDS layer (a per-crop preview; the committed `--legs roles` run uses all
crops, shown as the grey dot in inset 1). Regenerate one with
`python scripts/plot_product_journey_figure.py --journey coffee|chocolate|orange_juice|cotton`
(or `--journey all`).

![Journey of a coffee: grown in Brazil, processed in Italy, consumed in Canada](docs/figures/coffee_journey_br_it_ca.png)

Each crop is now routed under its own **generalized-cost product class**
(`config.CROP_PRODUCT_CLASSES` - see "Product classes" above), not a single
shared default, and the figures show it:

| Journey | Class | Total distance | Total cost | Modes |
|---|---|---|---|---|
| Coffee (Brazil→Italy→Canada) | `normal_ambient` | 18,019 km | ≈2,423 EUR/t | road, sea |
| [Chocolate](docs/figures/chocolate_journey_ci_be_cn.png) (Ivory Coast→Belgium→China) | `bulk_ambient` | 25,932 km | ≈867 EUR/t | road, rail, sea, waterway |
| [Orange juice](docs/figures/orange_juice_journey_br_nl_ae.png) (Brazil→Netherlands→UAE) | `fresh_refrigerated` | 16,002 km | ≈13,545 EUR/t | road, air |
| [Cotton](docs/figures/cotton_journey_us_vn_es.png) (USA→Vietnam→Spain) | `bulk_ambient` | 29,819 km | ≈1,100 EUR/t | road, sea |

The pattern is exactly what the generalized-cost model is meant to produce:
`bulk_ambient` cargo (chocolate, cotton) has near-zero time-value, so distance
barely matters to cost - cotton's 29,819 km round trip (San Diego, via a
1,843 km road leg from West Texas, to Ho Chi Minh City to Valencia) costs
less per tonne than coffee's much shorter 18,019 km. `fresh_refrigerated`
orange juice is the opposite: the shortest journey of the four (16,002 km)
but by far the most expensive, because the raw oranges leg flies **direct**
from Brazil to the Netherlands (10,209 of 10,537 km by air) and again to the
UAE - a perishable crop's time-value swamps its money cost entirely.

### The six product classes on one journey

To see what the classes do to the *same* route, `scripts/plot_product_class_comparison_figure.py`
routes one leg (origin's cultivation point to destination's consumption point) under each of
the six classes, in a 2 x 3 grid (columns: bulk / normal / fresh, rows: ambient / refrigerated).
Only the cost weights change between panels. Three pairs, chosen from the six-class output
because their routes differ visibly:

| Pair | Bulk | Normal | Fresh |
|---|---|---|---|
| [France→India](docs/figures/product_classes_fr_in.png) | sea via Suez, ≈403 EUR/t | sea, ≈1,485 (ambient) / ≈1,537 (refrigerated) | air, ≈8,977 |
| [UAE→Vietnam](docs/figures/product_classes_ae_vn.png) | sea via Malacca, ≈339 | sea to Myanmar + 1,442 km road, ≈1,293 / ≈1,354 | air, ≈5,717 |
| [Nigeria→Saudi Arabia](docs/figures/product_classes_ng_sa.png) | sea around West Africa and through Suez, ≈559 | road only (7,200 km), ≈1,278 / ≈1,494 | air, ≈5,152 |

With the road rest-time rule (12 h at full speed per road run, then half speed) `normal`
no longer drives across Eurasia for France→India or UAE→Vietnam, and with the air
per-flight cost the short air hop over the Red Sea that briefly appeared on Nigeria→Saudi
is gone. What remains there is a single 7,200 km truck run, because sea is still dearer
(see `ROADMAP.md`, "Road rest time" and "Air per-flight cost").

![Nigeria to Saudi Arabia routed under the six product classes](docs/figures/product_classes_ng_sa.png)

Regenerate with `python scripts/plot_product_class_comparison_figure.py --pair france_india|uae_vietnam|nigeria_saudi_arabia`
(or `--pair all`); it needs the cached graph but no rasters.

**Between countries** - the representative point is the **weighted medoid**:
3,000 cells drawn in proportion to the role's weight, and the drawn cell with
the smallest mean great-circle distance to the others (not the weighted mean,
which for Chile, Italy or Indonesia can land in the sea). It is snapped to the
network exactly as a centroid is. Legs routed: C→P, P→U, C→U; **P→C is C→P
read backwards** (e.g. fertilizer processed, then used in cultivation), so it
costs no extra routing. A raster point that would be refused by the
`MAX_SNAP_APPROACH_KM` cap is replaced by its centroid (real case: DR Congo
cultivation); a role with < 5 weighted cells in a country (Monaco, small
islands: 71 of 738 points) also uses the centroid. Both are flagged.

**Within a country** (both ends in the same country) - the **weighted mean
pairwise distance**: the mean great-circle distance between a random unit of
role A and a random unit of role B (independent weighted draws), × a road
circuity of `config.ROAD_CIRCUITY = 1.25` (calibrated against the road graph:
median journey km / great-circle km = 1.26 over 178 within-country pairs).
This is the weighted generalisation of the old disk formula (independent
uniform points) and deliberately **not** centroid-to-centroid: when both roles
spread over the country the centroid distance is ~0 while the true mean pair
distance is hundreds of km. Independent pairing ignores that processing tends
to sit near cultivation, so it is an upper reference for a real chain
(nearest-match / earth mover's distance would be the lower bound). Expect
values well above the old disk formula for long or island-shaped countries
(Italy 540 vs 280 km, Japan 760 vs 310 km) and below it where the population is
concentrated (Egypt 270-320 vs 510 km).

`data/raw/country_role_points.csv` and `data/raw/within_country_distances.csv`
hold the results (committed); the journey stage reads only these, so the
rasters are needed just to regenerate them.

**Not covered yet:** per-crop cultivation points (173 × 246 points cannot be
precomputed as a matrix), more than one representative point per country and
role (K>1; big countries such as the US, Russia and Brazil are approximated by
one point), and a nearest-match within-country variant - see `ROADMAP.md`.

## Known limitations

- **`journey` coverage is 100%** of non-self pairs (60,271 / 60,271). It was
  90.4% until centroids that snapped onto isolated network fragments were
  fixed (see "Road-specific fallback" above); a pair can still be reported
  as `journey_undecidable_reason = "no_path"` if a country's centroid is
  more than `MAX_SNAP_APPROACH_KM` from the main network. Coverage does not
  imply every route is *realistic*: an endpoint snapped to the main network
  gets a straight-line road "approach" leg (Spain, Andorra, Guadeloupe, DR
  Congo, Tanzania: 4-60 km), and route choice still depends on the untuned
  cost factors (see `ROADMAP.md`).
- **Self-distance models each country as a circular disk** of its real land
  area — a simplification with no internal road/rail network detail, no
  floor for micro-states (Vatican's ~0.49km² area yields a self-distance of
  ~0.36km), and no adjustment for a country's actual shape or transport
  network density.
- **Rail coverage depends on OpenStreetMap tagging completeness**, not just
  real-world rail connectivity — e.g. Madrid↔Lisbon centroid-level routing
  succeeded in testing, but Madrid↔Lisbon by exact city coordinates failed
  because Lisbon's nearest node sits in an isolated OSM data fragment not
  stitched to the main network, despite Spain↔Portugal obviously having real
  rail. Rail also doesn't model gauge breaks (a route may cross a real
  break-of-gauge point transparently, since physically-continuous track is
  treated as connected regardless of operational gauge changes) and, like
  road/sea/air, uses country *centroids* — for geographically lopsided
  countries (Canada, Russia, Australia, Brazil) the centroid can be far from
  the country's actual rail-served population centers, e.g. Canada's
  centroid sits near an isolated northern branch line, not the continental
  network. The road-specific fallback (see "Journey" above) recovers many,
  but not all, of the pairs this would otherwise strand.
- **`journey`'s connector/hub snap edges are cost-weighted at an implicit
  factor of 1.0** regardless of which mode they're adjacent to (the merge's
  own snap-edge computation doesn't know about `config.py`'s per-mode cost
  factors). Believed negligible in practice — snap distances observed
  during validation were small (single-digit to low-tens of km) relative to
  the long-haul legs they connect to — but not proven negligible for every
  one of the 30,135 pairs.
- **A small nonzero `journey_transfer_km`** can appear when a later merge's
  connector node snaps onto an earlier merge's connector node for the same
  physical hub (e.g. rail's connector at a port landing on the same node
  road's connector already created there) — expected to be near-zero;
  spot-checked (e.g. Japan↔South Korea showed ~51km) but not exhaustively
  audited across all pairs.
- **`journey`'s port/airport connector snapping has no distance cap** — if a
  port or airport is geographically far from any node in the network it's
  meant to bridge (a small minority of the 812 ports + 2,024 airports:
  remote islands, polar and inland-river hubs, reported by `scgraph` during
  the graph build; not re-counted exactly), `merge_with_other_geograph`
  still bridges it via a long "last mile" edge rather than failing safely.
  In practice the enormous resulting cost makes the search avoid such edges
  unless there's truly no cheaper alternative.
- **3 countries excluded** entirely (see Country coverage above).

## Pipeline

```
country_list.py ──► country_list.csv, reconciliation_report.json
       │
       ▼
journey.py ──► journeys_pairs.jsonl (checkpoint) ──► journeys_raw.json
       │       (builds the unified road+rail+sea+air graph once, then one
       │        cheapest-route search per pair - see "Journey" above)
       ▼
postprocess.py ──► transport_distances.csv

Role-specific legs (optional, --legs roles):
rasters.py + country_points.py  (--stage points) ──► country_role_points.csv,
       │                                              within_country_distances.csv
       ▼
journey.py --legs roles ──► journeys_role_pairs.jsonl ──► journeys_role_raw.json
       ▼
postprocess.py --legs roles ──► transport_distances_by_role.csv
```

## Setup

```
python -m venv .venv
.venv/Scripts/activate         # or source .venv/bin/activate on macOS/Linux
pip install -r requirements-lock.txt
pip install -e .
```

The `journey` stage itself needs four more gitignored files in `data/external/`
(road/rail/sea come pre-built from `scgraph`, fetched and cached automatically -
no manual download for those):

- `world_port_index.json` - NGA Publication 150, World Port Index, 2019 edition, via a GitHub mirror (the official NGA site and HDX were both script-hostile when this was fetched)
- `ourairports_airports.csv` - [OurAirports](https://ourairports.com/data/) full airport list, via the [davidmegginson/ourairports-data](https://github.com/davidmegginson/ourairports-data) mirror
- `HydroRIVERS_v10_shp.zip` (~1.3 GB) - [HydroRIVERS v1.0](https://www.hydrosheds.org/products/hydrorivers) global river network (WWF/HydroSHEDS), extracted on first use into `data/external/extracted/`
- `un-locode-code-list.csv` - [UN/LOCODE](https://unece.org/trade/cefact/UNLOCODE-Download) (UNECE), via the maintained [datasets/un-locode](https://github.com/datasets/un-locode) CSV mirror, PDDL/public domain - drives inland (river/canal) port connectivity for the waterway mode (`inland_ports.py`)

The role-specific legs need nothing more to *run* (they read the committed
`country_role_points.csv` / `within_country_distances.csv`). To *regenerate*
those two files, install the raster stack (`pip install -r
requirements-raster.txt`: rasterio, geopandas, netCDF4) and put these in
`data/external/` (all gitignored; ~1.4 GB, the zips are extracted on first use
into `data/external/extracted/`):

- `CROPGRIDSv1.08_NC_maps.zip` - [CROPGRIDS](https://doi.org/10.6084/m9.figshare.22491997) (Tang et al. 2024, CC BY 4.0)
- `GHS_POP_E2020_GLOBE_R2023A_4326_30ss_V1_0.zip` - [GHS-POP R2023A](https://human-settlement.emergency.copernicus.eu/) (30 arcsec, WGS84)
- `EMC_BUILT_S_NRES_E2022_GLOBE_R2025A_4326_30ss_V1_0.zip` - non-residential built-up surface, same GHSL download page (30 arcsec, WGS84)
- `boundaries/ne_10m_admin_0_map_units.zip` - [Natural Earth](https://www.naturalearthdata.com/) 1:10m admin-0 map units (public domain)

GHSL data: European Commission, Joint Research Centre - reuse authorised
with source acknowledgement.

## Running

```
python scripts/run_pipeline.py --stage all
```

Or stage by stage (each stage is also runnable as `python -m transport.<module>`):

```
python scripts/run_pipeline.py --stage country_list
python scripts/run_pipeline.py --stage journey       # resumable; see Runtime below
python scripts/run_pipeline.py --stage journey --workers 4  # optional, parallel by origin country
python scripts/run_pipeline.py --stage postprocess
```

Role-specific legs (see the section above):

```
python scripts/run_pipeline.py --stage points                            # rasters -> the two small CSVs (~5 min; needs requirements-raster.txt)
python scripts/run_pipeline.py --stage journey --legs roles --workers 2  # 180,810 journeys, live tqdm bar
python scripts/run_pipeline.py --stage postprocess --legs roles          # -> data/output/transport_distances_by_role.csv
python scripts/check_journey_progress.py --legs roles                    # progress from a second terminal
python scripts/plot_role_points_figure.py [--preset in_br_ng]            # docs/figures/role_points_*.png (+ .svg)
python scripts/plot_product_journey_figure.py --journey all             # docs/figures/*_journey_*.png (+ .svg)
python scripts/plot_product_class_comparison_figure.py --pair all        # docs/figures/product_classes_*.png (+ .svg)
```

Per-crop cultivation (optional, big - see `ROADMAP.md` for the sizes and the
estimate; one cultivation point per country **and crop** instead of one
all-crops point, so every cultivation-origin leg is routed per crop):

```
python scripts/spike_cultivation_by_crop_diagnostic.py                   # minutes: how many (country, crop) pairs are real vs centroid fallback
python scripts/compute_cultivation_by_crop.py                            # hours: 174 crops x 246 countries -> cultivation_points_by_crop.csv (+ within-country table)
python scripts/run_pipeline.py --stage journey --legs roles --cultivation by-crop --crops coffee --workers 4   # smoke test, one crop
python scripts/run_pipeline.py --stage journey --legs roles --cultivation by-crop --workers 8                  # all crops - sharded per origin country, resumable
python scripts/run_pipeline.py --stage postprocess --legs roles --cultivation by-crop   # -> data/output/transport_distances_by_role_crop/<crop>.csv
python scripts/check_journey_progress.py --legs roles --cultivation by-crop            # checkpointed pairs per run, from a second terminal
```

Product classes (see the section above) — all 6 `PRODUCT_CLASSES` share the
SAME real-km combined graph; each class's generalized cost factors are
applied to it in memory (seconds), so there's no extra multi-minute build
per class, just the one shared ~10-12 min cold build the first time you run
anything at all:

```
python scripts/spike_product_class_check.py                                 # builds all 6 graphs, compares routing on a few real pairs
python scripts/run_pipeline.py --stage journey --product-class all --workers 8   # all 6 classes, live tqdm bar per class
python scripts/run_pipeline.py --stage postprocess --product-class all           # -> data/output/transport_distances_by_class.csv
```

`journey` is resumable — it checkpoints every pair to
`data/raw/journeys_pairs.jsonl` as it goes, and skips already-computed pairs
on restart (`--no-resume` to force a clean recompute). The checkpoint's
schema isn't versioned — if `journey.py`'s output shape changes, back
up/remove `journeys_pairs.jsonl` first rather than resuming into a
mismatched format.

Progress shows live as a `tqdm` bar (pair-level, with ETA, whether running
sequentially or with `--workers`) in whichever terminal you run it in. To
check progress from elsewhere — a second terminal, or after the run has
finished — `python scripts/check_journey_progress.py` reports how many
unique pairs are checkpointed so far and, once a run completes,
`data/raw/journey_run_stats.json` (elapsed time, pairs computed, worker
count) written by `journey.compute_all_journeys` at the end.

### Runtime

The full 30,135-pair matrix originally took **~3 hours serial**. After the
efficiency work (see `ROADMAP.md`) a full run takes **minutes**: measured
**6.6 min with `--workers 2`** on the current graph (~3.4 min with 8 workers
on the earlier, smaller one).

Current graph, measured by `scripts/spike_graph_scale_check.py`:

- **Cold graph build**: ~260 s, one-time; cached afterward
  (`data/raw/combined_graph_cache.pkl`, ~78 MB, loads in a few seconds).
  Delete the cache after any change to the port/airport selection or a
  `scgraph` dataset version - it is not auto-invalidated. Changing a
  generalized-cost parameter (`config.py`'s `MODE_*`/`URGENCY_*` values)
  does NOT require deleting it - cost factors are applied in memory on top
  of this cached real-km graph, not baked into it.
- **First shortest-path tree per origin**: ~2-3 s (x ~245 origins is what
  scales the full run).
- **Memory per process**: ~1.3-1.4 GB, flat over a run. Each `--workers`
  worker holds its own graph copy: budget `workers x ~1.4 GB` free RAM.

**Run `scripts/spike_graph_scale_check.py` after any change to which
ports/airports enter the graph, before a full run.** Build time and memory
alone are not enough: a single complete air graph over ~5,280 airports built
fine but made every per-origin tree take ~67 s (a ~1.5 h run), which only
showed up in the per-origin timing this script reports.

## Output

`data/output/transport_distances.csv`: one row per ordered `(origin,
destination)` pair, **both directions plus self-rows** (246×246 = 60,516
rows) — columns `origin_iso2, origin_iso3, origin_name, destination_iso2,
destination_iso3, destination_name, journey_mode_sequence, journey_road_km,
journey_rail_km, journey_sea_km, journey_air_km, journey_transfer_km,
journey_total_km, journey_undecidable_reason`. Fully expanded (not one
direction only) so joining against directional trade-flow data is a plain
key lookup.

`data/output/transport_distances_by_role.csv` (`--legs roles`): one row per
ordered `(origin country, destination country, role pair)` for the role
pairs cultivation→processing, processing→cultivation, processing→consumption
and cultivation→consumption (4 × 246 × 246 = 242,064 rows) - columns
`origin_iso2, origin_iso3, origin_role, destination_iso2, destination_iso3,
destination_role`, the same `journey_*` columns, and `distance_source`
(`network`, `within_raster` or `within_disk_fallback`). Country names are
omitted (join on ISO code) to keep the file small. Same-country rows use the
within-country distances above, not the disk formula.

## Roadmap / wish list

See `ROADMAP.md` for completed work and what's next — what shipped from the
journey-stage efficiency push (graph caching, `cached_shortest_path`,
multiprocessing, and a real memory-growth bug found and fixed on a full
run), and the current wishlist (broader port/airport connectivity,
cost-factor tuning, raster-based sub-national routing, an optional
route-visualization webapp).
