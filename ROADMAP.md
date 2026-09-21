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
  Memory now stays flat (~1.1-1.3GB per process) regardless of run length or
  worker count.

Full validation numbers and writeups for each are in git history —
`git log --oneline` from `2d6d970` through `39eac5a` covers this work, one
commit per item above.

## Next up

**Connect all countries.** Real example that surfaced this: Guatemala has
**zero** Major/Minor-rated ports in the World Port Index data (only
Small/Very Small/unrated — 5 real named ports, none above "Small"), so every
Guatemala↔overseas journey currently roads ~1,000-1,400km to reach a port in
a neighboring country instead of using a real, functioning Guatemalan port.
This isn't a one-off: only **107 of 246 countries** have any Major/Minor
port today. Checked against the real data (not guessed):

- Including **Small**-rated ports brings port coverage from 107 → **190**
  countries (+83). Very Small/unrated ports were deliberately left out — a
  higher chance of non-cargo or unreliable entries at that tier.
- Airports have a much smaller gap: **218/246** countries already have a
  `large_airport`; including `medium_airport` adds **18** more (mostly small
  islands/territories).

**Decided, not yet implemented:** expand `ports.ALLOWED_PORT_SIZES` to
`{"Major", "Minor", "Small"}` and `airports.ALLOWED_TYPES` to
`{"large_airport", "medium_airport"}`. Requires invalidating
`combined_graph_cache.pkl` and a fresh full run to see the effect on overall
coverage (%) and on long-domestic-leg cases like Guatemala's.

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
