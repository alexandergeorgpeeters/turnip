"""Inland waterway network from HydroRIVERS v1.0 (global river topology),
filtered to a global stream-order threshold (config.WATERWAY_MAX_ORD_FLOW) as
a proxy for "plausibly barge-navigable for commercial freight" - this
project's explicit choice over curating specific named river systems (Rhine,
Mississippi, ...), accepted as an imperfect proxy in the same spirit as this
project's other documented simplifications (see config.py's comment on
WATERWAY_MAX_ORD_FLOW for why ORD_FLOW, not ORD_CLAS, and how the threshold
was chosen).
See network_graph.load_waterway_geograph() for how this plugs into the
combined journey graph.

Needs the packages in requirements-raster.txt (geopandas); nothing else in
the pipeline imports this module - same posture as rasters.py.

HydroRIVERS_v10_shp.zip is a single global shapefile (~1.25 GB .shp, ~873 MB
.dbf) - filtering it down BEFORE building a graph is required, not optional
(the same lesson already learned once with the raster inputs - see
rasters.py's tif_alignment/block_sum). filter_navigable_rivers pushes the
ORD_FLOW threshold down as a GDAL attribute filter and reads only the one
column it needs, so the full dataset is never materialized in memory at
native size; build_waterway_geograph then caches that filtered GeoJSON so the
expensive read only ever happens once.
"""

import zipfile

from transport import config


def ensure_extracted():
    """Idempotently extract HYDRORIVERS_ZIP into data/external/extracted/ -
    same convention as rasters.ensure_extracted."""
    if config.HYDRORIVERS_SHP.exists():
        return
    config.EXTRACTED_DIR.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(config.HYDRORIVERS_ZIP) as z:
        z.extractall(config.EXTRACTED_DIR)


def filter_navigable_rivers(shp_path, max_ord_flow):
    """GeoDataFrame of LineStrings with ORD_FLOW <= max_ord_flow (i.e.
    discharge above the class's lower bound - ORD_FLOW is a logarithmic
    discharge-based size class, 1 = biggest; see config.py's comment on
    WATERWAY_MAX_ORD_FLOW for why this is ORD_FLOW and not ORD_CLAS). Reads
    only the ORD_FLOW column (+ geometry) and pushes the threshold down as a
    GDAL attribute filter (where=) so the full global dataset is never
    materialized in memory at native size. shp_path may be any OGR-readable
    path (a real .shp or a small .geojson test fixture)."""
    import geopandas as gpd

    return gpd.read_file(shp_path, columns=["ORD_FLOW"], where=f"ORD_FLOW <= {max_ord_flow}")


def build_waterway_geograph(
    shp_path=None,
    filtered_geojson_path=None,
    max_ord_flow=None,
    precision=None,
    pct_to_keep=None,
    use_cache=True,
):
    """Filter HydroRIVERS to max_ord_flow (extracting the raw zip first if
    needed), cache the filtered GeoJSON, and build a GeoGraph from it via
    scgraph's own geometry-to-graph pipeline (GeoGraph.load_from_geojson:
    merges lines, Visvalingam-simplifies to pct_to_keep, rounds coordinates
    to precision decimal places and merges lines sharing a rounded endpoint -
    that rounding/merge step IS the node de-duplication). use_cache=False
    forces a re-filter even if filtered_geojson_path already exists (e.g. in
    tests, or after changing max_ord_flow without deleting the cache)."""
    from scgraph.geograph import GeoGraph

    shp_path = config.HYDRORIVERS_SHP if shp_path is None else shp_path
    filtered_geojson_path = (
        config.WATERWAY_FILTERED_GEOJSON if filtered_geojson_path is None else filtered_geojson_path
    )
    max_ord_flow = config.WATERWAY_MAX_ORD_FLOW if max_ord_flow is None else max_ord_flow
    precision = config.WATERWAY_GEOJSON_PRECISION if precision is None else precision
    pct_to_keep = config.WATERWAY_GEOJSON_PCT_TO_KEEP if pct_to_keep is None else pct_to_keep

    if not (use_cache and filtered_geojson_path.exists()):
        ensure_extracted()
        gdf = filter_navigable_rivers(shp_path, max_ord_flow)
        filtered_geojson_path.parent.mkdir(parents=True, exist_ok=True)
        gdf.to_file(filtered_geojson_path, driver="GeoJSON")

    return GeoGraph.load_from_geojson(
        str(filtered_geojson_path), precision=precision, pct_to_keep=pct_to_keep, silent=True
    )
