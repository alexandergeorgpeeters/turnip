# Outputs, checkpoints and data files

> **What this is:** every file the pipeline reads or writes, what is in it, and whether it is committed.
> **Read this when:** you join the results against other data, resume or clean up a run, or wonder which file is stale.

## Data flow

```
country_list.py ──► data/raw/country_list.csv, reconciliation_report.json

rasters.py + country_points.py   (--stage points; needs requirements-raster.txt)
   ──► data/raw/country_role_points.csv, within_country_distances.csv     (committed; the journey stage only reads these)

journey.py   (--stage journey, one run per product class)
   ──► data/raw/journeys_pairs_<class>.jsonl   (checkpoint, resumable)
   ──► data/raw/journeys_raw_<class>.json      (folded nested form)
postprocess.py   (--stage postprocess)
   ──► data/output/transport_distances_by_class.csv

journey.py --legs roles   (one run per product class)
   ──► data/raw/journeys_role_pairs_<class>.jsonl ──► journeys_role_raw_<class>.json
postprocess.py --legs roles   (classes appended class by class)
   ──► data/output/transport_distances_by_role.csv

build_release.py   (after both of the above, see ../guides/releasing.md)
   ──► data/release/v<version>/  (gzipped results, inputs zip, MANIFEST.json, private/)

journey.py --legs roles --cultivation by-crop      (after scripts/compute_cultivation_by_crop.py)
   ──► data/raw/journeys_role_crop/<CC>.jsonl      (one checkpoint shard per origin country, + _point_aliases.json)
postprocess.py --legs roles --cultivation by-crop
   ──► data/output/transport_distances_by_role_crop/<crop>.csv
```

The untagged legacy paths in `config.py` (`journeys_pairs.jsonl`, `journeys_raw.json`, `transport_distances.csv`) survive only as defaults of low-level functions; the documented commands do not produce them and the committed results are the two `data/output` files below.

## Result files

| File | Rows | Committed | Notes |
|---|---|---|---|
| `data/output/transport_distances_by_class.csv` | 363,096 = 6 classes x 246 x 246 | yes | Both directions plus self-rows. Key: `(origin_iso2, destination_iso2, product_class)`. |
| `data/output/transport_distances_by_role.csv` | 1,815,480 = 6 classes x 5 role pairs x 246 x 246 | no (> 100 MB, gitignored; attached to the release) | Role pairs C->P, P->C, P->U, C->U, P->P (since v1.1), each under every product class. Key: `(origin_iso2, origin_role, destination_iso2, destination_role, product_class)`. Same-country legs are priced with the class's own cost factors. |
| `data/output/transport_distances_by_role_crop/<crop>.csv` | ~181k each, 173 files, ~3.8 GB | no (gitignored, regenerable) | Cultivation-origin legs per crop. |

**Columns of `transport_distances_by_class.csv`:** `origin_iso2, origin_iso3, origin_name, destination_iso2, destination_iso3, destination_name, product_class, journey_mode_sequence, journey_road_km, journey_rail_km, journey_sea_km, journey_air_km, journey_waterway_km, journey_ferry_km, journey_transfer_km, journey_total_km, journey_total_cost_eur_per_tonne, journey_undecidable_reason`. Fully expanded (both directions) so joining against directional trade-flow data is a plain key lookup. Cost is EUR per tonne (the pipeline has no shipment-weight axis). `journey_transfer_km` is a small near-zero artifact where a later merge's connector snaps onto an earlier merge's connector for the same hub.

**Role and per-crop files** replace the name columns with `origin_role` / `destination_role` (join names on the ISO code), carry the same `journey_*` columns (the role file also `product_class`) and a `distance_source` (`network`, `within_raster` or `within_disk_fallback`); per-crop files add `crop` and `cultivation_point_source` (`raster_medoid` or `centroid_fallback`). Same-country rows use the within-country distances, not the disk formula, soft-capped at ~500 road km since v1.1 ([decision 0026](../decisions/0026-within-country-soft-cap-and-p-to-p.md)). In per-crop files a journey missing from the checkpoint is a `not_computed` row, distinct from `no_path`.

**Undecidable pairs:** `journey_undecidable_reason` is `no_path` when a country point is farther than `MAX_SNAP_APPROACH_KM` from the main network (see [../explanation/routing.md](../explanation/routing.md)); the v1.0 run (2026-10-13) has none: every one of the 363,096 centroid rows and 1,452,384 role rows has a route. Canada's centroid is 498 km from a road and enters at a sea node 164 km away, an unrealistic route (see [../../ROADMAP.md](../../ROADMAP.md)); its role points route properly. Note for readers of the CSVs: Namibia's ISO code `NA` is read as missing by pandas unless `keep_default_na=False`.

## Committed inputs derived from rasters

| File | Content |
|---|---|
| `data/raw/country_role_points.csv` | `alpha_2, role, lat, lon, n_cells, total_weight, source, shift_km` - one point per (country, role); `source` is `raster_medoid` or `centroid_fallback`. |
| `data/raw/within_country_distances.csv` | `alpha_2, role_a, role_b, mean_gc_km, se_km, source` - weighted mean pairwise great-circle distance (`raster` or `disk_fallback`), before circuity and cap; 984 rows = 246 x 4 unordered role pairs (P->P since v1.1). |
| `data/raw/country_list.csv`, `reconciliation_report.json` | The 246 countries and how the ISO list was reconciled. |
| `data/raw/navigable_rivers.csv` | The waterway whitelist, the 34 Golden Inland Waterways: `system, anchor_lat, anchor_lon, max_ord_flow, clip, source, note` (`clip` = optional `min_lon min_lat max_lon max_lat` box; [decision 0020](../decisions/0020-golden-inland-waterways.md), [0017](../decisions/0017-navigable-river-whitelist.md)). Committed; editing it changes the waterway network and rebuilds the graph cache. |
| `data/raw/ferry_routes.csv` | The Ro-Ro ferry links: `id, tier, sea, from_name, from_lat, from_lon, to_name, to_lat, to_lon, km, operators, note` (blank `km` = great circle x `FERRY_CIRCUITY`; [decision 0021](../decisions/0021-ro-ro-ferry-mode.md)). Committed; editing it (or `FERRY_TIERS`) rebuilds the graph cache. |

## Checkpoints and caches (gitignored)

| File | Produced by | When it is stale |
|---|---|---|
| `data/raw/combined_graph_cache.pkl` (~109 MB) | any journey run | after changing the port/airport selection, inland-port coordinates or a `scgraph` dataset version - delete it. **Not** after changing a cost parameter, and not after changing `HUB_CONNECT_MAX_KM`, the waterway whitelist or the ferry routes/constants: the cache stores a fingerprint of all three and rebuilds itself. |
| `data/raw/journeys_pairs_<class>.jsonl`, `journeys_raw_<class>.json` | `--stage journey` | after any change to the cost model or the graph: delete before resuming, the schema is not versioned. A sidecar `<checkpoint>.jsonl.meta.json` (`_cost.meta.json` in the per-crop shard folder) holds the fingerprint of the cost numbers; resuming with other numbers stops with an error. |
| `data/raw/journeys_role_pairs_<class>.jsonl`, `journeys_role_raw_<class>.json` | `--legs roles` | same; the sidecar also records the model version and network fingerprint, which `build_release.py` checks. |
| `data/raw/journeys_role_crop/` | per-crop run | same; `_point_aliases.json` is merged across runs. |
| `data/raw/journey_run_stats.json` | every `compute_all_journeys` | overwritten each run (elapsed time, pairs computed, workers, cost and parameter fingerprints). |
| `data/external/` | you | third-party inputs and extracted rasters, see [../guides/setup.md](../guides/setup.md). |
