# Roadmap

What shipped, and what's next, for the `transport` journey pipeline. See
`README.md` for how the pipeline works and how to run it.

## Completed

**Journey-stage efficiency** (full run: **~3 hours → ~3 minutes**,
confirmed on a real `--workers 8` run, not extrapolated):

- **Disk-cached combined graph** — `journey.load_or_build_combined_graph`
  pickles the built graph to `data/raw/combined_graph_cache.pkl`: ~400s cold
  build → ~3-5s reload. Delete the cache file (or pass `--no-graph-cache`)
  after changing the port/airport selection or a `scgraph` dataset version -
  a generalized-cost parameter change (`config.py`'s `MODE_*`/`URGENCY_*`
  values) does NOT require deleting it, since cost factors are applied in
  memory on top of this cached real-km graph, not baked into it (see
  "Generalized cost model" below).
- **`algorithm_fn="cached_shortest_path"`** in `journey_for_pair`, replacing
  `bidirectional_dijkstra` — ~17.76x faster per query (builds a shortest-path
  tree once per origin, reuses it for every destination from that origin).
- **Per-country node-index reuse** (`journey._build_country_node_index`) and
  **batched checkpoint writes** (`journey._BatchedJsonlWriter`) — cut
  redundant KD-tree lookups and per-write I/O overhead.
- **Graph reduction via `scgraph`'s `GeoGraph.reduce()` — investigated and
  rejected.** Only a modest 1.37x speedup against a real 104s one-time cost,
  plus a genuine correctness bug (spurious `mode_sequence` legs at hubs
  where a port and airport nearly coincide, e.g. Montserrat).
- **Multiprocessing (`--workers N`)** — dispatches by ORIGIN country (not
  by pair) so each worker's `cached_shortest_path` tree is fully reused,
  never split across processes.
- **A real memory-growth bug, found and fixed.** A `--workers 8` full run
  crashed (45% of pairs failed with `MemoryError`) because
  `cached_shortest_path`'s per-origin tree cache had no eviction — ~33MB per
  origin, unbounded, multiplied by worker count. Fixed via
  `journey._evict_origin_cache`: each origin's tree is evicted the moment
  its destination group is done (safe — origins are never revisited).
  Memory now stays flat per process regardless of run length or worker
  count (~1.35 GB per process on the current graph).
- **Origin-node deduplication** (`journey._cluster_origin_groups_by_node`) -
  a much larger-scale problem than any of the above was anticipated (up to
  ~174 crop-specific cultivation points per country, ~42k origins total -
  see "Per-crop cultivation points" below) exposed
  a real gap: `cached_shortest_path`'s tree cache is keyed by graph NODE
  INDEX (confirmed by reading `scgraph`'s source directly), but the pipeline
  grouped/evicted by POINT IDENTITY (`alpha_2`) - so two distinct origin
  points that snap to the SAME node (e.g. two role points that both fall
  back to their country's centroid - `config.POINT_MIN_WEIGHTED_CELLS`)
  each paid for their own independent tree build, with zero reuse, because
  the first point's tree was evicted before the second point's group ever
  ran. Fixed by clustering `_group_pairs_by_origin`'s output by shared node
  index BEFORE dispatch (both the sequential and `--workers N` paths -
  `_cluster_origin_groups_by_node`/`_compute_journeys_for_node_cluster`) so
  every point sharing a node is processed back-to-back with ONE eviction at
  the end of the whole cluster. A pure performance fix, verified with a
  correctness-preserving test suite - real win size depends on how many
  future per-crop points collapse onto shared nodes, not yet measured
  against real per-crop data (that feature doesn't exist yet).
- **Contraction Hierarchies / Transit Node Routing — investigated and
  rejected**, for the same per-crop-cultivation scaling problem. Both are
  already bundled in the installed `scgraph==3.5.0`
  (`contraction_hierarchies.py`, `transit_node_routing.py`) and looked
  structurally right on paper: one-time whole-graph preprocessing per
  product class, then cheap arbitrary-pair queries with no per-origin tree
  needed at all - `algorithm_fn="contraction_hierarchy"`/`"tnr"` are
  confirmed drop-in swaps for `"cached_shortest_path"` in
  `GeoGraph.get_shortest_path` (same call signature, same
  `{"path", "length"}` return shape), and CH's search result was confirmed
  by reading `contraction_hierarchies.py` directly to already unpack
  shortcuts back to real graph edges before returning the path - so
  `journey._edge_modes_and_km`'s decomposition would have needed no
  changes. **Rejected purely on measured preprocessing cost**: a real CH
  build against the actual ~1.4M-node combined graph did not finish in 25+
  minutes (memory still climbing past ~4.5GB, killed rather than let run
  further) - `scripts/spike_ch_scaling.py`'s synthetic-grid-graph scaling
  test (a standard stand-in for sparse, road-like connectivity) confirmed
  why: measured CH build time on 100/900/3,600-node grids showed clearly
  SUPER-LINEAR growth (4x more nodes took 64x longer to preprocess, fitting
  roughly `N^3` between the last two points), which would put a real
  1.4M-node build far beyond any practical wait. This is a property of
  `scgraph`'s specific pure-Python implementation (no compiled
  acceleration, and CH is known in the literature to scale efficiently with
  a properly optimized witness-search/priority-queue implementation) not a
  fundamental limit of the CH/TNR algorithms themselves - but from this
  project's perspective, with the tooling actually available, it's not
  usable at this graph's scale. See `scripts/spike_ch_tnr_routing.py`
  (the abandoned full-graph correctness/timing spike) and
  `scripts/spike_ch_scaling.py` (the scaling measurement that explains why)
  for the full methodology.

**Connect all countries** — coverage **90.4% → 100%** of pairs, full run
still minutes. What actually happened, including a wrong turn:

- *The real cause was not missing ports.* 12 countries had **zero** decided
  pairs (Spain, Andorra, Guadeloupe, DR Congo, Haiti, Anguilla, Dominica,
  Guernsey, Jersey, Timor-Leste, Åland, St Pierre & Miquelon) - ~9.5% of all
  pairs, i.e. essentially the whole old "9.6% undecidable". Spain, Haiti and
  Guadeloupe already had Major/Minor ports and large airports. The cause was
  **centroid snapping onto isolated network fragments** (Spain -> a 4-node
  road fragment, Andorra 41, Guadeloupe 52, DR Congo 12) while the main
  network was only 4-60 km away. Fixed in `journey.build_mode_kdtree` /
  `journey_for_pair_with_road_fallback`: the fallback snaps onto the nearest
  road node of the *main* (largest connected) network, keeps an endpoint that
  is already on it, and refuses snaps beyond `MAX_SNAP_APPROACH_KM` (150 km).
- *First attempt (wrong turn):* I assumed missing ports/airports and added
  every Small port and medium airport (1,499 ports, 5,280 airports). Air is a
  complete graph, so 5,280 airports = ~27.9M edges (92% of the graph); one
  per-origin shortest-path tree went from ~3 s to ~67 s and a full run from
  ~3 min to ~1.5 h (plus 449 MB cache, ~2.8 GB/process). I had measured build
  time and memory but not per-origin tree time. Hence
  `scripts/spike_graph_scale_check.py`, to run after any change to the hub set.
- *Final design (your idea + hub-and-spoke):* Small ports only where no
  Major/Minor port is within 200 km (or the country has none) - Guatemala's
  Small ports are 887 km from the nearest Major/Minor port (GT->DE road leg
  1,384 -> 633 km); 812 ports total. Large airports are complete-graph hubs;
  medium airports (851 of 4,107, only where no large airport is within 300 km
  or the country has none) are spokes linked to their 3 nearest hubs; 2,024
  airports total, air edges 1.38M (was 27.9M).
- *Measured:* cold build ~260 s, cache 78 MB, ~1.35 GB/process, first tree
  2-3 s per origin, full run **6.6 min with 2 workers**. Versus the old run:
  0 pairs lost, 5,788 newly decided; 34,214 of 54,482 previously decided
  pairs changed (mean total km 11,261 -> 11,075), but 81% of those changed by
  <10% and only 0.9% by >50%. The changes come from different nearest ports
  and from centroids that now snap onto a nearer new hub.
- *Side effect to be aware of:* 354 pairs that used no sea before now do
  (mean +50% km), e.g. Eritrea->Cameroon 4,119 km road -> 12,800 km with a
  sea leg. That is the untuned `SEA_COST_FACTOR = 0.25` (sea is 4x cheaper
  per km than road) now having ports to act on - it belongs to the cost
  tuning item below.

Full validation numbers and writeups for each item above are in git history
(`git log --oneline`; efficiency work `2d6d970`..`39eac5a`).

## Implemented, first full run pending

**Role-specific legs via rasters (cultivation, processing, consumption).**
Every distance used to be country-centroid to country-centroid. Each
`(country, role)` now has a raster-derived representative point that
**replaces** the centroid, and same-country legs use a weighted distance
instead of the disk formula. Method, data and commands are in `README.md`
("Role-specific legs"); the decisions and what turned out differently from the
plan:

- **Cultivation = CROPGRIDS (all crops, harvested area), not WorldCover.**
  WorldCover 2020+2021 is ~124 GB of 10 m tiles for a country-level point;
  CROPGRIDS is 807 MB already on the 0.05° grid used for everything, and the
  per-crop upgrade is just a different layer.
- **Common 0.05° grid, summed with numpy, not GDAL.** `rasterio.warp.reproject`
  with `Resampling.sum` did not finish the 26 MB built-up raster in 4+ minutes;
  the 30 arcsec grids sit on the 1/120° lattice (offset by 1-2 whole cells), so
  an exact 6×6 block sum takes ~20 s per file.
- **Natural Earth map units, not geoBoundaries CGAZ.** CGAZ merges overseas
  territories into their parent (FRA spans -178..172°) and lacks 49 of our 246
  countries; map units cover all 246 via `ISO_A2_EH`.
- **Between countries:** weighted medoid (K=1) per role. **Within a country:**
  weighted mean pairwise distance × calibrated `ROAD_CIRCUITY` (1.25), not
  centroid-to-centroid (E|X-Y| ≥ |E[X]-E[Y]|: centroid distance is ~0 when both
  roles spread over the country). Legs C→P, P→U, C→U are routed; **P→C is C→P
  transposed** (fertilizer-style flows) at no extra routing cost.
- **Checks (`scripts/spike_raster_inspect.py`, `spike_role_points_check.py`, 60
  tests):** world totals match (pop 7.84 B, built-up 4.30e10 m², cropland
  1.447 B ha); ≤ 0.15% of mass outside every country; all 667 raster points lie
  in their own country; snap distance median 4 km; Monte Carlo error median
  0.5%; the centroid code path still reproduces the committed output
  (15/15 pairs), and sequential and 2-worker role runs agree.
- **Cost:** 492 shortest-path trees (C and P origins) instead of 245, ~181k
  cached lookups: estimated ~15 min at `--workers 2` (not yet measured on a
  full run).

Known weak spots: 71 of 738 points fall back to the centroid (too few weighted
cells); DR Congo's cultivation point is replaced by its centroid (too far from
the network); one point per country and role is coarse for the US, Russia,
Brazil and Australia (medoids sit 400-3,200 km from the centroid); close
neighbours can pick up a sea leg from the untuned `SEA_COST_FACTOR` (Germany
→ France cultivation→processing came out 1,416 km via `rail,sea,road` against
920 km centroid-to-centroid) - the cost-factor item below matters more now.

**Graph realism: no Arctic route, and no arbitrary small-port choice.**

- **No Northern Sea Route.** `marnet` has real, connected edges tracing the
  Russian Arctic coast (Kara → Laptev → East Siberian → Chukchi → Bering
  Strait, peaking ~78°N) - with no ice model, the search happily routed e.g.
  Belgium → China straight over the pole (see `plot_product_journey_figure.py`'s
  chocolate journey, which surfaced this). Fixed with a static (this pipeline
  models no seasonality anywhere, so this is a permanent exclusion, not a
  summer-only allowance) bounding-box exclusion of that route
  (`network_graph.exclude_arctic_edges`, `config.ARCTIC_EXCLUSION_*`) -
  deliberately leaves the genuinely ice-free Norwegian/Barents Sea (Tromsø,
  Murmansk, Nordkapp) open. A judgment-call box, not sourced from an ice
  chart - retune the three constants if a specific route still looks wrong.
- **Minor ports no longer beat a nearby Major port arbitrarily.** Every
  Major/Minor port used to be an unconditional candidate hub node, so e.g.
  Dordrecht (Minor, NL, 14.7 km from Rotterdam) and Terneuzen (Minor, BE,
  43.0 km from Antwerpen) competed with their much bigger neighbour on a
  marginal road-km difference. Fixed with `ports._dedup_minor_ports_near_major`:
  a Minor port is dropped if a Major port - anywhere, not just its own
  country, since real port clusters straddle borders - is within
  `PORT_MINOR_DEDUP_RADIUS_KM` (100 km), with an escape hatch so no country
  is ever pruned to zero Major/Minor ports. 812 → 710 ports.
- **Inland waterway mode, and making it actually usable.** Added a fifth
  mode (`waterway.py`, HydroRIVERS v1.0, filtered by `ORD_FLOW` - see
  `config.py`'s comment for why not the similarly-named `ORD_CLAS`, and for
  how the threshold was chosen by cross-checking real European river
  discharges) - but it shipped inert: it only bridged into the graph via
  World Port Index ports, and WPI is a maritime index that structurally
  excludes real inland ports (confirmed: Basel, Duisburg, Mannheim,
  Strasbourg, Cologne, Vienna, Budapest, Belgrade all absent). Empirically,
  every tested river corridor (including Rhine Basel->Rotterdam) routed
  100% road, 0 km waterway. Fixed with `inland_ports.py`: UN/LOCODE
  (UNECE's global, public-domain trade-location registry) port-flagged
  locations, kept only where they snap within `INLAND_PORT_SNAP_KM` (15 km)
  of the waterway network - since UN/LOCODE's port flag alone doesn't
  distinguish sea from river ports. Real result: Duisburg, Cologne,
  Mannheim, Ludwigshafen, Strasbourg and Vienna's actual river port
  (Freudenau) all resolve correctly. Basel itself is a known miss - a
  genuine UN/LOCODE data gap (no Basel-area entry has both a port flag and
  coordinates), not something patched by hand.

**Product classes: different goods, different transport priorities.**
Every distance used to be computed with one global cost-factor set,
regardless of what's being shipped - but bulk grain essentially never
flies, fresh produce often does, frozen goods tolerate weeks at sea.
`config.PRODUCT_CLASSES` adds three more named cost-factor bundles
alongside the unchanged default (`general`): `bulk`, `fresh`,
`refrigerated`. Method, reasoning and commands are in `README.md`
("Product classes"); worth noting here:

- **One weighted graph per class, but ONE shared real-km graph underneath.**
  Confirmed by reading `scgraph`'s search algorithms directly: every one
  bakes edge weights in before Dijkstra runs and has no per-query custom
  weight hook, so a class's cost factors have to be baked into their own
  `GeoGraph` instance before it can be searched. First version built each
  class from scratch (~10-12 min cold, measured, per class - ~35 min total
  for 3 classes) - reconsidered after that real cost: `journey.build_combined_graph`
  now always returns the merged graph in real km (no scaling at all, cached
  ONCE to `COMBINED_GRAPH_CACHE_PKL`, shared by every class), and
  `journey.scale_combined_graph(combined_km, mode_ranges, cost_factors)`
  produces each class's weighted graph from it with one cheap pass over the
  edges. Verified directly against scgraph's source (not assumed) that this
  produces an IDENTICAL graph to scaling-before-merging: the "connector"
  last-mile snap edges `merge_with_other_geograph` creates are always real
  `haversine * circuity`, independent of whether the graph being merged in
  was pre-scaled, and `compute_components`/`mode_ranges` never depend on
  edge weights at all - so the one expensive part (loading 5 networks,
  every merge, the ~1.4M-node BFS) now happens exactly once, ever, no
  matter how many product classes exist. `cost_factors` is still threaded
  down to `_edge_modes_and_km` (unchanged from the first version) since
  real km is only ever recoverable by dividing a scaled weight back out by
  the SAME factor it was scaled with.
- **`refrigerated`'s cost bundle is deliberately not a uniform scale-up of
  `general`'s** - a uniform multiply of every factor by the same constant
  produces identical routes to `general` (Dijkstra with weights `w*k` picks
  the same path as weights `w`), which would have meant it didn't need its
  own graph at all. Checked as an actual invariant, not just asserted:
  `tests/test_config.py::test_refrigerated_is_not_a_uniform_scale_up_of_general`.
- **Scoped to centroid legs only for now** - role legs (cultivation/
  processing/consumption) × 4 product classes would be 12 separate journey
  computations, a combinatorial jump not worth taking before the
  single-dimension version is proven out (see "Bigger future work" below).
- **Cost:** one ~10-12 min cold build total (not per class) - see
  `scripts/spike_product_class_check.py` for a side-by-side comparison of
  real routes across all four classes, and confirmation that the per-class
  rescale step is seconds, not minutes.
- **First real routing comparison surfaced a genuine calibration finding**
  (exactly the "expect to retune" the cost bundles were flagged for): on
  long transoceanic pairs (Argentina→China, New Zealand→UK), `fresh`'s cost
  factors make sea expensive enough that the search finds long, contorted
  rail/waterway-heavy detours cheaper than either sea or the intended air
  route, rather than actually flying it - `AIR_COST_FACTOR` for `fresh`
  (1.8) likely needs to come down further relative to `fresh`'s de-cheapened
  sea (1.0) before air genuinely wins on ultra-long-haul pairs. Short/medium
  routes (Kenya→Netherlands, France→Germany) behaved sensibly. Not yet
  retuned - a deliberate judgment call to leave for a follow-up once more
  real routes have been reviewed, not something to iterate blindly.

**Generalized cost model — replaces the flat cost-factor bundles above.**
The "Product classes" entry above (and the "Finetune the cost factors" item
that used to sit here) both assumed a unitless, hand-tuned per-mode
multiplier. That's now replaced by `generalized_cost_methodology.md`'s
sourced formula: `edge_cost = km × [money_per_km(mode) ×
reefer_multiplier(mode, temperature) + VOT(urgency) / speed(mode)]`, plus a
one-time `transfer_time(hub_type) × VOT(urgency)` fee at every mode-change
hub. Cargo now varies along 3 independent axes - mode (already per-edge),
**urgency** (bulk/normal/fresh, replacing `general`/`bulk`/`fresh`/
`refrigerated`'s single mixed axis), **temperature** (ambient/refrigerated) -
giving `config.PRODUCT_CLASSES`'s 6 urgency×temperature classes, all peers
(no privileged untagged "default" class/file anymore).

- **Same-mode edge scaling needed zero structural change** -
  `scale_combined_graph`/`_edge_modes_and_km`'s existing
  multiply-then-divide-back-out mechanic generalizes for free; only the
  *values* populating `cost_factors[mode]` changed meaning, from a guessed
  ratio to a formula-derived EUR/km figure.
- **The one genuinely new problem: pricing the transfer fee without
  double-counting it at a hub used by multiple sub-networks.** Verified
  against the real cached graph (Rotterdam, IJmuiden) that road/rail/
  waterway's merge-created "connector" nodes form a STAR, not a chain: every
  later merge's connector snaps directly onto road's (the first-merged, and
  therefore tie-break-winning, connector) - never onto another later
  connector. So a road↔sea crossing traverses 0 zero-weight
  connector↔connector hops, a road/sea↔{rail,waterway,air} crossing 1 hop,
  and a {rail,waterway,air}↔{rail,waterway,air} crossing 2 chained hops -
  yet every crossing, regardless of hop count, always consumes exactly TWO
  "approach" edges (the connector's own snap into its real network).
  Resolved by putting HALF the transfer fee on every approach edge and
  leaving connector↔connector edges untouched: the total collected per
  crossing is hop-count-independent by construction. See
  `journey._compute_hub_type_ranges`/`scale_combined_graph` and
  `tests/test_journey.py::test_hub_crossing_collects_exactly_one_transfer_cost_regardless_of_hop_count`.
- **`hub_type` (sea port vs any other hub) is location-based, not
  mode-pair-based** - any hub physically at a real seaport pays the slow
  96h rate regardless of which two modes are transferring there (e.g. a
  road↔rail transload at a port city). Deliberate: this is the only version
  that can be baked into static edge weights, so the router can actually
  route around expensive port transfers - a mode-pair-precise version would
  be more physically accurate but couldn't influence routing at all under
  `scgraph`'s constraints (no per-query custom weight hook).
- **New output field**: `total_cost_eur_per_tonne` (the path's real
  generalized cost, previously deliberately never surfaced since it was a
  meaningless unitless figure - see `journey.py`'s module docstring). Named
  "per tonne" because `money_per_km`/VOT are EUR/tonne-km and EUR/tonne-hour
  and this pipeline has no shipment-weight axis.
- **Self-distance/within-country cost** (`postprocess.compute_self_cost`) is
  an extrapolation beyond the methodology doc, not a literal spec
  requirement: the road per-km generalized cost, no transfer fee (no hub
  crossing for a same-country leg).
- **Road rest time (12 h at full speed, then half speed per continuous road
  run).** Path-dependent, so not expressible as a static edge weight and a
  layered graph (state = km driven so far) would multiply the graph 6-8x and
  break the per-origin tree cache. Measured on 144 pairs x 4 classes (12
  origin countries x 13 destinations, role points): pricing road at the
  long-haul (half-speed) rate in the graph and refunding the free 12 h on the
  chosen route (`config.PRODUCT_CLASSES[...]["road_long"/"road_free_km"/
  "road_rebate_per_km"]`, `journey.road_runs`/`road_free_rebate`) picks routes
  within 0.02% (mean; max 2.1%) of the best of {today's weights, half-speed,
  in-between} scored by the exact rule, at zero extra routing cost; two trees
  per origin would only gain <=0.4% for 2x the runtime. Effect: `normal_ambient`
  -35% road km, 30% of routes change, +6.1% mean cost; `normal_refrigerated`
  -29%, +3.7%; `bulk`/`fresh` ~unchanged. It does **not** by itself move
  Nigeria->UAE off the road: normal-class sea is 1,968 EUR/t vs ~1,430 for the
  penalised truck (sea: 26 km/h makes it time-dominated, ~2x network detour,
  96 h port holds). Levers if trucks should also lose those lanes: the sea
  side, or a stronger `ROAD_LONG_HAUL_SPEED_FACTOR` (~0.25 flips it).
  `scripts/spike_road_rest_time.py`. Side finding, not fixed: the reported cost
  is scgraph's `length`, which counts the off-graph snap distance to the nearest
  node at 1 EUR/km (13-34 EUR on the Nigeria pairs, 1-3% of a normal-class
  cost).

- **Air per-flight cost (short-haul vs long-haul air).** After the rest-time
  rule, Nigeria->UAE became road + a 278 km air hop + road. Cause: air was a
  flat 0.55 EUR/tkm (back-calculated from ~8,500 km lanes) with no per-flight
  cost, and an airport hub crossing costs 18 h x VOT (45 EUR at `normal`)
  against 96 h (240 EUR) at a seaport - air was the cheapest "ferry" in the
  model (35 of 144 sampled `normal_ambient` routes contained air, median leg
  130 km). Air edges are individual flights (hubs are a complete graph, spokes
  link to 3 hubs), so a per-leg cost is a static additive weight - no rebate
  machinery like the road rule. `leg_cost = AIR_FIXED_COST (400) + marginal
  rate x km`, marginal rate re-anchored so 8,500 km costs what it did. A
  distance-tiered rate was rejected (cliff at the threshold: the router would
  split or stretch flights); fixed + variable is its continuous, monotone form.
  Effect (144 pairs): `normal` classes lose every non-Turkey air leg under
  500 km (23 -> 0), 25 routes change, +0.9-1.2% mean cost, -5-7% road km;
  `fresh` keeps its flights (median leg 5,510 -> 6,538 km, +2.1% cost).
  Honest consequence: the hops were masking the truck - Nigeria->UAE is now a
  single 8,255 km truck run (~1,443 EUR/t vs sea ~1,968), so the levers from the
  rest-time entry (sea side, factor ~0.25) still apply.
  **Found, not fixed:** Turkey's cultivation point snaps to an inland
  *waterway* node 8.6 km away whose fragment connects onward only via an 87 km
  air leg, so every Turkey-origin route starts with that hop (and now pays
  ~+400 EUR for it). Role points should snap to the road/rail network, not
  any-mode-nearest. Also open: a short-sea/ferry mode (bridging water gaps by
  sea currently costs 2 x 96 h port holds).

## Bigger future work

**Follow-ups to the role-specific legs.**

- **Per-crop cultivation points** (other CROPGRIDS layers). A one-off preview exists:
  `scripts/plot_product_journey_figure.py` computes the crop-specific cultivation point
  (coffee: Minas Gerais, 547 km from the all-crops point; also cocoa, orange, cotton) and
  routes four example journeys. One finding from there still feeds the cost-tuning item
  above: rail can beat a short sea leg (Rotterdam -> Genoa) - the other finding, the
  Arctic route, is fixed (see "Graph realism" above). 173 crops × 246
  countries = ~42k points, ~35 h of shortest-path trees at today's per-origin
  cost: cannot be precomputed as a matrix. Origin-node deduplication (see
  "Journey-stage efficiency" above) helps for free wherever crop-specific
  points collapse onto shared graph nodes (e.g. sparse-cropland fallbacks to
  the same country centroid), but doesn't change the underlying per-distinct-
  origin cost - Contraction Hierarchies/Transit Node Routing were investigated
  as a structural fix and rejected (preprocessing itself doesn't scale to this
  graph size in the installed `scgraph`, see the same section). Still needs
  either an on-demand path (the webapp below), a handful of crop groups
  instead of all ~174, or a genuinely faster shortest-path implementation.
  **Phase 1 of a full implementation plan is now built but deliberately NOT
  run** (the points layer only - no journey-stage/CLI/output wiring yet):
  `country_points.compute_cultivation_by_crop_table` computes one weighted
  medoid per (country, crop) plus per-crop within-country distances,
  reusing `compute_role_tables`' exact sampler/seeding building blocks (with
  a real per-crop seed offset - the figure script's ad hoc preview hardcodes
  one placeholder, which would silently duplicate draws across crops if
  reused for more than one at a time); `rasters.iter_cropland_by_crop`
  yields the 174 CROPGRIDS layers one at a time (a generator, not a dict -
  all 174 held at once would be ~36 GB). Runnable scripts, both untried
  against real data: `scripts/compute_cultivation_by_crop.py` writes
  `cultivation_points_by_crop.csv` and `within_country_distances_by_crop.csv`;
  `scripts/spike_cultivation_by_crop_diagnostic.py` is a cheap
  (minutes, no sampling) tally of how many (country, crop) pairs actually
  clear `POINT_MIN_WEIGHTED_CELLS` versus falling back to the centroid - the
  one number that turns the tree-building part of the journey-stage
  estimate into a real one.
  **Phase 2 (journey-engine keys) is built too**: `journey.role_point_key`/
  `split_role_key` take an optional crop (`"BR|cultivation|coffee"`),
  `build_role_points(..., cultivation_by_crop=...)` swaps the single
  all-crops cultivation point per country for one per (country, crop), and
  `prepare_role_run(..., cultivation_by_crop=...)` threads it through;
  `role_leg_pairs` needed no change (it groups on `role`, still
  "cultivation" for every crop point) and origin-node clustering already
  collapses fallback crops onto one tree.
  **Correction to the earlier runtime estimate (~12-15h / ~35h serial, ~29h
  worst case):** that counted shortest-path *trees* only. Each cultivation
  origin then does ~490 pair lookups (processing + consumption of every
  other country); at the ~3-6 ms per lookup implied by the measured centroid
  and role runs that is ~21M lookups, i.e. roughly another 17-35h serial -
  about the same again as the trees. Realistic total: ~30-65h serial, ~4-8h
  at 8 workers. Unlike trees, node clustering does not shrink lookups (every
  crop point still needs its own destination rows), although fallback crops
  share identical coordinates and therefore identical results, so those could
  be computed once and copied. Separately, the pair bookkeeping does not
  scale to ~21M pairs as written: the materialised pair list, the
  resume-key set (`_load_existing_keys`), the JSONL checkpoint (~5 GB) and
  `fold_journeys_to_nested` (a ~21M-record dict) would each need
  redesigning - that is the Phase 3 output/scale work, not just a CSV
  column.
  **Phase 3 (scale-safe compute and output) is built, also not yet run**
  (`--legs roles --cultivation by-crop [--crops coffee,cocoa]`, needs
  `scripts/compute_cultivation_by_crop.py` first):
  - *Coordinate dedup* (`journey.dedupe_points_by_coordinates`): points with
    the same (country, role, lat, lon) collapse onto the first one; the
    alias map is stored in `data/raw/journeys_role_crop/_point_aliases.json`
    (merged across runs). Crops that fell back to a country's centroid are
    routed and checkpointed once - this removes their duplicate lookups,
    which node clustering alone could not.
  - *Sharded compute* (`compute_all_journeys(..., shards=, shard_path_for=,
    total_pairs=)`): one checkpoint per origin country, one graph load and
    one Pool for all shards, resume keys and pair lists only ever held for
    one shard. Only cultivation-origin legs are routed (`config.CROP_ROLE_LEGS`);
    processing -> consumption stays in the classic role output and P->C is C->P
    reversed. No raw-JSON step: nothing folds ~21M records into one dict.
  - *Streaming output* (`postprocess.write_role_crop_outputs`): one CSV per
    crop in `data/output/transport_distances_by_role_crop/` (~181k rows each),
    written while reading one shard at a time; same-country legs use each
    crop's own within-country entry, journeys missing from the checkpoint
    become `not_computed` rows (distinct from `no_path`).
  - Both new folders are gitignored (multi-GB, regenerable).
  Refined estimate, once `scripts/spike_cultivation_by_crop_diagnostic.py`
  gives R (the real, non-fallback (country, crop) pairs): distinct origins
  ~R + 246; ~13 h serial / ~1.7 h at 8 workers for R = 10k, ~26 h / ~3.3 h
  for R = 20k, ~54 h / ~7 h if all 42k are real, plus ~1-6 h for the points
  computation and ~15-25 min to write the CSVs. Combining with the 6 product
  classes would multiply the journey part by 6 (role legs still take no
  `cost_factors`).
- **More than one representative point per country and role (K>1).** Spike
  first: K=1 vs K=5 on the ~20 largest countries, adopt only where the
  distances move.
- **Nearest-match (earth mover's) within-country distance** as the lower bound
  next to the independent-pairing mean.
- The processing proxy (non-residential built-up) correlates strongly with
  population and includes retail/offices; a better industrial-food-processing
  proxy would be an upgrade.

**Product classes × role legs.** Product classes currently only apply to the
centroid run - a role-specific leg (e.g. Kenya cultivation → Netherlands
processing) always uses `config.DEFAULT_PRODUCT_CLASS`'s cost factors, even
though the underlying product obviously has its own class. Combining both
dimensions is 3 role legs × 6 classes = 18 separate journey computations
instead of today's 1 (centroid) + 3 (roles) = 4 - worth doing once the
single-dimension product-class version has had a full real run to
sanity-check the generalized-cost parameters against, not before.

**A small webapp to visualize a chosen route.** Given a country pair (or,
now that role points exist, an arbitrary point pair), show the actual route on a map —
which port/airport/border crossing it used, and the leg-by-leg mode
breakdown. Probably compute on demand per request rather than
precomputing/storing the full matrix (the ~3 minute full run makes either
viable, but on-demand sidesteps needing to store/serve the full matrix for
this use case) — still needs the graph build/load once per server start (or
a cached graph, already in place). Needs one small addition to `journey.py`:
`journey_for_pair` currently only returns aggregated km per mode, not the
actual `coordinate_path` polyline `get_shortest_path` already produces
internally — surfacing that would be the main new plumbing, the rest is
presentation. Optional / lower priority.
