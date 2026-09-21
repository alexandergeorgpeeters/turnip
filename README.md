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
  acquire, so air is a synthetic *hub-and-spoke* graph (OurAirports). The
  ~1,173 `large_airport`s are **hubs**: a complete graph, every pair directly
  connected by a great-circle edge (`× AIR_CIRCUITY_FACTOR`). Medium airports
  are added as **spokes** only where no large airport is within
  `AIRPORT_SECONDARY_MIN_KM` (300 km) or their country has none (~851 of
  4,107), each linked to its `AIR_SPOKE_LINKS` (3) nearest hubs only. A
  complete graph over all ~5,280 airports would be ~27.9M edges and made a
  single per-origin shortest-path tree take ~67 s instead of ~3 s.
- These four networks are merged into one `GeoGraph` via `scgraph`'s
  `merge_with_other_geograph`, connected **only** at real hub coordinates:
  812 World Port Index ports (all Major/Minor plus ~290 Small ports that
  have no Major/Minor port within `PORT_SECONDARY_MIN_KM`, 200 km, or whose
  country has none) bridge road↔sea and rail↔sea; 2,024 airports (hubs +
  spokes) bridge road↔air and rail↔air. Road and rail are never merged
  directly with each other — they only meet transitively through a shared
  port/airport hub node (an intentional, realistic proxy for an intermodal
  terminal).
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

## Roadmap / wish list

See `ROADMAP.md` for completed work and what's next — what shipped from the
journey-stage efficiency push (graph caching, `cached_shortest_path`,
multiprocessing, and a real memory-growth bug found and fixed on a full
run), and the current wishlist (broader port/airport connectivity,
cost-factor tuning, raster-based sub-national routing, an optional
route-visualization webapp).
