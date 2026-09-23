"""Cheap diagnostic (NO sampling, NO medoid search): tallies, for every
(country, crop) pair, whether it clears config.POINT_MIN_WEIGHTED_CELLS -
i.e. how many of the up to 174 x 246 = ~42,804 raw points would actually
need a real weighted-medoid computation
(country_points.compute_cultivation_by_crop_table) versus how many collapse
to the cheap centroid-fallback path (and, via
journey._cluster_origin_groups_by_node, the SAME graph node as every other
crop that falls back for that country).

This is the one number the "Per-crop cultivation legs" implementation plan
flagged as needed to turn its runtime-estimate RANGE into a real number,
without paying for the full medoid computation
(scripts/compute_cultivation_by_crop.py) or the journey stage. Takes
minutes (174 raster reads + a threshold count), not hours.

Usage: python scripts/spike_cultivation_by_crop_diagnostic.py
(needs requirements-raster.txt; NOT run as part of this implementation
round - see the plan)
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from transport import config, country_list, country_points, rasters  # noqa: E402

SCRIPT_START = time.time()


def log(msg):
    print(f"[+{time.time() - SCRIPT_START:6.1f}s] {msg}", flush=True)


def main():
    countries = country_list.load_countries()
    codes = [c["alpha_2"] for c in countries]
    log("loading role grids (country index; cached if already built)...")
    grids = rasters.build_role_grids(codes)
    order, starts = country_points._cells_by_country(grids["country"], len(countries))
    log(f"tallying {len(countries)} countries x crop files...")

    total_pairs = real_pairs = fallback_pairs = zero_cell_pairs = 0
    per_crop_real = {}
    for crop_idx, (crop, crop_grid) in enumerate(rasters.iter_cropland_by_crop()):
        flat = crop_grid.ravel()
        crop_real = 0
        for k in range(1, len(countries) + 1):
            cells = order[starts[k] : starts[k + 1]]
            n_cells = int((flat[cells] > 0).sum())
            total_pairs += 1
            if n_cells == 0:
                zero_cell_pairs += 1
            if n_cells >= config.POINT_MIN_WEIGHTED_CELLS:
                real_pairs += 1
                crop_real += 1
            else:
                fallback_pairs += 1
        per_crop_real[crop] = crop_real
        if (crop_idx + 1) % 20 == 0:
            log(f"  {crop_idx + 1} crops done ({real_pairs} real so far, {fallback_pairs} fallback)")

    log("=== summary ===")
    log(f"total (country, crop) pairs: {total_pairs}")
    log(f"  clearing POINT_MIN_WEIGHTED_CELLS ({config.POINT_MIN_WEIGHTED_CELLS}): {real_pairs} "
        f"({100 * real_pairs / total_pairs:.1f}%) - each needs a real medoid computation")
    log(f"  falling back to centroid: {fallback_pairs} ({100 * fallback_pairs / total_pairs:.1f}%), "
        f"of which {zero_cell_pairs} have zero weighted cells at all")
    log(f"  every fallback crop for a given country collapses onto that country's centroid node "
        f"(journey._cluster_origin_groups_by_node) - so the fallback bucket contributes at most "
        f"{len(countries)} distinct graph-origin nodes, not {fallback_pairs}")
    top_crops = sorted(per_crop_real.items(), key=lambda kv: -kv[1])[:10]
    log(f"crops with the most real (non-fallback) countries: {top_crops}")

    # The runtime-estimate-relevant number: distinct journey-stage origins if
    # every "real" cultivation point is its own distinct graph node (worst
    # case - whether crop-specific medoids within one country cluster onto
    # shared nodes is NOT measured by this diagnostic) plus at most one node
    # per country for every crop that fell back there.
    estimated_distinct_origins = real_pairs + min(fallback_pairs, len(countries))
    log(f"estimated distinct journey-stage origins (worst case, no medoid-level node clustering): "
        f"~{estimated_distinct_origins} (vs {total_pairs} raw points)")
    log(f"  -> ~{estimated_distinct_origins * 2.5 / 3600:.1f}h serial at ~2.5s/tree, one product class "
        f"(divide by --workers N for a parallel run)")


if __name__ == "__main__":
    main()
