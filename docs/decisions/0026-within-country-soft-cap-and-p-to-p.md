# 0026 - Within-country soft cap and a processing -> processing leg

- **Status:** accepted (v1.1.0)
- **Area:** role legs, outputs

## Context
Every same-country row of the role file gets a distance from the raster-weighted mean pairwise great-circle distance (`data/raw/within_country_distances.csv`) x `ROAD_CIRCUITY` 1.25, priced as road ([role-legs](../explanation/role-legs.md)). Two gaps in v1.0:
1. **No cap.** The mean over a whole country is the expected distance between two random units, so large countries reach 1,500-2,300 road km (CA 2,277, RU 2,192, US 2,178, BR 1,677, also AU, CN, ID). No single domestic food leg should be that long.
2. **No processing -> processing (P->P) leg**, so a chain with two processing steps (cocoa grinding -> chocolate making) had no number, neither within nor between countries.

## Decision
- **Keep the independent-pairing mean.** No nearest-match and no calibration factor. The PEFCR / FeedPrint domestic distances use another method; they are not a target and nothing is fitted to them.
- **Soft cap on road km:** `d = x / (1 + (x/C)^p)^(1/p)` with C = 500 km and p = 4 (`config.WITHIN_COUNTRY_CAP_KM`, `WITHIN_COUNTRY_CAP_SHARPNESS`; `postprocess.soft_cap_km`). It is a smooth minimum of x and C. Below ~200 km it is the identity (BE 109 -> 109); it bends gradually (DE 395 -> 364, FR 484 -> 413) and large countries converge to 500 (US 2,042 -> 500). On the v1.0 table, 226 of the 626 raster rows move by more than 5%. Rejected: `C(1 - e^(-x/C))`, because it shrinks every row (DE -30%, BE -10%), which makes it a calibration factor in disguise. p -> infinity would be the hard cap.
- The cap acts **after routing, in postprocess**, on both `within_raster` and `within_disk_fallback` rows. It applies after the circuity factor and before rounding and pricing. It is therefore a `config.py` constant, not a cost-registry parameter: changing it does not change the cost fingerprint or make checkpoints stale.
- **Add P->P only**, within and between countries; no C->C or U->U. The roles stay even though processing uses a proxy (non-residential built-up surface follows population, so C->P, P->U and C->U are within ~10% of each other per country). That is a documented limitation, not a reason to drop the roles.
  - Within a country: the processing sample against itself, **leaving out the diagonal** (a point paired with itself is 0 km). This uses no new RNG stream, so the medoids and the other within-country rows stay bit-identical.
  - Between countries: one direction per unordered pair (`a < b`), as the centroid matrix does, since the graph is undirected. That is 30,135 journeys per class, all from existing processing origins.
- Out of scope: the centroid output (keeps the disk formula) and nearest-match. The per-crop table is capped automatically through the shared `within_country_journey`, without recomputing anything.

## Consequences
- The role file grows from 4 to 5 role pairs: 6 x 5 x 246^2 = **1,815,480 rows**. The within-country table goes from 738 to 984 rows.
- Output numbers change, so this is **v1.1.0** (MINOR). The between-country rows of the four existing pairs do not change.
- `journey.expected_role_pair_count` is the single place that counts role journeys (`scripts/build_release.py`, `scripts/check_journey_progress.py`).
- Large countries now all show ~500 km for every domestic leg: a floor on realism, not a measurement (see [limitations](../explanation/limitations.md)).

## Links
[role-legs](../explanation/role-legs.md), [0007](0007-raster-role-points.md), [outputs](../reference/outputs.md)
