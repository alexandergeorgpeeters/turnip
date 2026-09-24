"""Per-crop cultivation points: one weighted medoid per (country, crop) for
every CROPGRIDS crop layer (173 today), instead of the single medoid per
country the committed `--stage points` run computes from the ALL-CROPS
summed layer (`country_points.compute_role_tables`). Writes
`data/raw/cultivation_points_by_crop.csv` and
`data/raw/within_country_distances_by_crop.csv` - see the implementation
plan ("Per-crop cultivation legs") for how these feed into a future
`journey.py`/`run_pipeline.py` role-legs-by-crop mode (not built yet - this
script only produces the points).

NOT wired into `run_pipeline.py --stage points` (deliberately separate, see
the plan): this is a genuinely bigger, one-time computation, not part of the
routine points refresh.

Cost: cheap raster loading (173 already-on-grid CROPGRIDS reads, no
reprojection) plus one real weighted-medoid computation per (country, crop)
pair that clears `config.POINT_MIN_WEIGHTED_CELLS` - most crops occupy very
few cells in most countries, so most pairs are expected to hit the cheap
centroid-fallback path instead. Real distinct-pair count is NOT measured -
see scripts/spike_cultivation_by_crop_diagnostic.py for a fast way to find
out before trusting any runtime estimate, including this module's own
docstring-level ones in the implementation plan.

Usage: python scripts/compute_cultivation_by_crop.py
(needs requirements-raster.txt; NOT run as part of this implementation
round - see the plan)
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from transport import country_list, country_points, rasters  # noqa: E402


def main():
    t0 = time.time()
    countries = country_list.load_countries()
    codes = [c["alpha_2"] for c in countries]
    # "country"/"processing"/"consumption" are shared, crop-independent
    # grids - reuses the same cache build_role_grids already maintains for
    # the committed --stage points run, so this doesn't reload/reprocess
    # the population/built-up rasters from scratch.
    grids = rasters.build_role_grids(codes)
    print(f"role grids ready in {time.time() - t0:.0f}s")

    points_rows, within_rows = country_points.compute_cultivation_by_crop_table(
        countries, grids, rasters.iter_cropland_by_crop()
    )
    country_points.write_cultivation_by_crop_tables(points_rows, within_rows)

    n_fallback = sum(1 for r in points_rows if r["source"] != "raster_medoid")
    n_crops = len({r["crop"] for r in points_rows})
    print(f"wrote {len(points_rows)} cultivation points ({n_crops} crops x {len(countries)} countries, "
          f"{n_fallback} centroid fallbacks) and {len(within_rows)} within-country rows "
          f"in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
