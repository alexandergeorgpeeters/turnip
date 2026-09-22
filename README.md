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
- Each network's edges are pre-scaled by a **relative cost factor**
  (`config.py`: `ROAD_COST_FACTOR=1.0`, `RAIL_COST_FACTOR=1/1.5≈0.667`,
  `SEA_COST_FACTOR=0.25`, `AIR_COST_FACTOR=4.0`, `WATERWAY_COST_FACTOR=0.4`)
  before merging, so the search minimizes *cost*, not raw distance — this is
  what makes it prefer rail over a marginally shorter road route, and cheap
  sea legs over expensive long-haul road/air, matching real-world
  modal-choice economics. `RAIL_COST_FACTOR` is an exact derivation (not a
  guess): it reproduces "prefer rail iff `rail_km ≤ 1.5 × road_km`".
  `SEA_COST_FACTOR`, `AIR_COST_FACTOR` and `WATERWAY_COST_FACTOR` are
  illustrative defaults reflecting real freight-cost ordering (sea cheapest
  per km, air most expensive, waterway between rail and sea) — tune them in
  `config.py` if better figures become available.
- **No ice model on most of the sea network** — `marnet` still has no
  seasonal/ice restriction in general, but a static (non-seasonal — nothing
  else in this pipeline models seasonality) exclusion box removes the
  Russian Arctic seas specifically (Kara, Laptev, East Siberian, Chukchi, the
  Bering Strait approach — roughly east of 60°E and north of 68°N), so the
  search can no longer route via the Northern Sea Route. The genuinely
  ice-free Norwegian/Barents Sea (Tromsø, Murmansk, Nordkapp) stays open.
- The graph's raw edge weights are costs, not km, once scaled — real km per
  mode is recovered afterward (`journey.decompose_path_km`) by tracking
  which original sub-network each traversed edge came from and dividing
  back out that mode's cost factor (connector/hub snap edges are exempt —
  `merge_with_other_geograph` computes those fresh from real haversine
  distance, already in real km).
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

Chocolate (Ivory Coast, Belgium, China), orange juice (Brazil, Netherlands, UAE)
and cotton (USA, Vietnam, Spain) show what else the search decides:
[chocolate](docs/figures/chocolate_journey_ci_be_cn.png) goes by rail from Antwerpen to
Genova, then by sea through Suez to Guangzhou, then rail/road on to Hankow (Wuhan) - the
Arctic route this leg used to take is now excluded (see "no ice model" above);
[orange juice](docs/figures/orange_juice_journey_br_nl_ae.png) goes by rail
from Rotterdam to Genoa before shipping through Suez;
[cotton](docs/figures/cotton_journey_us_vn_es.png) crosses the Pacific from San Diego
after a 1,800 km road leg from West Texas. The rail-beats-a-short-sea-leg pattern is still
the untuned cost factors at work, which is what the cost-tuning item in `ROADMAP.md` is for.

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
  Delete the cache after any change to the port/airport selection,
  `*_COST_FACTOR`s or a `scgraph` dataset version - it is not auto-invalidated.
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
