"""Inland waterway network from HydroRIVERS v1.0 (global river topology),
filtered to a global stream-order threshold (config.WATERWAY_MAX_ORD_FLOW) as
a proxy for "plausibly barge-navigable for commercial freight" - this
project's explicit choice over curating specific named river systems (Rhine,
Mississippi, ...), accepted as an imperfect proxy in the same spirit as this
project's other documented simplifications (see config.py's comment on
WATERWAY_MAX_ORD_FLOW for why ORD_FLOW, not ORD_CLAS, and how the threshold
was chosen).
What "plausibly navigable" means is config.WATERWAY_SELECTION: "whitelist"
(the default - only the river systems curated in config.NAVIGABLE_RIVERS_CSV,
each up to its own discharge class, resolved to HydroRIVERS MAIN_RIV ids) or
"discharge" (the ORD_FLOW threshold alone, which cannot tell the Niger or Syr
Darya from the Main or Oder). See load_navigable_rivers / filter_whitelisted_rivers.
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

import csv
import hashlib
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


def selection_fingerprint(selection=None, navigable_rivers_path=None):
    """Short string naming WHICH waterway network config selects: "discharge:<max
    ORD_FLOW>", or "whitelist:<hash of the CSV bytes>" - so editing the whitelist
    changes it. journey's graph cache stores it and is rebuilt when it differs, and
    the whitelist's cached GeoJSON file name carries the hash, so neither needs to
    be deleted by hand after a whitelist edit."""
    selection = config.WATERWAY_SELECTION if selection is None else selection
    if selection == "discharge":
        return f"discharge:{config.WATERWAY_MAX_ORD_FLOW}"
    path = config.NAVIGABLE_RIVERS_CSV if navigable_rivers_path is None else navigable_rivers_path
    try:
        digest = hashlib.sha1(open(path, "rb").read()).hexdigest()[:10]
    except OSError:
        digest = "missing"
    return f"whitelist:{digest}"


def load_navigable_rivers(path=None):
    """The curated whitelist: one dict per row of config.NAVIGABLE_RIVERS_CSV -
    {system, anchor_lat, anchor_lon, max_ord_flow, source, note} (lat/lon float,
    max_ord_flow int). A system is a whole HydroRIVERS river system (basin),
    named by one anchor point on its main stem; max_ord_flow is the smallest
    discharge class (see WATERWAY_MAX_ORD_FLOW's comment) kept in it, so a
    system's navigable main stem and big tributaries stay while its headwaters
    go. An optional `clip` column ("min_lon min_lat max_lon max_lat") keeps only the
    reaches of that system that touch the box - a Golden Inland Waterway kept as a
    stretch (parsed to a 4-tuple, None when empty or the column is absent). Rows
    whose system starts with "#" are skipped (commented-out candidates)."""
    path = config.NAVIGABLE_RIVERS_CSV if path is None else path
    entries = []
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if not row["system"] or row["system"].lstrip().startswith("#"):
                continue
            entries.append(
                {
                    "system": row["system"].strip(),
                    "anchor_lat": float(row["anchor_lat"]),
                    "anchor_lon": float(row["anchor_lon"]),
                    "max_ord_flow": int(row["max_ord_flow"]),
                    "clip": _parse_clip(row.get("clip")),
                    "source": row.get("source", ""),
                    "note": row.get("note", ""),
                }
            )
    return entries


def _parse_clip(text):
    """(min_lon, min_lat, max_lon, max_lat) from "min_lon min_lat max_lon max_lat",
    None for an empty cell. A malformed box raises (a silently ignored clip would
    put a whole river system back in the graph)."""
    if not text or not text.strip():
        return None
    parts = text.split()
    if len(parts) != 4:
        raise ValueError(f"clip must be 'min_lon min_lat max_lon max_lat', got {text!r}")
    min_lon, min_lat, max_lon, max_lat = (float(p) for p in parts)
    if min_lon >= max_lon or min_lat >= max_lat:
        raise ValueError(f"clip box is empty or inverted: {text!r}")
    return min_lon, min_lat, max_lon, max_lat


def resolve_main_rivers(shp_path, entries, half_box_deg=0.15):
    """{system: MAIN_RIV} - the river system each anchor sits on. MAIN_RIV is
    HydroRIVERS' id of the most downstream reach of a river system, shared by
    every reach of it (main stem and tributaries). The anchor resolves to the
    highest-discharge reach within half_box_deg of it, so an anchor a little off
    the river still lands on the main stem rather than a creek. Raises if no
    reach is near an anchor (a wrong coordinate must fail loudly, not silently
    drop a system)."""
    import geopandas as gpd

    resolved = {}
    for e in entries:
        lat, lon = e["anchor_lat"], e["anchor_lon"]
        near = gpd.read_file(
            shp_path,
            columns=["MAIN_RIV", "DIS_AV_CMS"],
            bbox=(lon - half_box_deg, lat - half_box_deg, lon + half_box_deg, lat + half_box_deg),
        )
        if near.empty:
            raise ValueError(f"no HydroRIVERS reach within {half_box_deg} deg of the anchor of {e['system']!r} ({lat}, {lon})")
        resolved[e["system"]] = int(near.loc[near["DIS_AV_CMS"].idxmax(), "MAIN_RIV"])
    return resolved


def filter_whitelisted_rivers(shp_path, entries, main_rivers=None):
    """GeoDataFrame of the LineStrings of every whitelisted system: a reach is
    kept when its MAIN_RIV is a whitelisted system's and its ORD_FLOW is at most
    that system's max_ord_flow (the most permissive one when two entries share a
    system). The loosest entry's threshold is pushed down as a GDAL attribute
    filter, like filter_navigable_rivers, so the global shapefile is never
    materialized at native size. main_rivers: a precomputed {system: MAIN_RIV}
    (resolve_main_rivers is run when None). An entry's `clip` box then drops the
    system's reaches that do not touch it; a system with any unclipped entry stays
    whole, and two clipped entries keep the union of their boxes. Columns: MAIN_RIV,
    ORD_FLOW, geometry (file order)."""
    import geopandas as gpd
    from shapely.geometry import box

    if main_rivers is None:
        main_rivers = resolve_main_rivers(shp_path, entries)
    limit = {}
    clips = {}  # MAIN_RIV -> list of boxes, or None once any entry of the system is unclipped
    for e in entries:
        main = main_rivers[e["system"]]
        limit[main] = max(limit.get(main, 0), e["max_ord_flow"])
        if e.get("clip") is None:
            clips[main] = None
        elif clips.get(main, []) is not None:
            clips.setdefault(main, []).append(box(*e["clip"]))
    gdf = gpd.read_file(shp_path, columns=["MAIN_RIV", "ORD_FLOW"], where=f"ORD_FLOW <= {max(limit.values())}")
    keep = gdf["MAIN_RIV"].map(limit)
    mask = keep.notna() & (gdf["ORD_FLOW"] <= keep)
    for main, boxes in clips.items():
        if boxes is None:
            continue
        touches = gdf.geometry.intersects(boxes[0])
        for other in boxes[1:]:
            touches |= gdf.geometry.intersects(other)
        mask &= ~((gdf["MAIN_RIV"] == main) & ~touches)
    return gdf[mask].reset_index(drop=True)


def build_waterway_geograph(
    shp_path=None,
    filtered_geojson_path=None,
    max_ord_flow=None,
    precision=None,
    pct_to_keep=None,
    use_cache=True,
    selection=None,
    navigable_rivers_path=None,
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
    selection = config.WATERWAY_SELECTION if selection is None else selection
    if selection not in ("whitelist", "discharge"):
        raise ValueError(f"unknown waterway selection {selection!r} (use 'whitelist' or 'discharge')")
    if filtered_geojson_path is None:
        if selection == "whitelist":  # the file name carries the whitelist hash: an edited CSV never reuses a stale cache
            digest = selection_fingerprint(selection, navigable_rivers_path).split(":")[1]
            base = config.WATERWAY_NAVIGABLE_GEOJSON
            filtered_geojson_path = base.with_name(f"{base.stem}_{digest}{base.suffix}")
        else:
            filtered_geojson_path = config.WATERWAY_FILTERED_GEOJSON
    max_ord_flow = config.WATERWAY_MAX_ORD_FLOW if max_ord_flow is None else max_ord_flow
    precision = config.WATERWAY_GEOJSON_PRECISION if precision is None else precision
    pct_to_keep = config.WATERWAY_GEOJSON_PCT_TO_KEEP if pct_to_keep is None else pct_to_keep

    if not (use_cache and filtered_geojson_path.exists()):
        ensure_extracted()
        if selection == "whitelist":
            gdf = filter_whitelisted_rivers(shp_path, load_navigable_rivers(navigable_rivers_path))
        else:
            gdf = filter_navigable_rivers(shp_path, max_ord_flow)
        filtered_geojson_path.parent.mkdir(parents=True, exist_ok=True)
        gdf.to_file(filtered_geojson_path, driver="GeoJSON")

    return GeoGraph.load_from_geojson(
        str(filtered_geojson_path), precision=precision, pct_to_keep=pct_to_keep, silent=True
    )
