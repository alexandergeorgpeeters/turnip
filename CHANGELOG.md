# Changelog

Version rule and release steps: [docs/guides/releasing.md](docs/guides/releasing.md). Newest first.

## 1.1.0 - unreleased

First public release (Zenodo dataset [10.5281/zenodo.24717011](https://doi.org/10.5281/zenodo.24717011), with the repository made public), under the name **TURNIP** (Transport Using Rasters, Networks & Intermodal Pathfinding); the GitHub repository becomes `turnip`. Output numbers change for same-country role rows and a role pair is added, so MINOR.

**Results**
- New role pair **processing -> processing** (two processing steps, e.g. cocoa grinding -> chocolate), within and between countries: `transport_distances_by_role.csv` goes from 4 to 5 role pairs, 1,815,480 rows (6 x 5 x 246^2). Between countries one journey per unordered pair, read either way (30,135 per class).
- **Within-country role legs are soft-capped** at ~500 road km: `d = x / (1 + (x/500)^4)^(1/4)` after the 1.25 circuity, on raster and disk-fallback rows alike. Short legs do not change (BE 109 km); large countries go from 1,500-2,300 km to ~500 (US 2,042 -> 500). 226 of 626 raster rows move by more than 5%. [0026](docs/decisions/0026-within-country-soft-cap-and-p-to-p.md)
- Between-country rows of the four existing role pairs and the centroid file `transport_distances_by_class.csv` do not change.

**Tooling**
- **The Python package is renamed `transport` -> `turnip`** (`src/turnip/`, `from turnip import ...`). An existing environment needs `pip uninstall transport` and `pip install -e .` again. Graph caches written under the old name still load (`journey._CacheUnpickler`); checkpoints are unaffected.
- `journey.expected_role_pair_count`, used by `build_release.py` and `check_journey_progress.py`.

**Validation** (unchanged from 1.0.0, as expected: neither score uses same-country role rows; `history.csv`, 2026-12-01): Comext agreement 89.9% of tonnes on 469 lanes (holdout 87.5%), corridors 13/21. Reference distances (760 lanes): headline error 0.95 (mode choice 0.56, geometry 0.39), holdout 0.77; sea-only error 0.20 (PEFCR) and 0.21 (FeedPrint).

## 1.0.0 - 2026-10-13 (tagged, never published)

First release. One run covers everything. Superseded by 1.1.0 before it was made public.

**Results**
- Centroid journeys for every ordered pair of 246 countries under six product classes (slow / medium / fast x ambient / refrigerated): `transport_distances_by_class.csv`, 363,096 rows.
- Role legs (cultivation -> processing, processing -> consumption, cultivation -> consumption, and processing -> cultivation read backwards) under the same six classes: `transport_distances_by_role.csv`, 1,452,384 rows, with a new `product_class` column. Same-country role legs are priced with the class's own cost factors.

**Model**
- Unified graph over road, rail, sea, inland waterway (34 Golden Inland Waterways), air (hub and spoke) and Ro-Ro ferries; generalized cost in EUR per tonne with road rest time and an air per-flight cost.
- Cost parameters as adopted in cycle 2 ([0024](docs/decisions/0024-cycle2-parameter-adoption.md)); urgency classes by shelf life ([0023](docs/decisions/0023-urgency-classes-by-shelf-life.md)).

**Tooling**
- `run_pipeline.py --legs all --product-class all` runs centroid and role legs for every class; `--legs roles` accepts `--product-class`.
- Checkpoint sidecars and run stats record the model version, network fingerprint and `scgraph` version.
- `scripts/build_release.py` and `scripts/compare_outputs.py`; `LICENSE` (EUPL-1.2), `CITATION.cff`.

**Breaking**
- `transport_distances_by_role.csv` gains `product_class` (after `destination_role`) and is no longer committed; it ships with the release. Role checkpoints are now per class: `journeys_role_pairs_<class>.jsonl`, `journeys_role_raw_<class>.json` (the old unsuffixed files are unused).

- Reference distances (`reference_distances.csv`, `reference_last_report.csv`) are no longer in the repository (licence); `requirements-lock.txt` no longer carries a local editable-install path.

**Validation (run of 2026-10-13, parameter set `2cb72ba7c5`)**
- Comext modal choice, 469 lanes: 89.9% of tonnes agree on the dominant mode (calibration 92.3%, holdout 87.5%; slow 90.5%, medium 86.9%, fast 78.9%); 13 of 21 corridors pass. Cycle 2 adoption: 90.2%.
- Reference distances, 760 rows: mode-choice error 0.56, geometry error 0.39 (sea-only rows 0.20-0.21). Cycle 2 adoption: 0.57.
- Coverage: no `no_path` row in either file (Botswana, Canada and Turkmenistan now route); 12 checkpoints complete.
- Run: about 2 h for centroid and role legs under six classes with 4 workers (Python 3.14.0, `scgraph` 3.5.0).

**Known limitations**: see [ROADMAP.md](ROADMAP.md) and [limitations](docs/explanation/limitations.md). Visible in this run:
- Road runs over 5,000 km in 4.0% of `medium_ambient` role journeys and rail over 5,000 km in 3.6% (e.g. Mongolia -> Central African Republic, 12,301 km of road): the sea-side lever is still open.
- `fast_*` journeys use air in about 93% of country pairs (93% of their km); in Comext 12% of fast tonnes fly against 29% predicted, and the 15 false-air lanes are the floor the parameters reach.
- Ukraine and the eastern border (rail in reality, road or sea in the model), Switzerland -> FR/AT/DE bulk (road in reality, rail in the model).
- Per-crop cultivation is built but not part of 1.0.
