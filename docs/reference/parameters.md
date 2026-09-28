# Parameter index

> **What this is:** the tunable constants of the model, in one table with meaning, unit and where they act. `src/transport/config.py` is the source of truth for values and carries the reasoning in comments; this page is the index.
> **Read this when:** you want to retune something and need to know what else it touches, and whether a cache or checkpoint goes stale.

The webapp edits the cost-model constants at run time without touching `config.py` (`cost_model.CostParams`, validated; [webapp guide](../guides/webapp.md)); this page is where a value you like there gets made permanent, in `config.py`.

**After changing a cost parameter** (first two groups): no graph-cache rebuild, but per-class checkpoints and outputs are stale - rerun. **After changing a graph parameter:** delete `combined_graph_cache.pkl` and rerun (not needed after `HUB_CONNECT_MAX_KM`, the waterway whitelist or the ferry routes/constants - the cache records those and rebuilds itself); run `scripts/spike_graph_scale_check.py` if the hub set changed.

## Cost model ([../explanation/generalized-cost.md](../explanation/generalized-cost.md))

| Constant | Value | Meaning |
|---|---|---|
| `MODE_SPEED_KMH` | road 65, rail 30, sea 26, air 850, waterway 15, ferry 32 | Speed for the time-value term (road: first `ROAD_FREE_HOURS` of a run). Ferry: about 17 kn average over a crossing. |
| `MODE_MONEY_PER_TKM` | road 0.10, rail 0.035, sea 0.004, air 0.55, waterway 0.022, ferry 0.055 | EUR per tonne-km; air's is the all-in price at `AIR_ANCHOR_KM`. Ferry's is a judgment call between sea and road, not yet sourced against tariffs. |
| `MODE_REEFER_SURCHARGE` | road/rail/waterway 0.30, sea 0.75, air 0, ferry 0.15 | Multiplier added to the money term when refrigerated (a reefer trailer plugs into ship power). |
| `URGENCY_VOT_EUR_PER_TONNE_HOUR` | bulk 0.5, normal 2.5, fresh 50 | Value of time. Fresh is the most judgment-heavy number. |
| `TRANSFER_TIME_HOURS` | sea_port 96, hub 18, ferry_terminal 4 | Hours held at a mode-change hub, charged as `hours x VOT`. A ferry terminal charges its 4 h at each end of a crossing (8 h per crossing; sweep 2-8). |
| `ROAD_FREE_HOURS`, `ROAD_LONG_HAUL_SPEED_FACTOR` | 12, 0.5 | Rest-time rule per continuous road run ([../decisions/0012-road-rest-time.md](../decisions/0012-road-rest-time.md)). |
| `AIR_FIXED_COST_EUR_PER_TONNE`, `AIR_ANCHOR_KM` | 400, 8500 | Per-flight-leg cost and the anchor distance ([../decisions/0013-air-per-flight-cost.md](../decisions/0013-air-per-flight-cost.md)). |
| `PRODUCT_CLASSES`, `DEFAULT_PRODUCT_CLASS` | 6 classes, `normal_ambient` | Built from the above; the default is used where no class is given (role legs, self-cost). |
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
