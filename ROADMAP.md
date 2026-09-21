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

## Next up

**Finetune the cost factors.** `config.py`'s `SEA_COST_FACTOR`,
`AIR_COST_FACTOR`, and `RAIL_COST_FACTOR` bias the search toward realistic
mode choice — `AIR_COST_FACTOR` in particular is flagged in `config.py` as
this project's own unconfirmed guess, not derived from real data. Not yet
decided whether to calibrate against real freight cost/mode-share
statistics or tune exploratorily by eye — either is now practical given the
~3 minute full-run iteration loop (it wasn't, at ~3 hours).

## Bigger future work

**Sub-national legs via raster data (cultivation, processing, consumption).**
Right now every distance is country-centroid to country-centroid. A real
product's transport chain has three distinct roles — cultivation,
processing, consumption — each with its own location. Concrete datasets in
mind for each:

- **Cultivation**: ESA WorldCover initially (simple land-cover raster, has a
  cropland class); upgrade later to **CROPGRIDS** for per-crop granularity.
- **Processing**: **GHS-BUILT-S**, non-residential fraction — a proxy for
  industrial/commercial built-up activity.
- **Consumption**: **GHS-POP** — population grid.

The shift: for whichever role applies, a raster-derived representative
point **replaces** the country centroid, rather than being added on top of
it. A product's chain becomes cultivation-point → processing-point →
consumption-point, each a real location, not a country.

- **Between-country** legs (roles in different countries) reuse
  `journey.py`'s existing point-to-point `journey_for_pair` machinery
  directly — it's already coordinate-based, not country-based, under the
  hood, so no graph or routing changes are needed there.
- **Within-country** legs (two or more roles in the same country) need a
  **new** distance methodology to replace `postprocess.compute_self_distance`'s
  circular-disk formula. Open design question, not yet decided: a
  weighted-centroid-to-weighted-centroid distance (simple — one
  representative point per role) vs. a fuller area-weighted pairwise
  distance between the two raster distributions (more rigorous, heavier to
  compute) vs. a sampling/Monte Carlo approximation.

This is the biggest item here — it changes the unit of computation from
"country pair" to "arbitrary point pair." Needs its own dedicated planning
session (raster ingestion pipeline, per-country-per-role point computation,
the within-country methodology decision) before implementation starts.

**A small webapp to visualize a chosen route.** Given a country pair (or,
post-raster-work, an arbitrary point pair), show the actual route on a map —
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
