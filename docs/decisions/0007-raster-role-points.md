# 0007 - Raster-based role points (cultivation, processing, consumption)

- **Status:** accepted (all-crops points run and committed)
- **Area:** role legs

## Context
Every distance was country-centroid to country-centroid, but cultivation, processing and consumption none sit at a country's centre.

## Decision
Each `(country, role)` gets a raster-derived representative point that **replaces** the centroid; same-country legs use a weighted distance instead of the disk formula. Method: [../explanation/role-legs.md](../explanation/role-legs.md).
- **Cultivation = CROPGRIDS (all crops, harvested area), not WorldCover.** WorldCover 2020+2021 is ~124 GB of 10 m tiles for a country-level point; CROPGRIDS is 807 MB already on the 0.05 deg grid used for everything, and the per-crop upgrade is just a different layer.
- **Common 0.05 deg grid, summed with numpy, not GDAL.** `rasterio.warp.reproject` with `Resampling.sum` did not finish the 26 MB built-up raster in 4+ minutes; the 30 arcsec grids sit on the 1/120 deg lattice (offset by 1-2 whole cells), so an exact 6x6 block sum takes ~20 s per file.
- **Natural Earth map units, not geoBoundaries CGAZ.** CGAZ merges overseas territories into their parent (FRA spans -178..172 deg) and lacks 49 of our 246 countries; map units cover all 246 via `ISO_A2_EH`.
- **Between countries:** weighted medoid (K=1) per role. **Within a country:** weighted mean pairwise distance x calibrated `ROAD_CIRCUITY` (1.25), not centroid-to-centroid (E|X-Y| >= |E[X]-E[Y]|: the centroid distance is ~0 when both roles spread over the country). Legs C->P, P->U, C->U are routed; **P->C is C->P transposed** at no extra routing cost.

## Checks
`scripts/spike_raster_inspect.py`, `spike_role_points_check.py`, tests: world totals match (population 7.84 B, built-up 4.30e10 m2, cropland 1.447 B ha); <= 0.15% of mass outside every country; all 667 raster points lie in their own country; snap distance median 4 km; Monte Carlo error median 0.5%; the centroid code path still reproduces the committed output (15/15 pairs); sequential and 2-worker role runs agree.

## Consequences and known weak spots
- Cost: 492 shortest-path trees (C and P origins) instead of 245, ~181k cached lookups, estimated ~15 min at `--workers 2`.
- 71 of 738 points fall back to the centroid (too few weighted cells); DR Congo's cultivation point is replaced by its centroid (too far from the network); one point per country and role is coarse for the US, Russia, Brazil and Australia (medoids sit 400-3,200 km from the centroid) - K>1 is open work in [../../ROADMAP.md](../../ROADMAP.md).
- The early untuned sea factor made close neighbours pick up sea legs (Germany -> France cultivation->processing came out 1,416 km via `rail,sea,road` against 920 km centroid-to-centroid); superseded by [0011](0011-generalized-cost-model.md).
