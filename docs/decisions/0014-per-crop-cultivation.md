# 0014 - Per-crop cultivation: architecture and scale design

- **Status:** accepted (built in three phases; not yet run against real data)
- **Area:** role legs, scale

## Context
One cultivation point per country and crop (173 CROPGRIDS crops x 246 countries, ~42k points) instead of one all-crops point. Each cultivation origin then has ~490 destination lookups (processing and consumption of every other country) - ~21M journey pairs. Design detail and commands: [../explanation/role-legs.md](../explanation/role-legs.md).

## Decision (three phases)
1. **Points layer** (`country_points.compute_cultivation_by_crop_table`): one weighted medoid per (country, crop) plus per-crop within-country distances, reusing `compute_role_tables`' sampler and seeding with a real per-crop seed offset (the earlier figure-script preview hardcoded one placeholder, which would silently duplicate draws across crops). `rasters.iter_cropland_by_crop` is a generator - all layers at once would be ~36 GB. Scripts (untried on real data): `compute_cultivation_by_crop.py`, `spike_cultivation_by_crop_diagnostic.py` (minutes, no sampling: how many pairs clear `POINT_MIN_WEIGHTED_CELLS` vs fall back to the centroid - the one number that makes the estimate real).
2. **Journey-engine keys:** `journey.role_point_key` / `split_role_key` take an optional crop (`"BR|cultivation|coffee"`); `build_role_points(..., cultivation_by_crop=...)` and `prepare_role_run` thread it through. `role_leg_pairs` needed no change.
3. **Scale-safe compute and output** (`--legs roles --cultivation by-crop [--crops ...]`): coordinate dedup (`dedupe_points_by_coordinates`; aliases in `data/raw/journeys_role_crop/_point_aliases.json`), sharded compute (one checkpoint per origin country, one graph load and one Pool for all shards, pair lists and resume keys held for one shard only; only cultivation-origin legs, `config.CROP_ROLE_LEGS`, with P->C as C->P reversed), and streaming output (`postprocess.write_role_crop_outputs`: one CSV per crop in `data/output/transport_distances_by_role_crop/`, ~181k rows each; missing journeys become `not_computed` rows, distinct from `no_path`). No raw-JSON step. Both new folders are gitignored (multi-GB).

## Why phase 3 was not just "add a crop column"
At ~21M pairs the plain plumbing does not survive: the materialised pair list (~1.3 GB, twice), the resume-key set (~5 GB), the JSONL checkpoint (~5 GB) and `fold_journeys_to_nested` (tens of GB) would each need redesign. Three properties made a bounded design possible: results depend only on the origin coordinate (so centroid-fallback crops of one country are identical); only cultivation-origin legs need the crop dimension; origins shard naturally by country.

## Runtime estimate (unmeasured; ~2.5 s/tree + ~3-6 ms/lookup)
The first estimate counted trees only (~12-15 h / ~35 h serial) and omitted the ~21M lookups (roughly another 17-35 h serial) - corrected. Distinct origins ~R + 246 where R = real (non-fallback) (country, crop) pairs: ~13 h serial / ~1.7 h at 8 workers for R = 10k; ~26 h / ~3.3 h for R = 20k; ~54 h / ~7 h if all 42k are real. Plus ~1-6 h for the points computation and ~15-25 min to write the CSVs. Disk: checkpoints ~1.2-5 GB, output ~3.8 GB. Combining with the six product classes would multiply the journey part by 6 (role legs still take no `cost_factors`).

## Alternatives rejected
Contraction Hierarchies / TNR ([0004](0004-contraction-hierarchies-and-tnr-rejected.md)); precomputing as a matrix (173 x 246 points).

## Consequences
The feature needs `compute_cultivation_by_crop.py` run first, then a `--crops coffee` smoke run before the full one. Open items: [../../ROADMAP.md](../../ROADMAP.md).
