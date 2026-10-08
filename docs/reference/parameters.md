# Parameter index

> **What this is:** the tunable constants of the model, in one table with meaning, unit and where they act. The cost parameters have their own registry, `data/params/cost_parameters.csv` (value, plausible range, unit, source); for everything else `src/transport/config.py` is the source of truth and carries the reasoning in comments. This page is the index.
> **Read this when:** you want to retune something and need to know what else it touches, and whether a cache or checkpoint goes stale.

The webapp edits the cost parameters at run time without touching any file (`cost_model.CostParams`, validated; [webapp guide](../guides/webapp.md)); a value you like there is made permanent in `data/params/cost_parameters.csv`.

**After changing a cost parameter:** no graph-cache rebuild, but per-class checkpoints and outputs are stale - move the checkpoints aside and rerun (a checkpoint written since the cost fingerprint exists refuses to resume with other numbers; an older one only warns). **After changing a graph parameter:** delete `combined_graph_cache.pkl` and rerun (not needed after `HUB_CONNECT_MAX_KM`, the waterway whitelist or the ferry routes/constants - the cache records those and rebuilds itself); run `scripts/spike_graph_scale_check.py` if the hub set changed.

## Cost model ([../explanation/generalized-cost.md](../explanation/generalized-cost.md))

The 28 cost numbers are rows of `data/params/cost_parameters.csv`, the one place to change them:

| Column | Meaning |
|---|---|
| `key` | Dotted name, the same one `--edit`, `--grid` and the webapp use (`speed_kmh.sea`, `transfer_hours.sea_port`, `road_free_hours`). |
| `value` | The number the model uses. Written as it should be read: `65` is an integer, `0.5` a float, and the two give different parameter fingerprints. |
| `low`, `high`, `best`, `confidence` | Researched plausible range, central estimate (recorded, not applied) and how well sourced (`high`, `medium`, `low`). The search space of a calibration and the range the webapp shows; not a validity limit. Evidence per key: [parameter-ranges](parameter-ranges.md); ordering constraints in `data/params/ordering_constraints.csv`. |
| `unit`, `source`, `note` | Unit, where the value comes from, and what to know before changing it. The full justification is in [generalized-cost](../explanation/generalized-cost.md) section 2. |

A missing or unknown key fails when `config.py` is imported. `config.py` exposes the loaded values under the names in the table below, so code reads `config.MODE_SPEED_KMH["sea"]` as before. To try another set without editing the registry, write a CSV with only the keys it changes (`data/params/candidate_a.csv`) and pass it as `--params` to `scripts/run_pipeline.py`, `scripts/validate_model.py` or `scripts/validate_sweep.py`.

| Keys | Name in `config.py` | Meaning |
|---|---|---|
| `speed_kmh.<mode>` | `MODE_SPEED_KMH` | Speed for the time-value term (road: first `road_free_hours` of a run). |
| `money_per_tkm.<mode>` | `MODE_MONEY_PER_TKM` | EUR per tonne-km; air's is the all-in price at `air_anchor_km`. |
| `reefer_surcharge.<mode>` | `MODE_REEFER_SURCHARGE` | Fraction added to the money term when refrigerated. |
| `vot_eur_per_tonne_hour.<urgency>` | `URGENCY_VOT_EUR_PER_TONNE_HOUR` | Value of time. Fresh is the most judgment-heavy number. |
| `transfer_hours.<hub type>` | `TRANSFER_TIME_HOURS` | Hours held at a mode-change hub, charged as `hours x VOT`. A ferry terminal is charged at each end of a crossing. |
| `road_free_hours`, `road_long_haul_speed_factor` | `ROAD_FREE_HOURS`, `ROAD_LONG_HAUL_SPEED_FACTOR` | Rest-time rule per continuous road run ([../decisions/0012-road-rest-time.md](../decisions/0012-road-rest-time.md)). |
| `air_fixed_eur_per_tonne`, `air_anchor_km` | `AIR_FIXED_COST_EUR_PER_TONNE`, `AIR_ANCHOR_KM` | Per-flight-leg cost and the anchor distance ([../decisions/0013-air-per-flight-cost.md](../decisions/0013-air-per-flight-cost.md)). |

Built from them, in `config.py`:

| Constant | Value | Meaning |
|---|---|---|
| `PRODUCT_CLASSES`, `DEFAULT_PRODUCT_CLASS` | 6 classes, `normal_ambient` | The per-class price bundles; the default is used where no class is given (role legs, self-cost). |
| `CROP_PRODUCT_CLASSES` | 4 crops | Which class routes each crop in the journey figure. |

## Graph ([../explanation/graph.md](../explanation/graph.md), [../explanation/routing.md](../explanation/routing.md))

| Constant | Value | Meaning |
|---|---|---|
| `PORT_SECONDARY_MIN_KM` | 200 | Small ports enter only where no Major/Minor port is within this. |
| `PORT_MINOR_DEDUP_RADIUS_KM` | 100 | A Minor port is dropped if a Major port is within this. |
| `AIRPORT_SECONDARY_MIN_KM` | 300 | Medium airports (spokes) enter only where no large airport is within this. |
| `AIR_SPOKE_LINKS` | 3 | Hubs each spoke links to. |
| `AIR_CIRCUITY_FACTOR` | 1.05 | Great-circle to flown distance. |
| `INLAND_PORT_SNAP_KM` | 15 | UN/LOCODE port counts as inland only within this of the waterway network. |
| `WATERWAY_SELECTION` | `whitelist` | `whitelist` = the 34 Golden Inland Waterways in `data/raw/navigable_rivers.csv` (optional `clip` box per row); `discharge` = the `ORD_FLOW` filter below ([../decisions/0020-golden-inland-waterways.md](../decisions/0020-golden-inland-waterways.md), [0017](../decisions/0017-navigable-river-whitelist.md)). The cache follows the CSV's hash, no manual delete. |
| `WATERWAY_MAX_ORD_FLOW` | 4 | HydroRIVERS size class kept in `discharge` mode (discharge >= 100 m3/s). |
| `HUB_CONNECT_MAX_KM` | road 150, rail 50, waterway 25, sea 250 | Longest straight-line km a hub connector may reach to join a network; longer edges are deleted after the merges. Changing it rebuilds the graph cache automatically ([../decisions/0016-point-snap-and-connector-caps.md](../decisions/0016-point-snap-and-connector-caps.md)). |
| `FERRY_ROUTES_CSV`, `FERRY_TIERS` | `data/raw/ferry_routes.csv`, (1, 2) | Curated Ro-Ro links; tier 1 = essential, 2 = secondary. The cache follows the CSV's hash and the tiers ([../decisions/0021-ro-ro-ferry-mode.md](../decisions/0021-ro-ro-ferry-mode.md)). |
| `FERRY_CIRCUITY` | 1.10 | Sailing km = great circle x this where the CSV gives no km. |
| `FERRY_ROAD_CONNECT_MAX_KM`, `FERRY_MIN_ROAD_COMPONENT_NODES` | 50, 30 | Longest straight-line km from a ferry terminal to the road node it joins, and the smallest road-only component that counts as a road network (skips port stubs of 4-26 nodes); a terminal with none in reach is dropped with a warning. |
| `ARCTIC_EXCLUSION_LAT_MIN`, `_LON_MIN`, `_LON_MAX` | 68, 60, -170 | Static box that removes the Northern Sea Route. |
| `MAX_SNAP_APPROACH_KM` | 200 | Longest straight-line snap of a point onto the nearest main-network road node; also the cap of the no_path retry. |
| `SNAP_MIN_KM`, `SNAP_AREA_FACTOR` | 25, 2.0 | Area guard: the snap cap of a small country is `max(SNAP_MIN_KM, SNAP_AREA_FACTOR x sqrt(area_km2))`, at most `MAX_SNAP_APPROACH_KM`. |
| `CONNECTOR_CIRCUITY`, `APPROACH_SEQUENCE_MIN_KM` | 1.2, 1.0 | Circuity of the point-to-node approach (same as the merge); shortest approach written into the mode sequence. |

## Role points and self-distance ([../explanation/role-legs.md](../explanation/role-legs.md))

| Constant | Value | Meaning |
|---|---|---|
| `RASTER_GRID_DEG` | 0.05 | Common raster grid. |
| `POINT_SAMPLE_SIZE`, `POINT_MEDOID_CANDIDATES`, `POINT_SAMPLE_SEED` | 3000, 1000, 20260921 | Weighted-medoid sampler. |
| `POINT_MIN_WEIGHTED_CELLS` | 5 | Fewer weighted cells in a country falls back to the centroid. |
| `ROAD_CIRCUITY` | 1.25 | Within-country great-circle to road factor (calibrated against the road graph). |
| `SELF_DISTANCE_DISK_COEFFICIENT`, `SELF_DISTANCE_FALLBACK` | 0.5108, 500 km | Disk-model self-distance and its fallback. |
| `MANUAL_CENTROIDS`, `MANUAL_AREAS` | dicts | Hand-supplied centroids (10 countries) and areas (18). |
| `ROLE_LEGS`, `CROP_ROLE_LEGS` | tuples | Role legs routed for the all-crops run and for the per-crop run. |
