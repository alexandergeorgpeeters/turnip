# Roadmap

What shipped, and what's next, for the `transport` journey pipeline. See
`README.md` for how the pipeline works and how to run it.

## Completed

**Journey-stage efficiency** (full run: **~3 hours → ~3 minutes**,
confirmed on a real `--workers 8` run, not extrapolated):

- **Disk-cached combined graph** — `journey.load_or_build_combined_graph`
  pickles the built graph to `data/raw/combined_graph_cache.pkl`: ~400s cold
  build → ~3-5s reload. Delete the cache file (or pass `--no-graph-cache`)
  after changing a `*_COST_FACTOR` or a `scgraph` dataset version.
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

## Next up

**Finetune the cost factors.** `config.py`'s `SEA_COST_FACTOR`,
`AIR_COST_FACTOR`, and `RAIL_COST_FACTOR` bias the search toward realistic
mode choice — `AIR_COST_FACTOR` in particular is flagged in `config.py` as
this project's own unconfirmed guess, not derived from real data. Not yet
decided whether to calibrate against real freight cost/mode-share
statistics or tune exploratorily by eye — either is now practical given the
~3 minute full-run iteration loop (it wasn't, at ~3 hours).

## Bigger future work

**Follow-ups to the role-specific legs.**

- **Per-crop cultivation points** (other CROPGRIDS layers). A one-off preview exists:
  `scripts/plot_product_journey_figure.py` computes the crop-specific cultivation point
  (coffee: Minas Gerais, 547 km from the all-crops point; also cocoa, orange, cotton) and
  routes four example journeys. One finding from there still feeds the cost-tuning item
  above: rail can beat a short sea leg (Rotterdam -> Genoa) - the other finding, the
  Arctic route, is fixed (see "Graph realism" above). 173 crops × 246
  countries = ~42k points, ~35 h of shortest-path trees: cannot be precomputed
  as a matrix. Needs an on-demand path (the webapp below) or a handful of crop
  groups.
- **More than one representative point per country and role (K>1).** Spike
  first: K=1 vs K=5 on the ~20 largest countries, adopt only where the
  distances move.
- **Nearest-match (earth mover's) within-country distance** as the lower bound
  next to the independent-pairing mean.
- The processing proxy (non-residential built-up) correlates strongly with
  population and includes retail/offices; a better industrial-food-processing
  proxy would be an upgrade.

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
