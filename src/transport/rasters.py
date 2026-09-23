"""Role weight rasters on ONE common grid, plus country attribution of its cells.

Each role's "where does this happen" raster is resampled onto a shared 0.05 deg
WGS84 grid (7200 x 3600, row 0 = north, ~5.6 km at the equator - CROPGRIDS'
native grid):

    cultivation   CROPGRIDS harvested area, summed over all 173 crops (ha)
    processing    non-residential built-up surface (m2), 30 arcsec source
    consumption   GHS-POP population (people), 30 arcsec source

The two 30 arcsec sources are shifted against the 0.05 deg edges by a whole
number of 1/120 deg cells (built-up: exactly 2 columns, 108 rows; population:
0.95 columns / 108.05 rows, i.e. 45 m off a cell edge), so each 6 x 6 block of
source cells is summed into one target cell with plain numpy - exact
mass-preserving aggregation, ~20 s per file. (GDAL's `sum` resampling via
rasterio.warp.reproject was tried first and did not finish the 26 MB built-up
file in over 4 minutes, so it is deliberately not used.)
CROPGRIDS' netCDF stores latitude south-to-north, so it is flipped to north-up.

Needs the packages in requirements-raster.txt (rasterio, geopandas, netCDF4);
nothing else in the pipeline imports this module.
"""

import zipfile

import numpy as np

from transport import config

N_LON = 7200
N_LAT = 3600

ROLES = ("cultivation", "processing", "consumption")


def grid_transform():
    from rasterio.transform import from_origin

    return from_origin(-180.0, 90.0, config.RASTER_GRID_DEG, config.RASTER_GRID_DEG)


def cell_centres():
    """(lat[N_LAT], lon[N_LON]) of the cell centres; lat is descending (north-up)."""
    d = config.RASTER_GRID_DEG
    return 90.0 - d * (np.arange(N_LAT) + 0.5), -180.0 + d * (np.arange(N_LON) + 0.5)


def _tif_path(zip_path):
    return config.EXTRACTED_DIR / (zip_path.stem + ".tif")


def _cropgrids_dir():
    return config.EXTRACTED_DIR / "CROPGRIDSv1.08_NC_maps"


def ensure_extracted():
    """Idempotently extract the raster zips into the gitignored
    data/external/extracted/ (GDAL/netCDF4 need real files; reading a 380 MB
    deflated tif through /vsizip is far slower than a one-off extraction)."""
    config.EXTRACTED_DIR.mkdir(parents=True, exist_ok=True)
    for zip_path in (config.POPULATION_ZIP, config.NONRES_BUILT_ZIP):
        if not _tif_path(zip_path).exists():
            with zipfile.ZipFile(zip_path) as z:
                z.extract(_tif_path(zip_path).name, config.EXTRACTED_DIR)
    if not _cropgrids_dir().exists():
        with zipfile.ZipFile(config.CROPGRIDS_ZIP) as z:
            z.extractall(config.EXTRACTED_DIR)


def _crop_name_from_path(path):
    """"CROPGRIDSv1.08_coffee.nc" -> "coffee"."""
    return path.stem.removeprefix("CROPGRIDSv1.08_")


def _load_one_crop_file(path):
    """One CROPGRIDS crop layer as a north-up (N_LAT, N_LON) float64 array in
    hectares. CROPGRIDS marks missing cells with -1 (unmasked in the
    netCDF), so anything <= 0 counts as no crop; the netCDF stores latitude
    south-to-north, so it's flipped to north-up."""
    import netCDF4

    with netCDF4.Dataset(path) as d:
        lat = d["lat"][:]
        if not lat[0] < lat[-1]:
            raise ValueError(f"{path.name}: expected south-to-north latitudes")
        values = np.ma.filled(d[config.CROPGRIDS_VARIABLE][:], 0).astype("float64")
    return np.flipud(np.where(values > 0, values, 0.0))


def _crop_files():
    files = sorted(_cropgrids_dir().glob("CROPGRIDSv1.08_*.nc"))
    if not files:
        raise FileNotFoundError(f"no CROPGRIDS crop files under {_cropgrids_dir()}")
    return files


def load_cropland_ha():
    """Sum of config.CROPGRIDS_VARIABLE over every crop file, as a north-up
    (N_LAT, N_LON) float64 array in hectares."""
    total = np.zeros((N_LAT, N_LON), dtype="float64")
    for path in _crop_files():
        total += _load_one_crop_file(path)
    return total


def iter_cropland_by_crop():
    """Yields (crop_name, north-up (N_LAT, N_LON) float64 array in hectares),
    one CROPGRIDS crop file (174 today) at a time - for per-crop cultivation
    points (see country_points.compute_cultivation_by_crop_table). A
    GENERATOR, deliberately not a {crop_name: array} dict of all of them at
    once: 174 arrays at (3600, 7200) float64 would be ~36 GB held
    simultaneously. Reuses _load_one_crop_file, the exact same read/
    validate/flip logic load_cropland_ha's summed loader uses, so the two
    can never silently drift apart."""
    for path in _crop_files():
        yield _crop_name_from_path(path), _load_one_crop_file(path)


def tif_alignment(transform, factor):
    """(col0, row0): source column whose left edge is lon -180 and the number of
    source rows between lat 90 and the raster's top edge, for a WGS84 raster
    whose cells are `factor` times smaller than the target grid. Raises if the
    raster is not on the target lattice to within a tenth of a source cell
    (would need real resampling), or if the top edge is not on a block row."""
    cell = config.RASTER_GRID_DEG / factor
    if abs(abs(transform.a) - cell) > cell * 1e-4 or abs(abs(transform.e) - cell) > cell * 1e-4:
        raise ValueError(f"cell size {transform.a} is not 1/{factor} of {config.RASTER_GRID_DEG} deg")
    col_exact = (-180.0 - transform.c) / cell
    row_exact = (transform.f - 90.0) / transform.e
    col0, row0 = round(col_exact), round(row_exact)
    if abs(col_exact - col0) > 0.1 or abs(row_exact - row0) > 0.1:
        raise ValueError(f"raster is off the target lattice by ({col_exact - col0:.2f}, {row_exact - row0:.2f}) cells")
    if row0 % factor:
        raise ValueError(f"raster top edge is {row0} source rows below lat 90, not a multiple of {factor}")
    return col0, row0


def block_sum(a, factor):
    """Sum non-overlapping factor x factor blocks of a 2-D array (its shape must
    be a multiple of factor). Negative values (nodata sentinels) count as 0."""
    a = np.clip(np.asarray(a, dtype="float64"), 0, None)
    h, w = a.shape
    return a.reshape(h // factor, factor, w // factor, factor).sum(axis=(1, 3))


def load_block_summed_tif(path, strip_target_rows=50):
    """A 30 arcsec global raster summed onto the common grid, one strip of
    `strip_target_rows` target rows at a time (bounded memory: the population
    file is 7.4 GB uncompressed as float64). Source cells outside lon
    -180..180 (both files carry a couple of padding columns) are dropped."""
    import rasterio
    from rasterio.windows import Window

    out = np.zeros((N_LAT, N_LON), dtype="float64")
    with rasterio.open(path) as src:
        factor = round(config.RASTER_GRID_DEG / abs(src.transform.a))
        col0, row0 = tif_alignment(src.transform, factor)
        first_target_row = row0 // factor
        n_source_rows = min(src.height, (N_LAT - first_target_row) * factor)
        n_source_rows -= n_source_rows % factor
        for r in range(0, n_source_rows, strip_target_rows * factor):
            n = min(strip_target_rows * factor, n_source_rows - r)
            strip = src.read(1, window=Window(col0, r, N_LON * factor, n))
            t = first_target_row + r // factor
            out[t : t + n // factor] = block_sum(strip, factor)
    return out


def load_country_index(codes):
    """int16 (N_LAT, N_LON): 1 + index into `codes` (alpha-2 list) of the country
    each cell belongs to, 0 for none. Natural Earth map units, keyed by
    ISO_A2_EH. Rasterized with all_touched so coastal cells and tiny islands
    get a country (with cell-centre sampling a coastal cell whose centre is
    offshore would silently drop its population), largest shapes first so a
    small territory or enclave overwrites its big neighbour on shared cells."""
    import geopandas as gpd
    from rasterio.features import rasterize

    lookup = {code: i + 1 for i, code in enumerate(codes)}
    units = gpd.read_file(f"zip://{config.COUNTRY_BOUNDARIES_ZIP}")
    units = units[units["ISO_A2_EH"].isin(lookup)].copy()
    # Ordering only, so shapely's planar area in degrees^2 is fine (GeoSeries.area warns).
    units["_area"] = [geom.area for geom in units.geometry]
    units = units.sort_values("_area", ascending=False)
    shapes = [(geom, lookup[iso]) for geom, iso in zip(units.geometry, units["ISO_A2_EH"])]
    return rasterize(
        shapes,
        out_shape=(N_LAT, N_LON),
        transform=grid_transform(),
        fill=0,
        all_touched=True,
        dtype="int16",
    )


def build_role_grids(codes, use_cache=True):
    """{"country": int16 index grid, "cultivation"/"processing"/"consumption":
    float32 weight grids}. Cached in config.ROLE_GRIDS_NPZ (~1-2 min to build,
    ~seconds to load); the cache stores the country-code order it was built
    with and is rebuilt if `codes` differs."""
    codes = list(codes)
    if use_cache and config.ROLE_GRIDS_NPZ.exists():
        cached = np.load(config.ROLE_GRIDS_NPZ, allow_pickle=False)
        if list(cached["codes"]) == codes:
            return {k: cached[k] for k in ("country",) + ROLES}
    ensure_extracted()
    grids = {
        "country": load_country_index(codes),
        "cultivation": load_cropland_ha().astype("float32"),
        "processing": load_block_summed_tif(_tif_path(config.NONRES_BUILT_ZIP)).astype("float32"),
        "consumption": load_block_summed_tif(_tif_path(config.POPULATION_ZIP)).astype("float32"),
    }
    np.savez_compressed(config.ROLE_GRIDS_NPZ, codes=np.array(codes), **grids)
    return grids
