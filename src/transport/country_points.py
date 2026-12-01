"""Per-(country, role) representative points and within-country distances,
derived from the role weight grids (see rasters.py).

Two products per country, both from the same weight distribution:

1. A representative point per role - the WEIGHTED MEDOID: the weight-sampled
   cell with the smallest mean great-circle distance to the others. Not the
   weighted mean, which for a multi-modal country (Chile, Italy, Indonesia,
   Japan) can land in the sea or a mountain gap; the medoid is always a real,
   weighted location. It replaces the country centroid in between-country legs
   (journey.py then snaps it to the road network as before).
2. The mean great-circle distance between a random unit of role A and a random
   unit of role B (independent weighted draws) - the within-country leg. This
   is the weighted generalisation of the old disk formula (independent uniform
   points), deliberately NOT centroid-to-centroid: when both roles are spread
   over the country the centroid distance is ~0 while the true mean pair
   distance is hundreds of km (E|X-Y| >= |E[X]-E[Y]|). Road circuity is applied
   later (postprocess), so calibrating it never needs a recompute.

Everything here is pure numpy on already-loaded grids, so it is testable on
synthetic grids without the raster stack; rasters.py does the loading.
"""

import csv

import numpy as np

from transport import config, geo, rasters

ROLE_POINTS_COLUMNS = ["alpha_2", "role", "lat", "lon", "n_cells", "total_weight", "source", "shift_km"]
WITHIN_COLUMNS = ["alpha_2", "role_a", "role_b", "mean_gc_km", "se_km", "source"]
CULTIVATION_BY_CROP_COLUMNS = ["alpha_2", "crop", "lat", "lon", "n_cells", "total_weight", "source", "shift_km"]
WITHIN_BY_CROP_COLUMNS = ["alpha_2", "crop", "role_b", "mean_gc_km", "se_km", "source"]

# Unordered role pairs that get a within-country distance (symmetric, so P->C
# reuses C->P) - the same legs as the between-country journeys, P->P included.
WITHIN_ROLE_PAIRS = config.ROLE_LEGS

_ROLE_SEED_OFFSET = {role: i for i, role in enumerate(rasters.ROLES)}
# Keeps every per-crop RNG stream (compute_cultivation_by_crop_table) from
# ever numerically coinciding with _ROLE_SEED_OFFSET's 0/1/2 (used by
# compute_role_tables' own cultivation/processing/consumption draws) - the
# two tables are never mixed in one output, but a shared seed tuple would
# still be a confusing coincidence to debug later.
_CROP_SEED_OFFSET = 100


def weighted_sample(cell_idx, weights, m, rng, cell_deg=None):
    """m [lat, lon] draws, one weight-proportional cell each (with replacement)
    plus uniform jitter inside the cell, so repeated draws of one heavy cell
    spread over it instead of stacking on its centre. cell_idx are flat indices
    into the (N_LAT, N_LON) grid."""
    cell_deg = cell_deg or config.RASTER_GRID_DEG
    p = np.asarray(weights, dtype="float64")
    picks = rng.choice(len(cell_idx), size=m, p=p / p.sum())
    flat = np.asarray(cell_idx)[picks]
    lat = 90.0 - cell_deg * ((flat // rasters.N_LON) + rng.random(m))
    lon = -180.0 + cell_deg * ((flat % rasters.N_LON) + rng.random(m))
    return np.column_stack([lat, lon])


def medoid_index(points, candidates=None):
    """Index (into `points`) of the candidate with the smallest mean great-circle
    distance to all points. `candidates` defaults to all points; pass a subset
    to keep the distance matrix small (candidates x points)."""
    candidates = np.arange(len(points)) if candidates is None else np.asarray(candidates)
    mean_km = geo.haversine_km_matrix(points[candidates], points).mean(axis=1)
    return int(candidates[int(np.argmin(mean_km))])


def mean_pair_km(points_a, points_b, chunk=500, exclude_self=False):
    """(mean, standard error) of the great-circle km between every a and every b.
    Chunked over rows so the working set stays a few MB. The standard error is
    over the per-chunk row means - an honest, if slightly rough, Monte Carlo
    error for the sampled draws.

    exclude_self=True is for a same-role pair (points_a is points_b): the
    diagonal (a point paired with itself, 0 km) is left out, so each row mean
    is over the n - 1 other points."""
    row_means = []
    n_b = len(points_b)
    for start in range(0, len(points_a), chunk):
        d = geo.haversine_km_matrix(points_a[start : start + chunk], points_b)
        if exclude_self:
            rows = np.arange(len(d))
            d[rows, start + rows] = 0.0
            row_means.append(d.sum(axis=1) / (n_b - 1))
        else:
            row_means.append(d.mean(axis=1))
    row_means = np.concatenate(row_means)
    return float(row_means.mean()), float(row_means.std(ddof=1) / np.sqrt(len(row_means)))


def _cells_by_country(country_grid, n_countries):
    """(order, starts): order = flat cell indices sorted by country id, so
    country k (1-based) owns order[starts[k] : starts[k+1]] - one argsort
    instead of a full-grid scan per country and role."""
    flat = country_grid.ravel()
    order = np.argsort(flat, kind="stable")
    starts = np.concatenate([[0], np.cumsum(np.bincount(flat, minlength=n_countries + 1))])
    return order, starts


def compute_role_tables(countries, grids, sample_size=None, candidate_size=None, seed=None, min_cells=None):
    """(points_rows, within_rows) for every country. countries: the sorted
    country_list dicts (their order defines grids["country"]'s ids);
    grids: rasters.build_role_grids' output.

    Per (country, role): draw `sample_size` weighted cells (seeded per country
    and role, so results don't depend on iteration order); the representative
    point is the medoid over `candidate_size` candidates. A role with fewer
    than `min_cells` weighted cells (or a country with no polygon) falls back
    to the country centroid, and any within-country pair touching such a role
    falls back to the disk formula downstream - both flagged in `source`."""
    sample_size = sample_size or config.POINT_SAMPLE_SIZE
    candidate_size = candidate_size or config.POINT_MEDOID_CANDIDATES
    seed = config.POINT_SAMPLE_SEED if seed is None else seed
    min_cells = min_cells or config.POINT_MIN_WEIGHTED_CELLS

    order, starts = _cells_by_country(grids["country"], len(countries))
    flat_weights = {role: grids[role].ravel() for role in rasters.ROLES}

    points_rows, within_rows = [], []
    for k, country in enumerate(countries, start=1):
        cells = order[starts[k] : starts[k + 1]]
        samples = {}
        for role in rasters.ROLES:
            w = flat_weights[role][cells]
            keep = w > 0
            n_cells = int(keep.sum())
            centroid = (country["lat"], country["lon"])
            if n_cells < min_cells:
                points_rows.append(
                    dict(alpha_2=country["alpha_2"], role=role, lat=centroid[0], lon=centroid[1],
                         n_cells=n_cells, total_weight=float(w[keep].sum()), source="centroid_fallback", shift_km=0.0)
                )
                continue
            rng = np.random.default_rng([seed, k, _ROLE_SEED_OFFSET[role]])
            sample = weighted_sample(cells[keep], w[keep], sample_size, rng)
            samples[role] = sample
            best = sample[medoid_index(sample, np.arange(min(candidate_size, len(sample))))]
            shift = float(geo.haversine_km_matrix([centroid], [best])[0, 0])
            points_rows.append(
                dict(alpha_2=country["alpha_2"], role=role, lat=float(best[0]), lon=float(best[1]),
                     n_cells=n_cells, total_weight=float(w[keep].sum()), source="raster_medoid", shift_km=shift)
            )
        for role_a, role_b in WITHIN_ROLE_PAIRS:
            if role_a in samples and role_b in samples:
                # Independent draws: A and B come from separate RNG streams, so
                # a cell that is heavy for both roles is not paired with itself.
                # A same-role pair (P->P) reuses the role's one sample without
                # its diagonal: no new RNG stream, so the other rows and the
                # medoids stay bit-identical.
                mean_km, se_km = mean_pair_km(samples[role_a], samples[role_b], exclude_self=role_a == role_b)
                within_rows.append(
                    dict(alpha_2=country["alpha_2"], role_a=role_a, role_b=role_b,
                         mean_gc_km=mean_km, se_km=se_km, source="raster")
                )
            else:
                within_rows.append(
                    dict(alpha_2=country["alpha_2"], role_a=role_a, role_b=role_b,
                         mean_gc_km=None, se_km=None, source="disk_fallback")
                )
    return points_rows, within_rows


def compute_cultivation_by_crop_table(countries, grids, crop_grids, sample_size=None, candidate_size=None, seed=None, min_cells=None):
    """(points_rows, within_rows) - the per-crop analogue of
    compute_role_tables, but only for cultivation: one medoid row per
    (country, crop) instead of one per country. Processing/consumption stay
    the SAME single weight distribution as the main role table
    (grids["processing"]/grids["consumption"] - not crop-specific); their
    samples are drawn here with the IDENTICAL seed convention
    compute_role_tables itself uses ([seed, k, _ROLE_SEED_OFFSET[role]]), so
    they are bit-for-bit the same points it would draw, without needing to
    plumb its intermediate samples through. Drawn ONCE per country up front
    (not once per crop) and reused across every crop's within-country
    distance below - crop_grids is a generator (see
    rasters.iter_cropland_by_crop), so the outer loop has to be over crops,
    not countries, and re-drawing a country's fixed processing/consumption
    sample 173 times would be pure waste.

    crop_grids: iterable of (crop_name, weight grid) pairs - NOT a dict of
    every crop's grid held in memory at once (173 arrays at (3600, 7200)
    float64 is ~36 GB); consumed one crop at a time.

    Each crop's cultivation sample uses a THIRD seed component,
    _CROP_SEED_OFFSET + crop_idx (crop_idx = 0-based position in crop_grids'
    iteration order) - unlike the 3 fixed roles, there isn't a small fixed
    set of names to hang a lookup dict on, and a single shared placeholder
    (fine for previewing one crop in isolation, e.g.
    plot_product_journey_figure.py's ad hoc single-crop preview) would make
    every crop draw from the identical RNG stream if this were ever called
    for more than one crop at once - wrong for computing all of them
    together, since crops with a similar weight shape would then get
    suspiciously identical sample offsets.

    Same POINT_MIN_WEIGHTED_CELLS fallback-to-centroid rule as
    compute_role_tables - expected to trigger far more often here, since
    most crops occupy very few cells in most countries."""
    sample_size = sample_size or config.POINT_SAMPLE_SIZE
    candidate_size = candidate_size or config.POINT_MEDOID_CANDIDATES
    seed = config.POINT_SAMPLE_SEED if seed is None else seed
    min_cells = min_cells or config.POINT_MIN_WEIGHTED_CELLS

    order, starts = _cells_by_country(grids["country"], len(countries))
    flat_weights = {role: grids[role].ravel() for role in ("processing", "consumption")}

    role_samples = {}  # k -> {role: sample_or_None}
    for k, country in enumerate(countries, start=1):
        cells = order[starts[k] : starts[k + 1]]
        role_samples[k] = {}
        for role in ("processing", "consumption"):
            w = flat_weights[role][cells]
            keep = w > 0
            if int(keep.sum()) < min_cells:
                role_samples[k][role] = None
                continue
            rng = np.random.default_rng([seed, k, _ROLE_SEED_OFFSET[role]])
            role_samples[k][role] = weighted_sample(cells[keep], w[keep], sample_size, rng)

    points_rows, within_rows = [], []
    for crop_idx, (crop, crop_grid) in enumerate(crop_grids):
        crop_flat = crop_grid.ravel()
        for k, country in enumerate(countries, start=1):
            cells = order[starts[k] : starts[k + 1]]
            centroid = (country["lat"], country["lon"])
            w = crop_flat[cells]
            keep = w > 0
            n_cells = int(keep.sum())

            cultivation_sample = None
            if n_cells < min_cells:
                points_rows.append(
                    dict(alpha_2=country["alpha_2"], crop=crop, lat=centroid[0], lon=centroid[1],
                         n_cells=n_cells, total_weight=float(w[keep].sum()), source="centroid_fallback", shift_km=0.0)
                )
            else:
                rng = np.random.default_rng([seed, k, _CROP_SEED_OFFSET + crop_idx])
                cultivation_sample = weighted_sample(cells[keep], w[keep], sample_size, rng)
                best = cultivation_sample[medoid_index(cultivation_sample, np.arange(min(candidate_size, len(cultivation_sample))))]
                shift = float(geo.haversine_km_matrix([centroid], [best])[0, 0])
                points_rows.append(
                    dict(alpha_2=country["alpha_2"], crop=crop, lat=float(best[0]), lon=float(best[1]),
                         n_cells=n_cells, total_weight=float(w[keep].sum()), source="raster_medoid", shift_km=shift)
                )

            for role in ("processing", "consumption"):
                role_sample = role_samples[k][role]
                if cultivation_sample is None or role_sample is None:
                    within_rows.append(
                        dict(alpha_2=country["alpha_2"], crop=crop, role_b=role, mean_gc_km=None, se_km=None, source="disk_fallback")
                    )
                    continue
                mean_km, se_km = mean_pair_km(cultivation_sample, role_sample)
                within_rows.append(
                    dict(alpha_2=country["alpha_2"], crop=crop, role_b=role, mean_gc_km=mean_km, se_km=se_km, source="raster")
                )
    return points_rows, within_rows


def write_cultivation_by_crop_tables(points_rows, within_rows, points_path=None, within_path=None):
    points_path = points_path or config.CULTIVATION_POINTS_BY_CROP_CSV
    within_path = within_path or config.WITHIN_COUNTRY_BY_CROP_CSV
    points_path.parent.mkdir(parents=True, exist_ok=True)
    for path, columns, rows in (
        (points_path, CULTIVATION_BY_CROP_COLUMNS, points_rows),
        (within_path, WITHIN_BY_CROP_COLUMNS, within_rows),
    ):
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=columns)
            writer.writeheader()
            writer.writerows(rows)


def load_cultivation_by_crop_points(path=None):
    """{(alpha_2, crop): {"lat", "lon", "source"}} from cultivation_points_by_crop.csv."""
    path = path or config.CULTIVATION_POINTS_BY_CROP_CSV
    with open(path, newline="", encoding="utf-8") as f:
        return {
            (row["alpha_2"], row["crop"]): {"lat": float(row["lat"]), "lon": float(row["lon"]), "source": row["source"]}
            for row in csv.DictReader(f)
        }


def load_within_by_crop(path=None):
    """{(alpha_2, crop, role_b): {"mean_gc_km": float | None, "source"}} from
    within_country_distances_by_crop.csv - role_a is always "cultivation"
    (see compute_cultivation_by_crop_table), so it isn't part of the key."""
    path = path or config.WITHIN_COUNTRY_BY_CROP_CSV
    with open(path, newline="", encoding="utf-8") as f:
        return {
            (row["alpha_2"], row["crop"], row["role_b"]): {
                "mean_gc_km": float(row["mean_gc_km"]) if row["mean_gc_km"] else None,
                "source": row["source"],
            }
            for row in csv.DictReader(f)
        }


def write_tables(points_rows, within_rows, points_path=None, within_path=None):
    points_path = points_path or config.COUNTRY_ROLE_POINTS_CSV
    within_path = within_path or config.WITHIN_COUNTRY_DISTANCES_CSV
    points_path.parent.mkdir(parents=True, exist_ok=True)
    for path, columns, rows in ((points_path, ROLE_POINTS_COLUMNS, points_rows), (within_path, WITHIN_COLUMNS, within_rows)):
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=columns)
            writer.writeheader()
            writer.writerows(rows)


def load_role_points(path=None):
    """{(alpha_2, role): {"lat", "lon", "source"}} from country_role_points.csv."""
    path = path or config.COUNTRY_ROLE_POINTS_CSV
    with open(path, newline="", encoding="utf-8") as f:
        return {
            (row["alpha_2"], row["role"]): {"lat": float(row["lat"]), "lon": float(row["lon"]), "source": row["source"]}
            for row in csv.DictReader(f)
        }


def load_within_distances(path=None):
    """{(alpha_2, role_a, role_b): {"mean_gc_km": float | None, "source"}}, with
    the role pair stored in WITHIN_ROLE_PAIRS order (lookup either order via
    within_key)."""
    path = path or config.WITHIN_COUNTRY_DISTANCES_CSV
    with open(path, newline="", encoding="utf-8") as f:
        return {
            (row["alpha_2"], row["role_a"], row["role_b"]): {
                "mean_gc_km": float(row["mean_gc_km"]) if row["mean_gc_km"] else None,
                "source": row["source"],
            }
            for row in csv.DictReader(f)
        }


def within_key(alpha_2, role_a, role_b):
    """Lookup key for a within-country pair in either role order."""
    if (role_a, role_b) in WITHIN_ROLE_PAIRS:
        return (alpha_2, role_a, role_b)
    return (alpha_2, role_b, role_a)
