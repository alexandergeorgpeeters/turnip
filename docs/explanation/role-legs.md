# Role-specific legs: cultivation, processing, consumption

> **What this is:** the method behind the role points (one raster-derived point per country and role), the within-country distance, and the per-crop cultivation extension.
> **Read this when:** you use or change `country_points.py`, `rasters.py`, the `--legs roles` output, or the per-crop stage. Commands are in [../guides/running.md](../guides/running.md); the decisions behind it in [../decisions/0007-raster-role-points.md](../decisions/0007-raster-role-points.md) and [../decisions/0014-per-crop-cultivation.md](../decisions/0014-per-crop-cultivation.md).

A product's chain has three located roles - **cultivation (C)**,
**processing (P)**, **consumption (U)** - and none of them sits at a country's
geometric centre (US cropland is not at the US centroid; Canada's population
hugs its southern border). Besides the centroid matrix above, the pipeline
can therefore route between **role points**: one raster-derived point per
`(country, role)` that replaces the centroid.

| Role | Raster (weight per 0.05° cell) |
|---|---|
| Cultivation | CROPGRIDS v1.08 harvested area, summed over all 173 crops (ha) |
| Processing | EMC/GHS-BUILT-S non-residential built-up surface, R2025A epoch 2022 (m²) |
| Consumption | GHS-POP R2023A epoch 2020 (people) |

Cells are attributed to countries with Natural Earth 1:10m *map units*
(keyed by `ISO_A2_EH`, so territories such as French Guiana or Réunion stay
separate from their parent; geoBoundaries CGAZ merges them and lacks 49 of
our 246 countries). Epochs differ (2020/2022) - harmless at country-point
precision, recorded here rather than hidden.

![Country centroid versus raster-derived role points for France, the USA and Russia](../figures/role_points_fr_us_ru.png)

*Left to right: the country centroid used until now, then the cultivation,
processing and consumption rasters each with its representative point (filled
dot), the centroid (ring) and the shift. Colours are per-km² intensity on a log
scale per panel. Regenerate with `python scripts/plot_role_points_figure.py`
(needs `requirements-raster.txt`); an SVG with embedded raster layers sits next
to the PNG. A second version, `docs/figures/role_points_in_br_ng.png`
(`--preset in_br_ng`), shows three major producers whose cultivation,
processing and consumption points do not align - India, Brazil and Nigeria
(harvested-area rank 1, 4 and 6) - with the other two roles' points as small
grey dots.*

## The method

**Between countries** - the representative point is the **weighted medoid**:
3,000 cells drawn in proportion to the role's weight, and the drawn cell with
the smallest mean great-circle distance to the others (not the weighted mean,
which for Chile, Italy or Indonesia can land in the sea). It is snapped to the
network exactly as a centroid is. Legs routed: C→P, P→U, C→U and P→P (two
processing steps, e.g. cocoa grinding then chocolate making; one direction per
country pair, read either way); **P→C is C→P read backwards** (e.g. fertilizer
processed, then used in cultivation), so it costs no extra routing. A raster point that would be refused by the
`MAX_SNAP_APPROACH_KM` cap (`journey.snap_point` decides, [routing.md](routing.md)) is replaced by its centroid (real case: DR Congo
cultivation); a role with < 5 weighted cells in a country (Monaco, small
islands: 71 of 738 points) also uses the centroid. Both are flagged.

**Within a country** (both ends in the same country) - the **weighted mean
pairwise distance**: the mean great-circle distance between a random unit of
role A and a random unit of role B (independent weighted draws), × a road
circuity of `config.ROAD_CIRCUITY = 1.25` (calibrated against the road graph:
median journey km / great-circle km = 1.26 over 178 within-country pairs).
This is the weighted generalisation of the old disk formula (independent
uniform points) and deliberately **not** centroid-to-centroid: when both roles
spread over the country the centroid distance is ~0 while the true mean pair
distance is hundreds of km. Independent pairing ignores that processing tends
to sit near cultivation, so it is an upper reference for a real chain
(nearest-match / earth mover's distance would be the lower bound). Expect
values well above the old disk formula for long or island-shaped countries
(Italy 540 vs 280 km, Japan 760 vs 310 km) and below it where the population is
concentrated (Egypt 270-320 vs 510 km).

P→P pairs the processing sample with itself, leaving out the diagonal (a point
paired with itself would add zeros); no extra random draws, so the other rows
do not move. Since v1.1 the road km then pass a **soft cap**, a smooth minimum
of the distance and 500 km (`postprocess.soft_cap_km`, `d = x / (1 + (x/500)^4)^(1/4)`):
the identity below ~200 km (BE 109 → 109), gently bent in the middle (DE 395 →
364, FR 484 → 413) and ~500 km for large countries (US 2,042 → 500). A
country-wide average reached 1,500-2,300 km in CA, RU, US, AU, BR, CN and ID;
no single domestic leg should be that long. The cap applies to the disk
fallback too and acts in postprocess, after routing
([decision 0026](../decisions/0026-within-country-soft-cap-and-p-to-p.md)).

`data/raw/country_role_points.csv` and `data/raw/within_country_distances.csv`
hold the results (committed); the journey stage reads only these, so the
rasters are needed just to regenerate them.

**Not covered yet:** running the per-crop extension on real data (below), more than one representative point per country and role (K>1; big countries such as the US, Russia and Brazil are approximated by one point), C→C and U→U legs, and a nearest-match within-country variant - see [../../ROADMAP.md](../../ROADMAP.md).

## Per-crop cultivation (built, not yet run against real data)

Instead of one all-crops cultivation point per country, one point per **country and crop** (173 CROPGRIDS crops x 246 countries, ~42k points), so every cultivation-origin leg is routed per crop. All three phases are implemented and tested; nothing has been run against real data. Commands: [../guides/running.md](../guides/running.md). Why it is built this way: [../decisions/0014-per-crop-cultivation.md](../decisions/0014-per-crop-cultivation.md).

| Piece | Where |
|---|---|
| One weighted medoid per (country, crop) + per-crop within-country distances | `country_points.compute_cultivation_by_crop_table`, `scripts/compute_cultivation_by_crop.py` -> `data/raw/cultivation_points_by_crop.csv`, `within_country_distances_by_crop.csv` |
| Crop layers one at a time (a generator; all at once would be ~36 GB) | `rasters.iter_cropland_by_crop` |
| Crop-aware point keys `"BR\|cultivation\|coffee"` | `journey.role_point_key`, `split_role_key`, `build_role_points(..., cultivation_by_crop=)` |
| Coordinate dedup: crops that fell back to a country's centroid are routed once | `journey.dedupe_points_by_coordinates`; aliases in `data/raw/journeys_role_crop/_point_aliases.json` |
| Sharded compute: one checkpoint per origin country, one graph load and one Pool for all shards, only cultivation-origin legs (`config.CROP_ROLE_LEGS`); P->C is C->P reversed | `journey.compute_all_journeys(..., shards=)` |
| Streaming output: one CSV per crop, ~181k rows each; missing journeys are `not_computed` rows (distinct from `no_path`) | `postprocess.write_role_crop_outputs` -> `data/output/transport_distances_by_role_crop/<crop>.csv` |
| Cheap diagnostic: how many (country, crop) pairs are real vs centroid fallback (gives `R` below) | `scripts/spike_cultivation_by_crop_diagnostic.py` |

**Runtime estimate (unmeasured):** ~2.5 s per shortest-path tree and ~3-6 ms per lookup, ~490 lookups per origin. With `R` = real (non-fallback) (country, crop) pairs, distinct origins are ~R + 246:

| R | serial | at 8 workers |
|---|---|---|
| 10,000 | ~13 h | ~1.7 h |
| 20,000 | ~26 h | ~3.3 h |
| 42,000 (all real) | ~54 h | ~7 h |

Plus ~1-6 h for the points computation and ~15-25 min to write the CSVs; ~1.2-5 GB of checkpoints and ~3.8 GB of output. The all-crops role legs run under all six product classes (one checkpoint per class); the per-crop run does not yet: it would multiply the journey part by 6.

**A per-crop preview exists** in `scripts/plot_product_journey_figure.py` (coffee: Minas Gerais, 547 km from the all-crops point; also cocoa, orange, cotton), each routed under its own product class (`config.CROP_PRODUCT_CLASSES`); see [worked-examples.md](worked-examples.md). One finding from there is still open: rail can beat a short sea leg (Rotterdam -> Genoa).
