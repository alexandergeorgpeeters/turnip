# transport

Road/sea/air/rail transport distances between every pair of ISO 3166-1
countries, for use in Foodture's food-LCA transport-emission calculations.
In addition to independent per-mode candidate distances, the pipeline
decides one realistic multi-modal **journey** per country pair (see
"Journey: a unified multi-modal graph" below) — e.g. "France→Brazil: 42km
road + 8,400km sea + 15km road" — rather than leaving mode selection to a
downstream consumer.

## Method

Road/sea/air are ported directly from Ecobalyse's distance pipeline
([MTES-MCT/ecobalyse](https://github.com/MTES-MCT/ecobalyse),
`data/common/distances/`, MIT license) — same formulas, same road-graph
approach, same curated edge overrides, credited here. The only change is
country *coverage*: Ecobalyse computes real pairwise distances for a curated
~25-country subset of its own app's needs (everything else is collapsed into
~11 region proxies, e.g. all of "Eastern Europe" uses Czechia's coordinates
as a stand-in). This project runs the same method over every real ISO 3166-1
country instead. Rail is new (not part of Ecobalyse's method — see below),
self-distance is computed rather than a flat constant (see below).

For each pair of countries:
- **air** = geodesic distance (`geopy`) × 1.05 circuity factor
- **road** = geodesic distance × 1.21 circuity factor, *if the two countries
  are road-connected*, else `null`. Road-connectivity is determined by
  connected components of an undirected land-border graph (from
  `countryinfo`'s border data), plus a tiny curated override list inherited
  from Ecobalyse: add `ES–MA` (Gibraltar strait ferry); remove `PA–CO`
  (Darién Gap, no through road) and `FR–BR` / `FR–SR` (French Guiana's land
  borders aren't a mainland-France road route).
- **sea** = via the [`searoute`](https://pypi.org/project/searoute/) package
  (maritime network shortest-path routing).
- **rail** = via the [`scgraph`](https://pypi.org/project/scgraph/) package's
  bundled `world_railways` geograph (a real, OSM-derived global rail network,
  MIT-licensed code / [OpenStreetMap](https://www.openstreetmap.org/copyright)
  ODbL-licensed data) — real Dijkstra-routed shortest paths between country
  centroids, not a road-distance proxy. `null` if the two centroids' nearest
  rail-network nodes are more than `RAIL_MAX_SNAP_KM` (200km) away, or if no
  rail path connects them at all (the common case — rail connectivity is far
  sparser than road: only ~10% of a random country-pair sample had any rail
  path at all in benchmarking). Validated via `scripts/spike_rail_graph.py`
  before integration: the network correctly splits into ~787 real
  disconnected components (not one over-connected blob) and never falsely
  routes across known-impossible gaps (Darién Gap, UK–Ireland, Tokyo–Seoul,
  Havana–Miami, India–China all correctly return no path). This is new
  methodology, not part of Ecobalyse's pipeline (Ecobalyse has no rail mode
  anywhere in its methodology).
- **self-distance** (origin == destination): computed per country from its
  land area, modeling the country as a circular disk — the mean distance
  between two uniformly-random points in a disk of area A is
  `r = sqrt(A/π)`, `mean ≈ 0.9054·r ≈ 0.5108·sqrt(A)`. Applied identically
  to `road`/`air`/`rail`; `sea` stays `null` (no domestic sea leg modeled).
  Replaces Ecobalyse's original flat 500km constant, which is kept only as
  a fallback (`SELF_DISTANCE_FALLBACK` in `config.py`) for the case where a
  country's area is unavailable.

## Journey: a unified multi-modal graph

The `road_km`/`sea_km`/`air_km`/`rail_km` columns above are independent
whole-country candidates (each as if the entire trip used only that mode).
Separately, the `journey_*` columns give **one decided route** per country
pair, found by building a single weighted graph combining real road, rail,
sea, and air networks and running one shortest-*cost* search — rather than
hand-coding "if same landmass, do X, else build a 3-leg route via a curated
port." This also means port/airport selection **emerges from the search
itself** (e.g. USA→China naturally routes via a Pacific port, USA→Germany
via an Atlantic one) instead of requiring a curated "representative port
per country" table.

**How the graph is built** (`src/transport/network_graph.py`,
`src/transport/journey.py`):
- **Road**: `scgraph`'s `world_highways` geograph (real OSM road topology —
  separate from `road_graph.py`'s simplified model used for the standalone
  `road_km` column).
- **Rail**: `scgraph`'s `world_railways` (the same dataset the `rail_km`
  column uses).
- **Sea**: `scgraph`'s `marnet` maritime network (separate from the
  `searoute` package used for the standalone `sea_km` column, but from the
  same underlying network family).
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
authoritative country list, joined to centroid + border data from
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
  formula below.

Full detail in `data/raw/reconciliation_report.json` (generated by
`country_list.py`).

## Known limitations

- **Ferry coverage is not global.** Only the single Gibraltar-strait override
  inherited from Ecobalyse exists. Real-world ferry-served pairs without a
  curated override (UK–Ireland, Japan–South Korea, Sri Lanka–India, etc.)
  will show `road: null` even though ferry transport exists in practice.
  Expanding this list globally was explicitly out of scope for this project
  (method kept identical to Ecobalyse's).
- **Self-distance models each country as a circular disk** of its real land
  area — a simplification with no internal road/rail network detail, no
  floor for micro-states (Vatican's ~0.49km² area yields a self-distance of
  ~0.36km), and no adjustment for a country's actual shape or transport
  network density.
- **`sea` may be `null`** for pairs where `searoute` raised an exception;
  such pairs are logged to `data/raw/failed_sea_pairs.log`. Same 0% failure
  rate observed on a stratified benchmark sample (landlocked + island pairs)
  as in the full run.
- **`rail` coverage depends on OpenStreetMap tagging completeness**, not just
  real-world rail connectivity — e.g. Madrid↔Lisbon centroid-level routing
  succeeded in testing, but Madrid↔Lisbon by exact city coordinates failed
  because Lisbon's nearest node sits in an isolated OSM data fragment not
  stitched to the main network, despite Spain↔Portugal obviously having real
  rail. `rail` also doesn't model gauge breaks (a route may cross a real
  break-of-gauge point transparently, since physically-continuous track is
  treated as connected regardless of operational gauge changes) and, like
  road/sea/air, uses country *centroids* — for geographically lopsided
  countries (Canada, Russia, Australia, Brazil) the centroid can be far from
  the country's actual rail-served population centers, e.g. Canada's
  centroid sits near an isolated northern branch line, not the continental
  network. `rail` failures are logged to `data/raw/failed_rail_pairs.log`;
  the (overwhelmingly common) case of no rail path existing at all is *not*
  logged there, since it's the expected/routine result, not a failure.
- **3 countries excluded** entirely (see Country coverage above).
- **`journey` coverage is ~90.4%** of non-self pairs (54,482 / 60,270) after
  the road-specific fallback; the remaining ~9.6% are genuinely undecidable
  (no cheap path found across road/rail/sea/air even with the fallback) —
  logged as `journey_undecidable_reason = "no_path"`, not treated as an
  error.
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
  "last mile" edge rather than failing safely, unlike `RAIL_MAX_SNAP_KM`'s
  explicit cap for the standalone `rail_km` column. In practice the enormous
  resulting cost makes the search avoid such edges unless there's truly no
  cheaper alternative.

## Pipeline

```
country_list.py ──► country_list.csv, reconciliation_report.json
       │
       ▼
compute_distances.py ──► distances_pairs.jsonl (checkpoint) ──► distances_raw.json
       │       (road/air: geodesic formula; sea: searoute; rail: scgraph)
       ▼
journey.py ──► journeys_pairs.jsonl (checkpoint) ──► journeys_raw.json
       │       (builds the unified road+rail+sea+air graph once, then one
       │        cheapest-route search per pair - see "Journey" above)
       ▼
postprocess.py ──► transport_distances.csv (wide, primary)
                    transport_distances_long.csv (tidy/long, secondary)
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
python scripts/run_pipeline.py --stage compute --workers 1   # ~25-30 min serial, see below
python scripts/run_pipeline.py --stage journey                # ~3 hours, see below
python scripts/run_pipeline.py --stage postprocess
```

`compute` and `journey` are both resumable — they checkpoint every pair to
`data/raw/distances_pairs.jsonl` / `data/raw/journeys_pairs.jsonl` as they
go, and skip already-computed pairs on restart (`--no-resume` to force a
clean recompute). Neither checkpoint's schema is versioned — if a stage's
output shape changes (e.g. a new mode or column), back up/remove its
`.jsonl` file first rather than resuming into a mismatched format.

### Runtime

A stratified benchmark (150 pairs, including landlocked and island
countries) via `scripts/benchmark_searoute.py` measured ~8ms mean per
`searoute` call with 0% failures, extrapolating to ~4 minutes serial for
road/sea/air alone. Rail adds `scripts/benchmark_scgraph_rail.py`'s ~50ms
mean per `scgraph` call (slower than `searoute` per-call, but 0% *failure*
rate once "no rail path" is correctly classified as routine rather than a
failure — see Known limitations), extrapolating to **~25-30 minutes serial**
for the full 30,135-pair matrix including rail — still well under the
threshold where parallelizing (`--workers N`, via `ProcessPoolExecutor`)
would be worth the added complexity (and the `scgraph` `GeoGraph` object's
picklability/reload cost under multiprocessing is unconfirmed), so the full
run uses `--workers 1`.

`journey` is far more expensive: building the combined graph is a one-time
~2-4 minute cost, but the full 30,135-pair matrix took **~3 hours serial**
in practice (this stage doesn't currently support `--workers N` — each
worker would need its own multi-hundred-MB graph copy, a real but
not-yet-implemented optimization worth revisiting if this pipeline needs to
be re-run often, e.g. after tuning the cost factors in `config.py`).

## Output

`data/output/transport_distances.csv` (primary deliverable): one row per
ordered `(origin, destination)` pair, **both directions plus self-rows**
(246×246 = 60,516 rows) — columns `origin_iso2, origin_iso3, origin_name,
destination_iso2, destination_iso3, destination_name, road_km, sea_km,
air_km, rail_km, road_connected, rail_connected, journey_mode_sequence,
journey_road_km, journey_rail_km, journey_sea_km, journey_air_km,
journey_transfer_km, journey_total_km, journey_undecidable_reason`. Fully
expanded (rather than one direction only, as Ecobalyse stores internally)
so joining against directional trade-flow data is a plain key lookup. The
`journey_*` columns are the single decided route per pair (see "Journey"
above); the plain `road_km`/`sea_km`/`air_km`/`rail_km` columns remain
independent whole-route candidates, unrelated to which mode(s) `journey_*`
actually selected.

`data/output/transport_distances_long.csv`: same data, tidy/long format
(`origin_*, destination_*, mode, distance_km`), for R/ggplot-style workflows.

## Validation against Ecobalyse

`scripts/validate_against_ecobalyse.py` diffs our computed distances against
Ecobalyse's published `public/data/transports.json` for the ~25 real
countries that overlap (region-proxy pseudo-codes like `REO`/`REE` are
naturally excluded, since they're not real ISO codes in our country list).
Air/road are expected to match almost exactly (deterministic formula, >1%
flagged); sea gets a looser 10% tolerance (searoute package/network-data
versions may differ between runs). Self-distance is reported informationally
only (not pass/fail), since it's now computed per-country rather than
Ecobalyse's flat 500km constant. **Neither rail nor journey is validated
here at all** — Ecobalyse has no rail mode, and no real multi-modal
port-routed journey concept, anywhere in its methodology to diff against;
see `scripts/spike_rail_graph.py` / `scripts/spike_road_graph.py` /
`scripts/spike_sea_graph.py` / `scripts/spike_journey_integration.py` for
their own (connectivity-plausibility and hand-picked-pair based, not
Ecobalyse-diff based) validation instead. Results: see
`data/raw/ecobalyse_diff_report.csv` after running.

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
2. **Drop the Ecobalyse comparison entirely.** `scripts/validate_against_ecobalyse.py`
   and `data/external/transports.json` exist to sanity-check road/sea/air
   against Ecobalyse's published numbers, but nothing downstream actually
   consumes Ecobalyse's data or method beyond that comparison. Worth cutting
   loose: delete the validation script and reference data, and re-word the
   README's "ported from Ecobalyse" framing to describe the method on its
   own terms. Smallest, lowest-effort item on this list — mostly deletion.
3. **Make the journey stage fast enough to iterate on.** The full run takes
   ~3 hours, which makes tuning `config.py`'s cost factors (`SEA_COST_FACTOR`,
   `AIR_COST_FACTOR`, etc.) or fixing routing gaps impractical to iterate on.
   Concrete directions, roughly cheapest-to-try first:
   - **Cache the built combined graph to disk** (e.g. pickle) so repeated
     runs skip the ~2-4 minute network-loading/merging step - currently that
     cost is paid on every invocation, including the retry pass.
   - **`scgraph` supports a `contraction_hierarchies` algorithm** as an
     alternative to the default `bidirectional_dijkstra` - built for exactly
     this shape of problem (one-time preprocessing, then many fast repeated
     queries against the same static graph). Worth benchmarking against the
     ~30,135-query workload; requires `kdclosest` snapping throughout, which
     is already what this project uses by default.
   - **Multiprocessing** (`--workers N`, mirroring `compute_distances.py`'s
     pattern) - deferred originally because each worker needs its own full
     graph copy (a real memory/build-time cost), but combined with on-disk
     graph caching (above) that cost drops substantially.
4. **A small webapp to visualize a chosen route.** Given a country pair (or,
   post-item-1, an arbitrary point pair), show the actual route on a map -
   which port/airport/border crossing it used, and the leg-by-leg mode
   breakdown. Probably compute on demand per request rather than
   precomputing/storing the full matrix, which sidesteps needing the ~3 hour
   batch run at all for this use case (though it still needs the ~2-4 minute
   graph build once per server start, or a cached graph per item 3). Needs
   one small addition to `journey.py`: `journey_for_pair` currently only
   returns aggregated km per mode, not the actual `coordinate_path` polyline
   `get_shortest_path` already produces internally - surfacing that would be
   the main new plumbing, the rest is presentation.
