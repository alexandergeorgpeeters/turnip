# Scripts

> **What this is:** what each script in `scripts/` does. Spikes are one-off validations that informed a decision; they are kept because they are runnable evidence.
> **Read this when:** you look for the command that regenerates something, or the check that backs a claim in a decision record.

## Pipeline and progress

| Script | Purpose |
|---|---|
| `run_pipeline.py` | CLI orchestrator: `--stage {country_list,points,journey,postprocess,all}`, `--legs {centroid,roles,all}`, `--product-class` (centroid and role legs), `--cultivation {all-crops,by-crop}`, `--crops`, `--workers`, `--no-resume`, `--no-graph-cache`. See [../guides/running.md](../guides/running.md). |
| `check_journey_progress.py` | Checkpointed pairs so far (also per-crop with `--legs roles --cultivation by-crop`) and the last run's stats. |
| `compute_cultivation_by_crop.py` | Per-crop cultivation points and within-country distances (hours; [../explanation/role-legs.md](../explanation/role-legs.md)). |
| `build_release.py` | `--version X.Y.Z`: verifies checkpoints, fingerprints and result files against the current code, then writes `data/release/vX.Y.Z/` (gzipped results, inputs zip, manifest, `private/`). See [../guides/releasing.md](../guides/releasing.md). |
| `compare_outputs.py` | Two result CSVs (plain or `.gz`): rows that differ in km, cost or mode sequence; exit 1 on any difference. Proves a recalculation matches, or shows what a change did. |

## Webapp and data ([../guides/webapp.md](../guides/webapp.md))

| Script | Purpose |
|---|---|
| `fetch_data.py` | Downloads the four graph inputs into `data/external/` (`--check`, `--only`). |
| `build_webapp_geo.py` | Rebuilds the committed country outlines `webapp/static/data/countries.json` from Natural Earth. |
| `spike_route_service.py` | `route_service` on the real graph: geometry, hub stops, cost breakdown, an optional `--edit` parameter change ([0018](../decisions/0018-webapp-and-vectorised-engine.md)). |
| `spike_fast_engine.py` | Parity and timing of `routing_engine` against the scgraph engine; run after touching either pricing implementation. |

## Validation ([../explanation/validation.md](../explanation/validation.md))

| Script | Purpose |
|---|---|
| `make_comext_query.py` | Writes the Easy Comext batch-query XML (27 member states, food HS groups, 5 modes, 2021-25) from an exported template. |
| `validate_model.py` | Scores the model's modal choice against Comext lanes (`--predictions csv\|live`, `--params`, `--edit`, `--top`, `--pairs`); prints agreement, mode shares, biggest disagreements and corridor checks; appends to `data/validation/history.csv`. |
| `validate_sweep.py` | Cross product of cost-parameter values (`--grid name=v1,v2`), each scored live on calibration and holdout lanes; `--params` sweeps around an alternative set; also reports EUR-weighted agreement and air hits / false air per class, `--dump-lanes` writes every lane's prediction. |
| `build_reference_distances.py` | PEFCR / FeedPrint / AFP7 workbook -> `data/validation/reference_distances.csv` (ISO codes fixed, row kinds, excluded rows; needs `openpyxl`). |
| `validate_reference.py` | Scores km per mode against the reference distances, live (`--params`, `--edit`, `--pairs`, `--sources`, `--kinds`); splits the error into mode choice and geometry; appends `ref:` columns to `history.csv` ([0022](../decisions/0022-reference-distance-comparator.md)). |
| `optimize_params.py` | Screens (one parameter at its researched low/high) and searches (Sobol + coordinate refinement) the cost parameters in two blocks, `bulk` against the reference mode-choice error with Comext as guardrail and `nonbulk` on Comext alone; resumable log `data/validation/optimization_<label>.csv`; `--stage choose` writes `data/params/candidate_<label>.csv`. |

## Figures ([../explanation/worked-examples.md](../explanation/worked-examples.md))

| Script | Output |
|---|---|
| `plot_role_points_figure.py` | `docs/figures/role_points_*.png` (centroid vs raster points; presets `fr_us_ru`, `in_br_ng`). |
| `plot_product_journey_figure.py` | `docs/figures/*_journey_*.png` (one product through three countries; `--journey coffee\|chocolate\|orange_juice\|cotton\|all`). |
| `plot_product_class_comparison_figure.py` | `docs/figures/product_classes_*.png` (one journey under all six classes; `--pair`). |

## Spikes, by what they validated

| Area | Scripts |
|---|---|
| Underlying networks | `spike_road_graph.py`, `spike_rail_graph.py`, `spike_sea_graph.py`, `spike_waterway_graph.py` |
| Merging and integration | `spike_merge_mechanics.py` (also documents the `scgraph` exception-handler bug), `spike_journey_integration.py` |
| Scale after a hub-set change | `spike_graph_scale_check.py` - **run after any change to which ports/airports enter the graph** ([../decisions/0006-hub-set-and-hub-and-spoke-air.md](../decisions/0006-hub-set-and-hub-and-spoke-air.md)) |
| Efficiency | `spike_journey_efficiency.py`, `spike_cached_shortest_path_validation.py`, `spike_cached_shortest_path_integration_check.py`, `spike_multiprocessing_validation.py` ([../decisions/0002-per-origin-tree-and-eviction.md](../decisions/0002-per-origin-tree-and-eviction.md)) |
| Rejected speed-ups | `spike_graph_reduction_validation.py` ([0003](../decisions/0003-graph-reduction-rejected.md)), `spike_ch_tnr_routing.py`, `spike_ch_scaling.py` ([0004](../decisions/0004-contraction-hierarchies-and-tnr-rejected.md)) |
| Role points | `spike_raster_inspect.py`, `spike_role_points_check.py` ([0007](../decisions/0007-raster-role-points.md)); `spike_cultivation_by_crop_diagnostic.py` ([0014](../decisions/0014-per-crop-cultivation.md)) |
| Snapping, connector caps, waterways | `spike_snap_and_caps.py` (entry-node modes of centroids and role points, connector edges left, motivating routes, a 28-origin sample; [0016](../decisions/0016-point-snap-and-connector-caps.md)), `spike_waterway_whitelist.py` (resolves the whitelist to HydroRIVERS systems, what it drops, corridors with `--graph`, incl. the rivers added from Table 4; [0017](../decisions/0017-navigable-river-whitelist.md), [0020](../decisions/0020-golden-inland-waterways.md)) |
| Ferry mode | `spike_ferry_routes.py` (terminals that entered the graph or were dropped, routes and crossings of chosen pairs, fixed links such as the Oresund bridge; [0021](../decisions/0021-ro-ro-ferry-mode.md)) |
| Cost model | `spike_product_class_check.py` (compare routing across classes on real pairs), `spike_road_rest_time.py` (routes and costs of chosen pairs under the rest-time and air per-flight rules; [0012](../decisions/0012-road-rest-time.md), [0013](../decisions/0013-air-per-flight-cost.md)) |
