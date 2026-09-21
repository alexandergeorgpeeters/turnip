# transport

For every pair of ISO 3166-1 countries, decides one realistic multi-modal
**journey** — e.g. "France→Brazil: 42km road + 8,400km sea + 15km road" —
for use in Foodture's food-LCA transport-emission calculations. Built by
running a single cheapest-*cost* search over a unified graph combining real
road, rail, sea, and air networks, rather than leaving mode selection to a
downstream consumer.

## Journey: a unified multi-modal graph

One decided route per country pair, found by building a single weighted
graph combining real road, rail, sea, and air networks and running one
shortest-*cost* search — rather than hand-coding "if same landmass, do X,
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
  acquire, so air is a synthetic *complete graph* — every pair of
  `large_airport`-type airports (OurAirports, ~1,173 of them) directly
  connected by a great-circle edge (`× AIR_CIRCUITY_FACTOR`).
- These four networks are merged into one `GeoGraph` via `scgraph`'s
  `merge_with_other_geograph`, connected **only** at real hub coordinates:
  522 Major/Minor World Port Index ports bridge road↔sea and rail↔sea;
  1,173 large airports bridge road↔air and rail↔air. Road and rail are
  never merged directly with each other — they only meet transitively
  through a shared port/airport hub node (an intentional, realistic proxy
  for an intermodal terminal).
- Each network's edges are pre-scaled by a **relative cost factor**
  (`config.py`: `ROAD_COST_FACTOR=1.0`, `RAIL_COST_FACTOR=1/1.5≈0.667`,
  `SEA_COST_FACTOR=0.25`, `AIR_COST_FACTOR=4.0`) before merging, so the
  search minimizes *cost*, not raw distance — this is what makes it prefer
  rail over a marginally shorter road route, and cheap sea legs over
  expensive long-haul road/air, matching real-world modal-choice economics.
  `RAIL_COST_FACTOR` is an exact derivation (not a guess): it reproduces
  "prefer rail iff `rail_km ≤ 1.5 × road_km`". `SEA_COST_FACTOR` and
  `AIR_COST_FACTOR` are illustrative defaults reflecting real freight-cost
  ordering (sea cheapest per km, air most expensive) — tune them in
  `config.py` if better figures become available.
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
  by forcing both endpoints onto their nearest **road** node specifically
  (adding the real haversine "approach" distance) before giving up. This
  resolved 1,135 of 4,029 (28%) pairs that were otherwise undecidable in the
  full run, including AU↔NZ.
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

## Known limitations

- **`journey` coverage is ~90.4%** of non-self pairs (54,482 / 60,270) after
  the road-specific fallback; the remaining ~9.6% are genuinely undecidable
  (no cheap path found across road/rail/sea/air even with the fallback) —
  logged as `journey_undecidable_reason = "no_path"`, not treated as an
  error.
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
  meant to bridge (observed for ~19 of the 522+1,173 real hubs during
  construction), `merge_with_other_geograph` still bridges it via a long
  "last mile" edge rather than failing safely. In practice the enormous
  resulting cost makes the search avoid such edges unless there's truly no
  cheaper alternative.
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
```

## Setup

```
python -m venv .venv
.venv/Scripts/activate         # or source .venv/bin/activate on macOS/Linux
pip install -r requirements-lock.txt
pip install -e .
```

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

The full 30,135-pair matrix originally took **~3 hours serial**. Several
efficiency changes since then (see the roadmap below for the full
writeup and validation numbers on each) haven't yet been confirmed
against another real full run — deliberately: this project validates
changes with small representative samples rather than repeating the ~3h
run itself — but their combined effect should be substantial:

- The combined graph is now cached to disk after the first build
  (`data/raw/combined_graph_cache.pkl`) - a one-time ~2-4 minute cost
  becomes ~3-5s on every later run.
- The per-pair search uses `algorithm_fn="cached_shortest_path"` instead
  of `bidirectional_dijkstra` - measured ~17.76x faster per query,
  extrapolating to **~18 min** for the full search loop alone.
- Each country's nearest-graph-node lookup is resolved once instead of
  once per pair, and `journeys_pairs.jsonl` checkpoint writes are batched
  instead of flushed one at a time.
- `--workers N` parallelizes across origin countries (each worker keeps
  its own `cached_shortest_path` tree fully reused, never split across
  processes) - measured **2.49x** on a small real subset, likely an
  underestimate at the full 30,135-pair scale (see the roadmap).

**Memory:** each process (sequential run, or each `--workers` worker) holds
its own full graph copy - measured **~1.1-1.3GB** per process, flat
regardless of run length (see the roadmap's post-mortem for why this
needed fixing - it used to grow ~33MB per origin queried, unbounded).
Budget roughly `workers x 1.3GB` before starting a run with `--workers N`
on a memory-constrained machine.

## Output

`data/output/transport_distances.csv`: one row per ordered `(origin,
destination)` pair, **both directions plus self-rows** (246×246 = 60,516
rows) — columns `origin_iso2, origin_iso3, origin_name, destination_iso2,
destination_iso3, destination_name, journey_mode_sequence, journey_road_km,
journey_rail_km, journey_sea_km, journey_air_km, journey_transfer_km,
journey_total_km, journey_undecidable_reason`. Fully expanded (not one
direction only) so joining against directional trade-flow data is a plain
key lookup.

## Roadmap / wish list

Not implemented — ideas for future work, roughly in the order they'd
probably get tackled:

1. **Sub-national legs via Earth Observation crop data.** Right now every
   distance is country-centroid to country-centroid. A real product's
   transport chain has three distinct roles — farming, processing,
   consumption — each with its own location, which EO-derived crop-location
   data (e.g. cropland/crop-type maps like ESA WorldCereal or similar) could
   pin down more precisely than a country centroid. The key shift: these
   EO-derived points **replace** the country centroid for whichever role
   applies, rather than getting added on top of it — a product's chain
   becomes farming-point → processing-point → consumption-point, each an
   actual location, not a country. When all three roles fall in the same
   country this reduces to sub-national legs within it (farm→processing,
   processing→retail, as one might first picture it); when they don't
   (grown in country A, processed in country B, consumed in country C), the
   chain spans multiple countries and each leg routes point-to-point across
   whichever countries are actually involved. This is the biggest item
   here — it changes the unit of computation from "country pair" to
   "arbitrary point pair," but reuses `journey.py`'s combined graph and
   `get_shortest_path` machinery directly (already coordinate-based, not
   country-based, under the hood) rather than needing new routing logic.
2. **Make the journey stage fast enough to iterate on.** The full run takes
   ~3 hours, which makes tuning `config.py`'s cost factors (`SEA_COST_FACTOR`,
   `AIR_COST_FACTOR`, etc.) or fixing routing gaps impractical to iterate on.
   Investigated via `scripts/spike_journey_efficiency.py` against the real
   ~850k-node combined graph; results below.
   - **Cache the built combined graph to disk (DONE).**
     `journey.load_or_build_combined_graph` pickles
     `{graph, nodes, mode_ranges, component_of}` to
     `data/raw/combined_graph_cache.pkl` (`config.COMBINED_GRAPH_CACHE_PKL`) -
     measured ~150x faster than a cold build (~400s -> ~3s), reproduced
     reliably and consistently across many runs. This only removes the
     one-time build cost, not the ~3h query-loop cost below. Unversioned
     like `journeys_pairs.jsonl`: delete the cache file (or pass
     `--no-graph-cache` to `scripts/run_pipeline.py`) after changing a
     `*_COST_FACTOR` or a `scgraph` dataset version, since neither is
     auto-detected.
   - **`cached_shortest_path` vs `bidirectional_dijkstra` (DONE - adopted).**
     The first attempt (isolated on-graph microbenchmark showing ~18-20x,
     then inconclusive real-query validation that hit 44ms-1100+s timing
     for the same query on a different dev machine) was shelved rather than
     shipped - see git history for that writeup. Re-validated from scratch
     on a second machine via
     `scripts/spike_cached_shortest_path_validation.py`, deliberately using
     a small representative sample instead of another full run: 8 varied real
     countries (well-connected, island, geographically lopsided) x 40
     representative destinations x 3 repeated trials, using real off-graph
     centroid queries. Clean result, no repeat of the earlier noise: first
     call per origin ~3-4s (builds the tree), every subsequent call from
     that origin ~0.01-0.09s, mean **17.76x** speedup, **0 mismatches**
     across 293 compared distances against `bidirectional_dijkstra`.
     Extrapolated to the real ~122-destinations-per-origin workload: ~18
     min for the full 30,135-pair search loop, down from ~3 hours (~10x).
     Adopted in `journey_for_pair` (`algorithm_fn="cached_shortest_path"`),
     confirmed via `scripts/spike_cached_shortest_path_integration_check.py`
     that the actual production entry point
     (`journey_for_pair_with_road_fallback`) returns byte-identical results
     to the pre-switch values on a small set of known pairs.
   - **Contraction hierarchies (REJECTED).** ~20 minutes one-time
     preprocessing for this graph size, and even its best-case measured
     post-preprocessing query time didn't beat `cached_shortest_path`'s -
     not worth pursuing.
   - **Reuse each country's node-index lookup instead of re-snapping per
     pair (DONE).** `geokdtree.closest_idx()` is deterministic for a fixed
     graph, so re-deriving it once per PAIR each country appears in
     (~30,135 x 2 calls) was pure waste - `journey._build_country_node_index`
     now resolves it once per country (~245 x 2 calls) up front;
     `compute_all_journeys`/`retry_undecidable_journeys` pass the
     precomputed indices into `journey_for_pair_with_road_fallback`
     (`origin_idx`/`destination_idx`/`road_origin_idx`/`road_dest_idx`),
     which only falls back to deriving them itself when a caller (tests,
     a future point-to-point webapp) doesn't supply them. Only removes the
     *precheck* snap - `get_shortest_path()`'s own internal kdclosest snap
     still runs every call, since bypassing its coordinate-based API
     entirely wasn't judged worth the complexity for what's likely a
     microseconds-scale KD-tree lookup over ~850k points, not a meaningful
     share of `cached_shortest_path`'s per-pair cost.
   - **Batch `journeys_pairs.jsonl` checkpoint writes (DONE).** Was
     `out.write(...); out.flush()` after every single pair - this repo
     lives in a OneDrive-synced folder, which can add real per-write
     latency beyond a plain local disk. `journey._BatchedJsonlWriter` now
     buffers `config.CHECKPOINT_BATCH_SIZE` (200) records per write+flush,
     with any trailing partial batch flushed on exit (including on a
     crash, via its context-manager `__exit__`). Safe by construction:
     `--resume` only skips already-*written* keys, so losing an unflushed
     buffer on a crash just means those pairs get recomputed, not lost.
   - **Graph reduction via `GeoGraph.reduce()` (REJECTED).** scgraph ships
     a real reduction feature (bypasses degree-2 "pass-through" chain
     nodes with shortcut edges, transparently expanding paths back
     afterward) - traced directly from its source
     (`graph_utils.py`/`graph_reducer.py`), not guessed at. Validated via
     `scripts/spike_graph_reduction_validation.py` against the real graph,
     comparing full `journey_for_pair` results (not just total km) for the
     same 8-country x 40-destination sample used for `cached_shortest_path`,
     before vs. after calling `combined.reduce(iterations=-1)` on the same
     process. Result: only a modest **1.37x** query-loop speedup (30.2s ->
     22.0s for 317 pairs) against a real, substantial one-time cost
     (**104s** for `reduce()` itself on the ~850k-node graph) - and **8
     genuine mismatches**, all on the same destination (Montserrat, a tiny
     island where the port and airport sit almost exactly on top of each
     other): `mode_sequence` came back with a spurious extra `air` leg
     (e.g. `road,sea` -> `road,sea,air`) despite total/per-mode km being
     unaffected (a 0km round-trip detour through an air connector node and
     straight back). Root-caused to `expand_path()`'s handling of
     boundary-node shortcuts at hubs with multiple near-zero-distance
     connector edges (several merges landing connector nodes at
     effectively the same coordinate, which this project's own topology
     does intentionally at ports/airports) - a real quirk in how the
     reduced graph's shortcuts get built, not a mistake in this project's
     own integration (the required `_edge_modes_and_km` fix,
     `combined.graph_object.graph` -> `.unreduced_graph`, was applied and
     is harmless/a no-op when `reduce()` is never called - kept regardless
     of this rejection, since any future `reduce()` use anywhere on a
     shared `GeoGraph` would otherwise silently corrupt mode decomposition).
     Not adopted: modest gain, real cost, and a correctness defect in the
     one field (`mode_sequence`) this project actually reports.
   - **Multiprocessing (`--workers N`) (DONE - implemented, opt-in).**
     `scripts/run_pipeline.py --stage journey --workers N` dispatches
     `journey.compute_all_journeys` to a `multiprocessing.Pool`, one task
     per ORIGIN country (`_group_pairs_by_origin`/
     `_compute_journeys_for_origin`) rather than splitting an origin's
     destinations across workers - keeps each worker's own
     `cached_shortest_path` tree fully reused instead of rebuilt
     redundantly in more than one process. The main process always
     loads/builds the combined graph once first (warming/refreshing the
     on-disk cache) before spawning any workers, so every worker's own
     `_init_worker` load is a fast cache read, not N redundant ~400s cold
     builds racing to write the same cache file. Defaults to `workers=1`
     (old sequential behavior, unchanged). Validated via
     `scripts/spike_multiprocessing_validation.py`, which runs the actual
     production entry point (not a stand-in) against a small real
     20-country subset (190 pairs): **0 mismatches** across every field
     comparing `workers=1` vs `workers=4` output, **2.49x** speedup
     (111.2s -> 44.6s). That speedup is likely an underestimate for the
     real ~30,135-pair run - this small subset has only ~10 destinations
     per origin, so each origin's fixed ~3-4s `cached_shortest_path`
     tree-build cost dominates far more here (for both the sequential and
     parallel timings) than it would at the real ~122-destinations-per-origin
     scale, where that fixed cost is amortized much better.
   - **Post-mortem: unbounded `cached_shortest_path` memory growth, found
     on a real `--workers 8` full run (FIXED).** The run "completed" in
     ~94s instead of the expected ~15-20 min, with 13,605 of 30,135 pairs
     (45%) failing with `MemoryError`. Root cause: scgraph's
     `cached_shortest_path` caches a full distance/predecessor tree
     **per origin, forever** (`Graph.__cache__`, no built-in eviction) -
     measured at **~33MB per origin** on this ~850k-node graph, on top of
     a ~1.1GB per-process baseline (graph + KD-trees). That's fine in a
     single process for a *small* sample (every validation spike in this
     project used well under 30 origins), but scales to **~8GB in one
     process by the end of a real ~245-origin full run**, and gets
     **multiplied by worker count** when parallel - 8 workers x their
     growing footprint exceeded this machine's 15.7GB RAM well before
     finishing. This risk existed the moment `cached_shortest_path` was
     adopted (see above) but went undetected because nothing had run a
     real full-scale journey stage since - only small representative
     samples, per this project's own validation methodology, which
     (correctly, for correctness checks) never exercises this kind of
     long-run resource growth. Fixed with `journey._evict_origin_cache`:
     since `compute_all_journeys` always finishes ALL of an origin's
     destinations before moving on and never revisits that origin, its
     tree is safe to evict the instant that origin's group is done -
     both the sequential and parallel paths now do this. Verified on the
     real graph: memory stayed flat at **~1.13GB** across 80 simulated
     origins (vs. growing to ~2.1GB after just 30 origins before the
     fix), with 0 impact on results (same tree, just rebuilt on the rare
     case it's needed again - a correctness non-issue, confirmed by
     `test_evict_origin_cache_clears_cached_tree_without_breaking_later_queries`).
     The corrupted run's checkpoint data was recovered by restoring the
     previous complete, correct run (predating `--workers`) rather than
     recomputing - the underlying journey values were never wrong, only
     this one failed run's crash-artifacts were.
3. **A small webapp to visualize a chosen route.** Given a country pair (or,
   post-item-1, an arbitrary point pair), show the actual route on a map -
   which port/airport/border crossing it used, and the leg-by-leg mode
   breakdown. Probably compute on demand per request rather than
   precomputing/storing the full matrix, which sidesteps needing the ~3 hour
   batch run at all for this use case (though it still needs the ~2-4 minute
   graph build once per server start, or a cached graph per item 2). Needs
   one small addition to `journey.py`: `journey_for_pair` currently only
   returns aggregated km per mode, not the actual `coordinate_path` polyline
   `get_shortest_path` already produces internally - surfacing that would be
   the main new plumbing, the rest is presentation.
