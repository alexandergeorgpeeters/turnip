import numpy as np

from transport import country_points, geo, rasters

ROWS = 40  # synthetic grids only need the top rows of the world grid (lat ~90..88)


def _grid():
    return np.zeros((ROWS, rasters.N_LON), dtype="float32")


def _flat(row, col):
    return row * rasters.N_LON + col


def test_weighted_sample_stays_in_the_weighted_cell_and_is_reproducible():
    cell = _flat(10, 3600)
    a = country_points.weighted_sample([cell], [5.0], 200, np.random.default_rng(1))
    b = country_points.weighted_sample([cell], [5.0], 200, np.random.default_rng(1))
    assert np.array_equal(a, b)
    d = 0.05
    assert a[:, 0].min() >= 90 - d * 11 and a[:, 0].max() <= 90 - d * 10
    assert a[:, 1].min() >= -180 + d * 3600 and a[:, 1].max() <= -180 + d * 3601


def test_weighted_sample_follows_the_weights():
    heavy, light = _flat(5, 100), _flat(5, 900)
    pts = country_points.weighted_sample([heavy, light], [9.0, 1.0], 4000, np.random.default_rng(2))
    share_heavy = (pts[:, 1] < -180 + 0.05 * 500).mean()
    assert 0.86 < share_heavy < 0.94


def test_medoid_lies_in_the_heavy_cluster_not_between_clusters():
    rng = np.random.default_rng(3)
    heavy = np.column_stack([rng.normal(0, 0.05, 90), rng.normal(0, 0.05, 90)])
    light = np.column_stack([rng.normal(0, 0.05, 10), rng.normal(20, 0.05, 10)])
    pts = np.vstack([heavy, light])
    best = pts[country_points.medoid_index(pts)]
    assert abs(best[1]) < 1  # a mean would sit ~2 deg east, in empty space


def test_mean_pair_km_known_distance_and_zero_error_for_constants():
    a = np.array([[0.0, 0.0]] * 4)
    b = np.array([[0.0, 1.0]] * 6)
    mean_km, se = country_points.mean_pair_km(a, b, chunk=2)
    assert abs(mean_km - geo.EARTH_RADIUS_KM * np.radians(1.0)) < 1e-6
    assert se == 0.0


def test_mean_pair_km_exclude_self_matches_a_brute_force_off_diagonal_mean():
    rng = np.random.default_rng(11)
    pts = np.column_stack([rng.uniform(40, 50, 37), rng.uniform(0, 10, 37)])
    d = geo.haversine_km_matrix(pts, pts)
    off_diagonal = d[~np.eye(len(pts), dtype=bool)].mean()
    mean_km, se = country_points.mean_pair_km(pts, pts, chunk=10, exclude_self=True)
    assert abs(mean_km - off_diagonal) < 1e-9
    assert se > 0
    # with the zero diagonal included the mean is lower by exactly (n - 1) / n
    with_self, _ = country_points.mean_pair_km(pts, pts, chunk=10)
    assert abs(with_self - off_diagonal * (len(pts) - 1) / len(pts)) < 1e-9


def test_uniform_disk_reproduces_the_old_disk_formula():
    # Uniform weights over a disk of radius r: the mean distance between two
    # independent points is (128 / (45 pi)) r ~= 0.9054 r - the closed form the
    # previous self-distance was built on.
    radius_km = 300.0
    cell_km = 111.195 * 0.05
    # A disk around the equator (row 1800 = lat 0), where a cell is ~square.
    # Only flat cell indices are needed, so no full-size grid is allocated.
    rows, cols = np.mgrid[1730:1871, 3500:3701]
    inside = np.hypot((rows - 1800) * cell_km, (cols - 3600) * cell_km) <= radius_km
    idx = (rows * rasters.N_LON + cols)[inside]
    rng_a, rng_b = np.random.default_rng(4), np.random.default_rng(5)
    a = country_points.weighted_sample(idx, np.ones(len(idx)), 3000, rng_a)
    b = country_points.weighted_sample(idx, np.ones(len(idx)), 3000, rng_b)
    mean_km, _ = country_points.mean_pair_km(a, b)
    assert abs(mean_km / (0.9054 * radius_km) - 1) < 0.04


def _synthetic_tables(**kwargs):
    countries = [
        {"alpha_2": "AA", "lat": 89.0, "lon": 0.0},
        {"alpha_2": "BB", "lat": 89.5, "lon": 30.0},
    ]
    country = np.zeros((ROWS, rasters.N_LON), dtype="int16")
    country[0:20, 3500:3700] = 1  # country AA: a 20 x 200 cell block
    country[30, 4000:4002] = 2  # country BB: two cells
    grids = {"country": country, "cultivation": _grid(), "processing": _grid(), "consumption": _grid()}
    grids["cultivation"][0:20, 3500:3550] = 1.0  # west end of AA
    grids["processing"][0:20, 3650:3700] = 1.0  # east end of AA
    grids["consumption"][0:20, 3500:3700] = 1.0  # all of AA
    grids["cultivation"][30, 4000:4002] = 1.0  # BB has only 2 weighted cells (< min_cells)
    return countries, grids, country_points.compute_role_tables(
        countries, grids, sample_size=400, candidate_size=200, seed=7, min_cells=5, **kwargs
    )


def test_compute_role_tables_points_and_fallbacks():
    countries, grids, (points, within) = _synthetic_tables()
    by_key = {(r["alpha_2"], r["role"]): r for r in points}
    assert len(points) == 6 and len(within) == 8  # 2 countries x 4 role pairs (P->P included)

    cult, proc = by_key[("AA", "cultivation")], by_key[("AA", "processing")]
    assert cult["source"] == "raster_medoid" and proc["source"] == "raster_medoid"
    assert cult["lon"] < proc["lon"]  # cultivation sits west of processing
    assert -180 + 0.05 * 3500 <= cult["lon"] <= -180 + 0.05 * 3550  # medoid is inside the weighted block

    # BB's cultivation has 2 weighted cells (< min_cells) -> centroid; its other roles have none
    assert by_key[("BB", "cultivation")]["source"] == "centroid_fallback"
    assert by_key[("BB", "cultivation")]["lat"] == 89.5

    within_by_key = {(r["alpha_2"], r["role_a"], r["role_b"]): r for r in within}
    cp = within_by_key[("AA", "cultivation", "processing")]
    cu = within_by_key[("AA", "cultivation", "consumption")]
    assert cp["source"] == "raster" and cp["mean_gc_km"] > cu["mean_gc_km"]  # far-apart roles > overlapping roles
    assert within_by_key[("BB", "cultivation", "processing")]["source"] == "disk_fallback"
    assert within_by_key[("BB", "cultivation", "processing")]["mean_gc_km"] is None

    # P->P: the processing sample against itself without the diagonal - a
    # 50-cell-wide block, so well below the C->P distance across the country
    pp = within_by_key[("AA", "processing", "processing")]
    assert pp["source"] == "raster" and 0 < pp["mean_gc_km"] < cp["mean_gc_km"]
    assert within_by_key[("BB", "processing", "processing")]["source"] == "disk_fallback"


def test_compute_role_tables_p_to_p_leaves_the_other_rows_unchanged(monkeypatch):
    _, _, (points, within) = _synthetic_tables()
    monkeypatch.setattr(country_points, "WITHIN_ROLE_PAIRS", tuple(p for p in country_points.WITHIN_ROLE_PAIRS if p[0] != p[1]))
    _, _, (points_old, within_old) = _synthetic_tables()
    assert points == points_old
    assert [r for r in within if r["role_a"] != r["role_b"]] == within_old


def test_compute_role_tables_is_reproducible():
    _, _, first = _synthetic_tables()
    _, _, second = _synthetic_tables()
    assert first == second


def _synthetic_crop_tables(**kwargs):
    countries = [
        {"alpha_2": "AA", "lat": 89.0, "lon": 0.0},
        {"alpha_2": "BB", "lat": 89.5, "lon": 30.0},
    ]
    country = np.zeros((ROWS, rasters.N_LON), dtype="int16")
    country[0:20, 3500:3700] = 1  # country AA: a 20 x 200 cell block
    country[30, 4000:4002] = 2  # country BB: two cells
    processing = _grid()
    processing[0:20, 3650:3700] = 1.0  # east end of AA
    consumption = _grid()
    consumption[0:20, 3500:3700] = 1.0  # all of AA
    grids = {"country": country, "processing": processing, "consumption": consumption}

    coffee = _grid()
    coffee[0:20, 3500:3550] = 1.0  # AA has plenty of coffee (west end); BB has none
    wheat = _grid()
    wheat[30, 4000:4002] = 1.0  # BB has only 2 weighted cells (< min_cells); AA has none
    crop_grids = [("coffee", coffee), ("wheat", wheat)]

    return countries, grids, country_points.compute_cultivation_by_crop_table(
        countries, grids, crop_grids, sample_size=400, candidate_size=200, seed=7, min_cells=5, **kwargs
    )


def test_compute_cultivation_by_crop_table_points_and_fallbacks():
    countries, grids, (points, within) = _synthetic_crop_tables()
    by_key = {(r["alpha_2"], r["crop"]): r for r in points}
    assert len(points) == 4  # 2 countries x 2 crops

    coffee_aa = by_key[("AA", "coffee")]
    assert coffee_aa["source"] == "raster_medoid"
    assert -180 + 0.05 * 3500 <= coffee_aa["lon"] <= -180 + 0.05 * 3550  # medoid inside the weighted block

    # BB's wheat has 2 weighted cells (< min_cells) -> centroid fallback
    wheat_bb = by_key[("BB", "wheat")]
    assert wheat_bb["source"] == "centroid_fallback" and wheat_bb["lat"] == 89.5 and wheat_bb["n_cells"] == 2
    # AA has zero weighted wheat cells at all -> also a fallback, with n_cells=0
    wheat_aa = by_key[("AA", "wheat")]
    assert wheat_aa["source"] == "centroid_fallback" and wheat_aa["n_cells"] == 0
    coffee_bb = by_key[("BB", "coffee")]
    assert coffee_bb["source"] == "centroid_fallback" and coffee_bb["n_cells"] == 0

    within_by_key = {(r["alpha_2"], r["crop"], r["role_b"]): r for r in within}
    assert len(within) == 8  # 2 countries x 2 crops x 2 roles (processing, consumption)
    cp = within_by_key[("AA", "coffee", "processing")]
    assert cp["source"] == "raster" and cp["mean_gc_km"] > 0
    # BB's wheat cultivation is a centroid fallback -> its within-country rows fall back too
    assert within_by_key[("BB", "wheat", "processing")]["source"] == "disk_fallback"
    assert within_by_key[("BB", "wheat", "processing")]["mean_gc_km"] is None


def test_compute_cultivation_by_crop_table_is_reproducible():
    _, _, first = _synthetic_crop_tables()
    _, _, second = _synthetic_crop_tables()
    assert first == second


def test_compute_cultivation_by_crop_table_gives_different_crops_independent_samples():
    # two crops sharing the EXACT same weighted cells must still land on
    # different medoid draws (a shared crop-index seed component would make
    # them numerically identical, silently duplicating "independent" crops).
    countries = [{"alpha_2": "AA", "lat": 89.0, "lon": 0.0}]
    country = np.zeros((ROWS, rasters.N_LON), dtype="int16")
    country[0:5, 3500:3520] = 1
    grids = {"country": country, "processing": _grid(), "consumption": _grid()}
    same_shape = _grid()
    same_shape[0:5, 3500:3520] = 1.0
    crop_grids = [("crop_a", same_shape), ("crop_b", same_shape.copy())]

    points, _ = country_points.compute_cultivation_by_crop_table(
        countries, grids, crop_grids, sample_size=400, candidate_size=200, seed=7, min_cells=5
    )
    by_crop = {r["crop"]: r for r in points}
    assert (by_crop["crop_a"]["lat"], by_crop["crop_a"]["lon"]) != (by_crop["crop_b"]["lat"], by_crop["crop_b"]["lon"])


def test_cultivation_by_crop_tables_round_trip_through_csv(tmp_path):
    _, _, (points, within) = _synthetic_crop_tables()
    p, w = tmp_path / "cultivation_by_crop.csv", tmp_path / "within_by_crop.csv"
    country_points.write_cultivation_by_crop_tables(points, within, p, w)
    loaded_points = country_points.load_cultivation_by_crop_points(p)
    assert loaded_points[("AA", "coffee")]["source"] == "raster_medoid"
    assert loaded_points[("BB", "wheat")]["source"] == "centroid_fallback"
    loaded_within = country_points.load_within_by_crop(w)
    assert loaded_within[("AA", "coffee", "processing")]["source"] == "raster"
    assert loaded_within[("AA", "coffee", "processing")]["mean_gc_km"] > 0
    assert loaded_within[("BB", "wheat", "processing")]["mean_gc_km"] is None  # centroid-fallback crop: disk fallback


def test_tables_round_trip_through_csv(tmp_path):
    _, _, (points, within) = _synthetic_tables()
    p, w = tmp_path / "points.csv", tmp_path / "within.csv"
    country_points.write_tables(points, within, p, w)
    loaded_points = country_points.load_role_points(p)
    loaded_within = country_points.load_within_distances(w)
    assert loaded_points[("AA", "processing")]["source"] == "raster_medoid"
    assert loaded_within[("BB", "cultivation", "processing")]["mean_gc_km"] is None
    assert country_points.within_key("AA", "processing", "cultivation") == ("AA", "cultivation", "processing")
