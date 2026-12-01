# AGENTS.md

Context for coding agents working in this repository. Humans: start at [README.md](README.md). Kept short on purpose - depth lives in [docs/](docs/README.md); open a doc only when the task needs it.

## What this is
**TURNIP** (Transport Using Rasters, Networks & Intermodal Pathfinding; Python package `transport`) decides one realistic multi-modal journey (road, rail, sea, inland waterway, air) for every ordered pair of 246 countries, for food-LCA transport emissions. One cheapest-**cost** search over a unified graph; cost is a generalized cost in EUR per tonne (money + time value). Python >= 3.10, `scgraph` for graphs.

## Commands
```
python -m pytest -q                                   # ~160 tests, synthetic data, seconds; run before committing
python scripts/run_pipeline.py --stage journey --product-class all --workers 4   # centroid legs, all 6 classes (long)
python scripts/run_pipeline.py --stage postprocess --product-class all           # -> data/output/transport_distances_by_class.csv
python scripts/run_pipeline.py --stage journey --legs roles --product-class all --workers 4   # role legs x 6 classes (long)
python scripts/run_pipeline.py --stage journey --legs all --product-class all --workers 4     # the v1.0 run: centroid + role legs, all classes (long)
python scripts/build_release.py --version 1.0.0                                  # verify a finished run and bundle it (guides/releasing.md)
python scripts/spike_road_rest_time.py --pairs NG-AE,NG-SA                       # routes + costs of chosen pairs, real graph, minutes
python scripts/plot_product_class_comparison_figure.py --pair all                # figures (need the cached graph)
python scripts/fetch_data.py; python -m webapp                                   # graph inputs, then the local map app (guides/webapp.md)
python scripts/validate_model.py                                                 # score modal choice vs Comext trade (seconds; explanation/validation.md)
python scripts/validate_model.py --predictions live --top 40 --params data/params/candidate_a.csv   # score an alternative cost parameter set (minutes)
python scripts/validate_reference.py                                               # km per mode vs PEFCR/FeedPrint/AFP7 reference distances (about a minute after the graph load)
python scripts/optimize_params.py --block bulk --stage screen --label cycle1      # parameter screening / search (stages screen, search, choose; resumable; validation.md)
```
All stages, flags, resume and runtime: [docs/guides/running.md](docs/guides/running.md). Setup and input data: [docs/guides/setup.md](docs/guides/setup.md).

## Project rules
- **Do not launch full pipeline runs yourself.** Give the user the command (with `--workers` and the live tqdm bar); they run it. Validate changes on small samples (a spike script, a few pairs), not full runs.
- Commit and push only when asked. Never commit generated multi-GB outputs (they are gitignored).
- Cost-model changes make checkpoints (`data/raw/journeys_pairs_<class>.jsonl`) and committed outputs stale; say so in the summary rather than silently leaving them. A checkpoint records the cost fingerprint it was built with (`<name>.jsonl.meta.json`) and a resume with other numbers stops with an error; checkpoints older than that sidecar only warn.
- On Windows, piped Python stdout is buffered (use `flush=True` in scripts); keep open file handles < 512.

## Layout (`src/transport/`)
| Module | Responsibility |
|---|---|
| `config.py` | All constants and file paths; loads the cost parameters from `data/params/cost_parameters.csv`; `PRODUCT_CLASSES` |
| `country_list.py` | 246 ISO countries with centroid and area -> `data/raw/country_list.csv` |
| `ports.py`, `airports.py`, `inland_ports.py`, `waterway.py` | Hub and network inputs (World Port Index, OurAirports, UN/LOCODE, HydroRIVERS) |
| `ferry.py` | Ro-Ro ferry links (`data/raw/ferry_routes.csv`) -> terminals and sailing edges; `journey.add_ferry_network` puts them in the graph |
| `network_graph.py` | Builds/scales the per-mode graphs; hub-and-spoke air; Arctic exclusion |
| `journey.py` | Combined graph, edge pricing (`scale_combined_graph`), search, km/cost recovery, checkpointed and parallel compute, role and per-crop shards |
| `rasters.py`, `country_points.py` | Role weight rasters -> representative points and within-country distances |
| `postprocess.py` | Checkpoints -> wide CSVs (by class, by role, per crop) |
| `geo.py` | Vectorised great-circle helpers |
| `cost_model.py` | `CostParams` (dotted keys, fingerprint, `read_params_csv`) + the per-class price bundle; `config.py` builds `PRODUCT_CLASSES` from it. Webapp edits parameters through it |
| `route_service.py`, `routing_engine.py` | Webapp routing: one leg with geometry, hub stops and a cost breakdown; a numpy/scipy engine that prices the km graph in ~0.2 s |
| `data_sources.py` | Where the four downloadable graph inputs come from (`scripts/fetch_data.py`) |
| `observed.py`, `validation.py` | Comext observed modal split by lane; predicted arrival mode, scoring, corridors, run history ([validation](docs/explanation/validation.md)) |
| `reference.py` | Reference distances (PEFCR Feed, FeedPrint, AFP7): comparable journeys, km-per-mode score, mode-choice vs geometry split ([validation](docs/explanation/validation.md)) |
| `webapp/` (repo root) | FastAPI app + static Leaflet frontend, `python -m webapp` ([guide](docs/guides/webapp.md)) |

Flow: inputs -> `build_combined_graph` (real km, cached) -> `scale_combined_graph` per product class -> one shortest-path tree per origin -> `postprocess`. Outputs and file formats: [docs/reference/outputs.md](docs/reference/outputs.md). Scripts: [docs/reference/scripts.md](docs/reference/scripts.md).

## Invariants and gotchas (things the code will not tell you)
- **Pricing and un-pricing are mirror images.** `scale_combined_graph` multiplies each edge by the class's per-km factor (road: the long-haul rate; air: plus a per-flight cost); `_edge_modes_and_km` divides them back out to recover real km. Always pass the **same** `cost_factors` and `hub_type_ranges` that built the graph, or km are silently wrong.
- **Read edge weights from `graph_object.unreduced_graph`**, never `.graph` (it switches to a reduced graph once `reduce()` was ever called).
- **Check `component_of` before `get_shortest_path`.** `scgraph`'s exception handler deletes a real node on any failed query; the components check keeps that path unreachable ([routing.md](docs/explanation/routing.md)).
- **The tree cache is keyed by node index and evicted per origin cluster** (`_evict_origin_cache`); results depend only on the snapped coordinate. Do not hold trees across origins - memory grows ~33 MB per origin per worker.
- **Road rest time is applied after routing** (`road_free_rebate`), not as an edge weight; air per-flight cost is an edge weight. Reported `total_cost_eur_per_tonne` = `scgraph` length - rebate.
- **Two implementations of the pricing rules:** `journey.scale_combined_graph` (pipeline, scgraph) and `routing_engine.FastGraph.weights` (webapp). Change a rule in both; `tests/test_routing_engine.py` compares them edge by edge and `scripts/spike_fast_engine.py` compares real routes ([0018](docs/decisions/0018-webapp-and-vectorised-engine.md)). The webapp's cost breakdown is asserted to equal the journey cost, so a rule change that skips `route_service.cost_breakdown` fails loudly.
- **A new hub type needs a branch in `journey._compute_hub_type_ranges`**, or its fee silently becomes 0 in both engines. Ferry terminals (`journey.add_ferry_network`) get their own connectors on purpose: merged onto a World Port Index hub they would pay half the 96 h port hold on each road approach ([0021](docs/decisions/0021-ro-ro-ferry-mode.md)). Modes live in one tuple, `cost_model.MODES`; `routing_engine` imports it.
- **Points enter the graph by `journey.snap_point`**, not by the nearest node of any mode: onto the nearest main-network road node within `MAX_SNAP_APPROACH_KM` (area-guarded), the approach priced as road. Hub connectors longer than `HUB_CONNECT_MAX_KM` are pruned at build time ([routing](docs/explanation/routing.md), decision 0016).
- **Graph cache** (`data/raw/combined_graph_cache.pkl`): delete after changing the port/airport selection, inland-port coordinates or a `scgraph` dataset; **not** after changing a cost parameter, the connector caps, `data/raw/navigable_rivers.csv` or `data/raw/ferry_routes.csv` / the `FERRY_*` constants (it records a fingerprint of those and rebuilds itself). Run `scripts/spike_graph_scale_check.py` after changing which hubs enter the graph.
- Air is hub-and-spoke on purpose (a complete graph over all airports made one tree take ~67 s). Do not add all airports as hubs.
- Several speed-ups were investigated and rejected with numbers (graph reduction, Contraction Hierarchies/TNR): check [docs/decisions/](docs/decisions/README.md) before retrying one.

## Conventions
- Tests are synthetic (tiny hand-built graphs and grids, no real data, no network); figure scripts keep pure helpers importable without matplotlib. Match this when adding tests.
- The cost parameters (speeds, rates, VOT, hub holds, road rule, air) live in the registry `data/params/cost_parameters.csv` (value, plausible range, source), one row per dotted key; change a value there, never in code. Every other constant lives in `config.py`. Do not copy values into docs - link to [docs/reference/parameters.md](docs/reference/parameters.md).
- **The registry is type-sensitive:** `65` and `65.0` give different parameter fingerprints (`CostParams.fingerprint`, the `params` column of `data/validation/history.csv`). `tests/test_config.py` locks the default fingerprint; update it together with a deliberate value change. An alternative set is a small CSV of the keys it changes (`data/params/candidate_*.csv`), passed as `--params` to `run_pipeline.py`, `validate_model.py` or `validate_sweep.py`.

## Where to look
| Task | Doc |
|---|---|
| Change a cost parameter or add a class | [generalized-cost](docs/explanation/generalized-cost.md), [parameters](docs/reference/parameters.md) |
| Change which ports/airports/networks are in the graph | [graph](docs/explanation/graph.md), decisions 0006, 0009, 0010 |
| Debug a route or `no_path` | [routing](docs/explanation/routing.md), [limitations](docs/explanation/limitations.md) |
| Role points / per-crop | [role-legs](docs/explanation/role-legs.md), decision 0014 |
| Why is X like this / was Y tried | [decisions](docs/decisions/README.md) |
| Score the model against real trade data, or judge a parameter change | [validation](docs/explanation/validation.md), decision 0019 |
| Cut a release, recalculate an old version, bump the version | [releasing](docs/guides/releasing.md) (any change that moves an output number is a MINOR bump) |
| Which input may be redistributed / licences | [data-licences](docs/reference/data-licences.md) |
| What is open | [ROADMAP.md](ROADMAP.md) |
