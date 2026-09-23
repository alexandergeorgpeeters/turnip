"""Figure: journey of a product - grown in one country, processed in a second,
consumed in a third.

One map with the route the pipeline decides for the two legs, plus three zoom
insets, one per stop, that show the method itself: the role raster, the
representative point computed from it, and the road (or rail) leg to the port.

  * Cultivation point: weighted medoid of the CROP-SPECIFIC CROPGRIDS harvested
    area layer (coffee, cocoa, orange, cotton) in the origin country, with the
    pipeline's sampler, seed and candidate count. The committed `--legs roles`
    run uses ALL crops for cultivation; that point is shown as a small grey dot
    in inset 1.
  * Processing and consumption points are the committed pipeline points in
    data/raw/country_role_points.csv.
  * Routes: the pipeline's own primary routing call on the cached combined
    graph, so the km per leg and mode are exactly what the journey stage
    computes for these points. The path polyline comes from scgraph's
    `coordinate_path`; modes per edge from journey._edge_modes_and_km.

Presets (JOURNEYS): coffee (Brazil -> Italy -> Canada), chocolate (Ivory Coast ->
Belgium -> China), orange_juice (Brazil -> Netherlands -> UAE), cotton (USA ->
Vietnam -> Spain). Add one by adding an entry: countries, crop, projection.

Reuses the tokens and helpers of scripts/plot_role_points_figure.py.
Needs requirements-raster.txt and the cached graph
(data/raw/combined_graph_cache.pkl, built by any journey run).

Usage: python scripts/plot_product_journey_figure.py [--journey NAME | all]
Writes docs/figures/<preset stem>.png (300 dpi) and .svg.
"""

import math
import sys
import textwrap
from pathlib import Path

import numpy as np

SCRIPTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS_DIR.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(SCRIPTS_DIR))

import plot_role_points_figure as base  # noqa: E402  (tokens, ramps, raster helpers)
from transport import airports, config, country_list, country_points, geo, inland_ports, journey, ports, rasters  # noqa: E402

OCEAN = "#f1f4f6"  # faint cool grey so land and sea separate; no role hue

# Route line styles: mode identity is line style + direct labels, never colour
# (the role hues are reserved for the three stops).
MODE_STYLE = {
    "road": {"linestyle": "-", "linewidth": 2.3},
    "sea": {"linestyle": (0, (6, 3)), "linewidth": 2.3},
    "rail": {"linestyle": (0, (1, 2)), "linewidth": 2.3},
    "air": {"linestyle": (0, (6, 2, 1, 2)), "linewidth": 2.3},
    "waterway": {"linestyle": (0, (4, 1, 1, 1)), "linewidth": 2.3},
}

# lat_min, lat_max, lon_min, lon_max of the raster cells drawn on the main map (a country's mainland
# frame; whole-country windows would include e.g. Alaska/Hawaii and cross the antimeridian)
COUNTRY_WINDOWS = {
    "BR": (-34.0, 5.5, -74.5, -34.0),
    "IT": (35.5, 47.5, 6.0, 19.0),
    "CA": (41.5, 84.0, -142.0, -52.0),
    "CI": (4.0, 11.0, -9.0, -2.0),
    "BE": (49.4, 51.6, 2.4, 6.5),
    "CN": (17.5, 54.0, 73.0, 135.5),
    "NL": (50.6, 53.7, 3.2, 7.3),
    "AE": (22.4, 26.2, 51.0, 56.5),
    "US": (24.0, 50.0, -125.0, -66.0),
    "VN": (8.0, 24.0, 102.0, 110.0),
    "ES": (35.8, 44.0, -10.0, 4.5),
}
_LOWERCASE_NAME_WORDS = {"de", "da", "do", "dos", "das", "del", "of", "the"}
_STEP = ("Grown", "Processed", "Consumed")
_ROLES = ("cultivation", "processing", "consumption")


# --- pure helpers (importable without matplotlib; see tests/test_journey_figure_helpers.py) ---

def seam_boxes(lon_0, lat_min=-60.0, lat_max=85.0, gap=0.1):
    """lon/lat boxes that cover the globe except a sliver around the far meridian of a
    world projection centred on lon_0 (lon_0 +/- 180). Cutting the land there keeps a
    polygon that straddles the seam from smearing across the whole map."""
    seam = (lon_0 + 180.0 + 180.0) % 360.0 - 180.0  # the antimeridian of the projection, in [-180, 180)
    return [(seam + gap, lat_min, 180.0, lat_max), (-180.0, lat_min, seam - gap, lat_max)]


# The journeys. main_crs: projection of the main map; land_boxes: lon/lat boxes the country outlines are cut to
# before projecting; layout "right" = insets stacked right of the map (compact routes), "bottom" = insets in a
# row below (world-wide routes); *_labels: (dx, dy, ha) offsets in points from the stop / port marker.
JOURNEYS = {
    "coffee": {
        "title": "Journey of a coffee: grown in Brazil, processed in Italy, consumed in Canada",
        "crop": "coffee", "crop_word": "coffee", "stem": "coffee_journey_br_it_ca",
        "stops": (("BR", "Brazil"), ("IT", "Italy"), ("CA", "Canada")),
        "main_crs": "+proj=laea +lat_0=12 +lon_0=-32 +datum=WGS84 +units=m",
        "land_boxes": [(-150.0, -60.0, 60.0, 85.0)], "simplify_m": 4000, "layout": "right", "map_pad": 0.10,
        "legend_loc": "lower left",
        "stop_labels": {"BR": (-22, -30, "right"), "IT": (14, -30, "left"), "CA": (-22, 22, "right")},
        "port_labels": {"Rio de Janeiro": (12, -14, "left"), "La Spezia": (-12, 6, "right"), "Toronto": (14, -16, "left")},
    },
    "chocolate": {
        "title": "Journey of chocolate: cocoa grown in Ivory Coast, processed in Belgium, consumed in China",
        "crop": "cocoa", "crop_word": "cocoa", "stem": "chocolate_journey_ci_be_cn",
        "stops": (("CI", "Ivory Coast"), ("BE", "Belgium"), ("CN", "China")),
        # Pacific-centred: leg 2 crosses the Arctic and the Bering Strait, i.e. the antimeridian
        "main_crs": "+proj=robin +lon_0=150 +datum=WGS84 +units=m",
        "land_boxes": seam_boxes(150.0), "simplify_m": 15000, "layout": "bottom", "map_pad": 0.06,
        "legend_loc": "lower right", "leg_label_flip": (1, 2),
        "stop_labels": {"CI": (-14, 22, "right"), "BE": (-16, 22, "right"), "CN": (16, -22, "left")},
        "port_labels": {},
    },
    "orange_juice": {
        "title": "Journey of orange juice: oranges grown in Brazil, processed in the Netherlands, consumed in the UAE",
        "crop": "orange", "crop_word": "orange", "stem": "orange_juice_journey_br_nl_ae",
        "stops": (("BR", "Brazil"), ("NL", "the Netherlands"), ("AE", "the UAE")),
        "main_crs": "+proj=laea +lat_0=15 +lon_0=5 +datum=WGS84 +units=m",
        "land_boxes": [(-150.0, -60.0, 100.0, 85.0)], "simplify_m": 4000, "layout": "right", "map_pad": 0.12,
        "legend_loc": "upper left", "leg_label_flip": (2,), "frame_countries": ("BR",),
        "stop_labels": {"BR": (-22, -30, "right"), "NL": (-16, 22, "right"), "AE": (16, 22, "left")},
        "port_labels": {},
    },
    "cotton": {
        "title": "Journey of cotton: grown in the USA, processed in Vietnam, consumed in Spain",
        "crop": "cotton", "crop_word": "cotton", "stem": "cotton_journey_us_vn_es",
        "stops": (("US", "the USA"), ("VN", "Vietnam"), ("ES", "Spain")),
        # Pacific-centred: leg 1 crosses the North Pacific and the antimeridian
        "main_crs": "+proj=robin +lon_0=160 +datum=WGS84 +units=m",
        "land_boxes": seam_boxes(160.0), "simplify_m": 15000, "layout": "bottom", "map_pad": 0.05,
        "legend_loc": "lower left", "frame_countries": ("US",),
        "stop_labels": {"US": (-22, 36, "right"), "VN": (16, -24, "left"), "ES": (18, 28, "left")},
        "port_labels": {"San Diego": (-6, -18, "center"), "Valencia": (12, -16, "left")},
    },
}


def fit_extent(bounds, aspect, pad=0.3):
    """(xmin, xmax, ymin, ymax) that contains bounds = (minx, miny, maxx, maxy),
    padded by `pad` x the larger span on every side and then widened in one
    direction so width / height == aspect, centred on the bounds."""
    minx, miny, maxx, maxy = bounds
    span = max(maxx - minx, maxy - miny, 1.0)
    w, h = (maxx - minx) + 2 * pad * span, (maxy - miny) + 2 * pad * span
    if w / h < aspect:
        w = h * aspect
    else:
        h = w / aspect
    cx, cy = (minx + maxx) / 2, (miny + maxy) / 2
    return cx - w / 2, cx + w / 2, cy - h / 2, cy + h / 2


def mode_segments(edges, node_coords):
    """Contiguous same-mode runs of a path. edges: [(mode, km)] for each consecutive
    node pair, node_coords: [[lat, lon]] for the len(edges)+1 nodes. Returns
    [{"mode", "km", "coords"}]; a "transfer" edge (two connector nodes for one
    physical hub, ~0 km) never starts a segment and just extends the current one."""
    segments = []
    for i, (mode, km) in enumerate(edges):
        a, b = node_coords[i], node_coords[i + 1]
        if mode == "transfer":
            if segments:
                segments[-1]["coords"].append(b)
            continue
        if segments and segments[-1]["mode"] == mode:
            segments[-1]["km"] += km
            segments[-1]["coords"].append(b)
        else:
            segments.append({"mode": mode, "km": km, "coords": [a, b]})
    return segments


def stop_geometry(legs, i):
    """What the zoom inset of stop i shows: {"segments", "ports", "approaches"}. Stop 0 is the
    start of leg 1, stop 1 the end of leg 1 / start of leg 2, stop 2 the end of leg 2. `ports`
    are the nodes where the first/last segment ends in a change of mode (deduplicated)."""
    first, second = legs
    if i == 0:
        segs = [first["segments"][0]]
        ports = [first["segments"][0]["coords"][-1]] if len(first["segments"]) > 1 else []
        approaches = [first["approach_start"]]
    elif i == 1:
        segs = [first["segments"][-1], second["segments"][0]]
        ports = []
        if len(first["segments"]) > 1:
            ports.append(first["segments"][-1]["coords"][0])
        if len(second["segments"]) > 1:
            ports.append(second["segments"][0]["coords"][-1])
        approaches = [first["approach_end"], second["approach_start"]]
    else:
        segs = [second["segments"][-1]]
        ports = [second["segments"][-1]["coords"][0]] if len(second["segments"]) > 1 else []
        approaches = [second["approach_end"]]
    unique, seen = [], set()
    for p in ports:
        key = (round(p[0], 2), round(p[1], 2))
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return {"segments": segs, "ports": unique, "approaches": approaches}


def pretty_port_name(name):
    """'RIO DE JANEIRO' -> 'Rio de Janeiro' (World Port Index names are upper case)."""
    words = name.strip().lower().split()
    return " ".join(w if (i and w in _LOWERCASE_NAME_WORDS) else w.capitalize() for i, w in enumerate(words))


def nearest_port(port_list, lat, lon, max_km=5.0):
    """Display name of the port nearest to (lat, lon), or None if none is within max_km."""
    if not port_list:
        return None
    d = geo.haversine_km_matrix([[lat, lon]], [[p["lat"], p["lon"]] for p in port_list])[0]
    i = int(np.argmin(d))
    return pretty_port_name(port_list[i]["name"]) if d[i] <= max_km else None


def fmt_latlon(lat, lon):
    return f"{abs(lat):.1f}°{'N' if lat >= 0 else 'S'} {abs(lon):.1f}°{'E' if lon >= 0 else 'W'}"


def polyline_midpoint(xy):
    """(point, unit direction) at half the arc length of an (n, 2) polyline."""
    xy = np.asarray(xy, dtype=float)
    seg = np.hypot(*np.diff(xy, axis=0).T)
    target = seg.sum() / 2
    i = int(np.searchsorted(np.cumsum(seg), target))
    i = min(i, len(seg) - 1)
    before = np.cumsum(seg)[i - 1] if i else 0.0
    t = (target - before) / seg[i] if seg[i] else 0.0
    point = xy[i] + t * (xy[i + 1] - xy[i])
    direction = (xy[i + 1] - xy[i]) / (seg[i] or 1.0)
    return point, direction


# --- data ---

def crop_grid(crop):
    """CROPGRIDS harvested area (ha) of one crop on the north-up 0.05 deg grid."""
    import netCDF4

    path = config.EXTRACTED_DIR / "CROPGRIDSv1.08_NC_maps" / f"CROPGRIDSv1.08_{crop}.nc"
    with netCDF4.Dataset(path) as d:
        values = np.ma.filled(d[config.CROPGRIDS_VARIABLE][:], 0).astype("float64")
    return np.flipud(np.where(values > 0, values, 0.0))


def crop_point(country_grid, crop, country_idx):
    """The pipeline's representative point (weighted medoid, same seed convention
    as country_points.compute_role_tables for cultivation) on a crop's layer."""
    cells = np.flatnonzero((country_grid.ravel() == country_idx) & (crop.ravel() > 0))
    if len(cells) < config.POINT_MIN_WEIGHTED_CELLS:
        raise RuntimeError(f"only {len(cells)} cells of this crop in the country; the pipeline would fall back to the centroid")
    rng = np.random.default_rng([config.POINT_SAMPLE_SEED, country_idx, 0])
    sample = country_points.weighted_sample(cells, crop.ravel()[cells], config.POINT_SAMPLE_SIZE, rng)
    best = sample[country_points.medoid_index(sample, np.arange(min(config.POINT_MEDOID_CANDIDATES, len(sample))))]
    return float(best[0]), float(best[1])


def route_leg(combined, mode_ranges, component_of, a, b, hub_type_ranges=(), cost_factors=None):
    """The pipeline's route between two points: numbers from journey.journey_for_pair
    (the primary routing attempt the journey stage makes), geometry from the same
    get_shortest_path call. Raises if the leg is undecidable or needs the road fallback."""
    result = journey.journey_for_pair(
        combined, mode_ranges, component_of, a[0], a[1], b[0], b[1],
        cost_factors=cost_factors, hub_type_ranges=hub_type_ranges,
    )
    if result["undecidable_reason"]:
        raise RuntimeError(f"leg {a} -> {b} is not routable by the primary attempt: {result['undecidable_reason']}")
    found = combined.get_shortest_path(
        origin_node={"latitude": a[0], "longitude": a[1]}, destination_node={"latitude": b[0], "longitude": b[1]},
        output_units="km", algorithm_fn="cached_shortest_path", output_path=True, silent=True,
    )
    path, coordinate_path = found["path"], found["coordinate_path"]
    node_coords = [combined.nodes[i] for i in path]
    # cost_factors/hub_type_ranges must match journey_for_pair's own decomposition
    # above exactly - otherwise the consistency check below compares a segment
    # split computed under one cost regime against a result computed under another.
    segments = mode_segments(
        journey._edge_modes_and_km(combined, path, mode_ranges, cost_factors, hub_type_ranges), node_coords
    )
    for mode in ("road", "rail", "sea", "air", "waterway"):
        km = sum(s["km"] for s in segments if s["mode"] == mode)
        if abs(km - (result[f"{mode}_km"] or 0.0)) > 0.5:
            raise RuntimeError(f"{mode} km from the path ({km:.1f}) does not match the journey ({result[f'{mode}_km']})")
    journey._evict_origin_cache(combined, combined.geokdtree.closest_idx(point=(a[0], a[1])))
    return {
        "result": result,
        "segments": segments,
        # the true endpoints are the first/last coordinate_path entries; the graph path starts/ends at the nearest nodes
        "approach_start": [coordinate_path[0], node_coords[0]],
        "approach_end": [node_coords[-1], coordinate_path[-1]],
    }


# --- drawing ---

def _xy(transformer, coords):
    """[[lat, lon], ...] -> (n, 2) projected array."""
    arr = np.asarray(coords, dtype=float)
    x, y = transformer.transform(arr[:, 1], arr[:, 0])
    return np.column_stack([x, y])


def _draw_line(ax, xy, mode, halo_width=2.6, zorder=8, width_scale=1.0):
    style = dict(MODE_STYLE[mode])
    style["linewidth"] *= width_scale
    if mode != "sea":  # a solid halo under a dashed sea line only leaves white gaps between the dashes
        ax.plot(xy[:, 0], xy[:, 1], color="white", linewidth=style["linewidth"] + halo_width, zorder=zorder, solid_capstyle="round")
    ax.plot(xy[:, 0], xy[:, 1], color=base.INK, zorder=zorder + 1, **style)


def _draw_route(ax, transformer, leg, with_approach=True):
    if with_approach:
        for approach in (leg["approach_start"], leg["approach_end"]):
            _draw_line(ax, _xy(transformer, approach), "road", halo_width=2.0, width_scale=0.55)
    for seg in leg["segments"]:
        _draw_line(ax, _xy(transformer, seg["coords"]), seg["mode"])


def _stop_marker(ax, xy, size=120, zorder=15):
    ax.scatter(*xy, s=size, facecolor=base.INK, edgecolor="white", linewidth=2.0, zorder=zorder)


def _port_marker(ax, xy, zorder=14):
    ax.scatter(*xy, s=58, marker="s", facecolor="white", edgecolor=base.INK, linewidth=1.5, zorder=zorder)


def _land_layer(units, transformer_crs, boxes, simplify_m):
    """Countries clipped to lon/lat boxes and projected (GeoDataFrame)."""
    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import box

    pieces = [units.clip(box(*b)) for b in boxes]
    clipped = pieces[0] if len(pieces) == 1 else gpd.GeoDataFrame(pd.concat(pieces, ignore_index=True), crs=units.crs)
    projected = clipped.to_crs(transformer_crs)
    projected["geometry"] = projected.geometry.simplify(simplify_m, preserve_topology=True)
    return projected


def _draw_raster(ax, grids, country_idx, role, windows, transformer, cmap):
    cells = [base._window_cells(grids, country_idx, role, w, transformer) for w in windows]
    finite = np.concatenate([v[np.isfinite(v)] for _, _, v in cells])
    vmin, vmax = base.log_limits(finite)
    import matplotlib.colors as mcolors

    norm = mcolors.LogNorm(vmin=vmin, vmax=vmax, clip=True)
    for x, y, v in cells:
        ax.pcolormesh(x, y, np.ma.masked_invalid(v), cmap=cmap, norm=norm, rasterized=True, zorder=2, shading="flat")
    return norm


def _colourbar(fig, ax, norm, cmap, label, plt):
    cax = ax.inset_axes([0.14, -0.14, 0.72, 0.045])
    cb = fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=cmap), cax=cax, orientation="horizontal")
    ticks = base.nice_log_ticks(norm.vmin, norm.vmax)
    cb.set_ticks(ticks)
    cb.set_ticklabels([base.format_tick(t) for t in ticks])
    cb.ax.minorticks_off()
    cb.ax.tick_params(labelsize=7.5, length=2, width=0.6, colors=base.INK_SECONDARY, pad=1.5)
    cb.outline.set_edgecolor(base.HAIRLINE)
    cb.outline.set_linewidth(0.6)
    cb.ax.set_xlabel(f"{label}, log scale", fontsize=7.5, color=base.INK_SECONDARY, labelpad=1.5)


def load_context():
    """Everything the presets share: country data, role grids, boundaries and
    ports. Each preset builds its OWN routing graph in render() (see below),
    since different crops now route under different product classes."""
    import geopandas as gpd

    countries = country_list.load_countries()
    codes = [c["alpha_2"] for c in countries]
    port_list = ports.load_ports(countries=countries)
    airport_list = airports.load_airports()
    inland_port_list = inland_ports.load_inland_ports(existing_ports=port_list)
    return {
        "countries": countries, "codes": codes, "by_code": {c["alpha_2"]: c for c in countries},
        "role_points": country_points.load_role_points(), "grids": rasters.build_role_grids(codes),
        "units": gpd.read_file(f"zip://{config.COUNTRY_BOUNDARIES_ZIP}"),
        "port_list": port_list, "airport_list": airport_list, "inland_port_list": inland_port_list,
    }


def render(name, ctx):
    import matplotlib.colors as mcolors
    import matplotlib.patheffects as pe
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    from matplotlib.lines import Line2D
    from pyproj import Transformer

    preset = JOURNEYS[name]
    families = {f.name for f in font_manager.fontManager.ttflist}
    plt.rcParams["font.family"] = "Segoe UI" if "Segoe UI" in families else "DejaVu Sans"
    halo = [pe.withStroke(linewidth=2.6, foreground="white")]

    codes, by_code, role_points, grids, units = ctx["codes"], ctx["by_code"], ctx["role_points"], ctx["grids"], ctx["units"]
    port_list = ctx["port_list"]
    stop_codes = [code for code, _ in preset["stops"]]
    stop_names = dict(preset["stops"])
    idx = {code: codes.index(code) + 1 for code in stop_codes}
    crop = crop_grid(preset["crop"])
    grids_crop = {**grids, "cultivation": crop}  # the crop layer replaces the all-crops grid for the origin country

    # this crop's own product class - config.CROP_PRODUCT_CLASSES.
    # load_or_build_combined_graph reuses the shared, disk-cached real-km
    # graph and only pays for a fast in-memory rescale per class, so doing
    # this per preset (rather than once, shared, in load_context) is cheap.
    class_name = config.CROP_PRODUCT_CLASSES[preset["crop"]]
    cost_factors = config.PRODUCT_CLASSES[class_name]
    combined, mode_ranges, component_of, hub_type_ranges = journey.load_or_build_combined_graph(
        ctx["port_list"], ctx["airport_list"], ctx["inland_port_list"], cost_factors=cost_factors
    )

    # --- the three stops: crop-specific cultivation point, then the committed processing / consumption points ---
    origin, processing, consumption = stop_codes
    stop_ll = {
        origin: crop_point(grids["country"], crop, idx[origin]),
        processing: (role_points[(processing, "processing")]["lat"], role_points[(processing, "processing")]["lon"]),
        consumption: (role_points[(consumption, "consumption")]["lat"], role_points[(consumption, "consumption")]["lon"]),
    }
    all_crops = (role_points[(origin, "cultivation")]["lat"], role_points[(origin, "cultivation")]["lon"])
    ghost_km = float(geo.haversine_km_matrix([stop_ll[origin]], [all_crops])[0, 0])

    # --- the two routed legs, exactly as the journey stage computes them ---
    legs = [
        route_leg(combined, mode_ranges, component_of, stop_ll[origin], stop_ll[processing], hub_type_ranges, cost_factors),
        route_leg(combined, mode_ranges, component_of, stop_ll[processing], stop_ll[consumption], hub_type_ranges, cost_factors),
    ]
    print(f"\n{name}: product class {class_name!r}, cultivation point {fmt_latlon(*stop_ll[origin])} "
          f"({ghost_km:,.0f} km from the all-crops point)")
    for n, leg in enumerate(legs, 1):
        r = leg["result"]
        print(f"  leg {n}: {r['total_km']:,.1f} km  ~{r['total_cost_eur_per_tonne']:,.1f} EUR/t  {r['mode_sequence']}  "
              f"(road {r['road_km']}, sea {r['sea_km']}, rail {r['rail_km']}, air {r['air_km']})")

    # ports = nodes where the route switches mode
    transitions, seen_nodes = [], set()
    for leg in legs:
        for a, b in zip(leg["segments"], leg["segments"][1:]):
            node = a["coords"][-1]
            key = (round(node[0], 2), round(node[1], 2))
            if key not in seen_nodes:
                seen_nodes.add(key)
                transitions.append({"coords": node, "name": nearest_port(port_list, node[0], node[1])})
    print("  port nodes:", [(t["name"], np.round(t["coords"], 2).tolist()) for t in transitions])

    ramps = {role: mcolors.LinearSegmentedColormap.from_list(role, base.derive_ramp(base.ROLE_HUE[role])) for role in base.ROLE_HUE}

    # --- layout: "right" = main map left + insets stacked; "bottom" = main map on top + insets in a row ---
    if preset["layout"] == "right":
        width_in, height_in = 14.0, 9.7
        fig = plt.figure(figsize=(width_in, height_in), facecolor=base.SURFACE)
        gs = fig.add_gridspec(1, 2, width_ratios=[2.2, 1], left=0.02, right=0.985, top=0.855, bottom=0.125, wspace=0.05)
        inner = gs[0, 1].subgridspec(3, 1, hspace=0.72)
        main_spec, inset_specs = gs[0, 0], [inner[i, 0] for i in range(3)]
    else:
        width_in, height_in = 14.0, 11.4
        fig = plt.figure(figsize=(width_in, height_in), facecolor=base.SURFACE)
        gs = fig.add_gridspec(2, 3, height_ratios=[1.0, 0.46], left=0.02, right=0.985, top=0.855, bottom=0.125,
                              wspace=0.09, hspace=0.20)
        main_spec, inset_specs = gs[0, :], [gs[1, i] for i in range(3)]

    def aspect_of(axes):
        pos = axes.get_position()
        return (pos.width * width_in) / (pos.height * height_in)

    # ------------------------------------------------------------------ main map
    main_crs = preset["main_crs"]
    main_tr = Transformer.from_crs("EPSG:4326", main_crs, always_xy=True)
    ax = fig.add_subplot(main_spec)
    ax.set_facecolor(OCEAN)
    for spine in ax.spines.values():
        spine.set_edgecolor(base.HAIRLINE)
        spine.set_linewidth(0.8)
    ax.set_xticks([])
    ax.set_yticks([])

    route_xy = [_xy(main_tr, seg["coords"]) for leg in legs for seg in leg["segments"]]
    centroids = {code: (by_code[code]["lat"], by_code[code]["lon"]) for code in stop_codes}
    frame_pts = []
    for code in preset.get("frame_countries", ()):  # whole countries the frame must not cut through
        lat_a, lat_b, lon_a, lon_b = COUNTRY_WINDOWS[code]
        frame_pts += [(lat_a, lon_a), (lat_a, lon_b), (lat_b, lon_a), (lat_b, lon_b)]
    extra = [_xy(main_tr, frame_pts)] if frame_pts else []
    key_points = np.vstack(route_xy + [_xy(main_tr, list(centroids.values()))] + extra)
    bounds = (key_points[:, 0].min(), key_points[:, 1].min(), key_points[:, 0].max(), key_points[:, 1].max())
    xmin, xmax, ymin, ymax = fit_extent(bounds, aspect_of(ax), pad=preset["map_pad"])
    ax.set_xlim(xmin, xmax)
    ax.set_ylim(ymin, ymax)
    ax.set_aspect("equal", adjustable="box")

    land = _land_layer(units, main_crs, preset["land_boxes"], simplify_m=preset["simplify_m"])
    land.plot(ax=ax, facecolor=base.LAND, edgecolor=base.HAIRLINE, linewidth=0.4, zorder=1)
    norms = {}
    for code, role in zip(stop_codes, _ROLES):
        g = grids_crop if role == "cultivation" else grids
        norms[code] = _draw_raster(ax, g, idx[code], role, [COUNTRY_WINDOWS[code]], main_tr, ramps[role])
    land[land["ISO_A2_EH"].isin(stop_codes)].plot(ax=ax, facecolor="none", edgecolor=base.INK_MUTED, linewidth=0.5, zorder=3)

    # centroid rings with a thin connector to each point: the centroid-to-point idea, at map scale
    for code in stop_codes:
        c_xy = _xy(main_tr, [centroids[code]])[0]
        p_xy = _xy(main_tr, [stop_ll[code]])[0]
        ax.plot([c_xy[0], p_xy[0]], [c_xy[1], p_xy[1]], color="white", linewidth=3.0, zorder=9)
        ax.plot([c_xy[0], p_xy[0]], [c_xy[1], p_xy[1]], color=base.INK_SECONDARY, linewidth=1.1, linestyle=(0, (3, 2)), zorder=10)
        ax.scatter(*c_xy, s=80, facecolor="none", edgecolor="white", linewidth=3.4, zorder=11)
        ax.scatter(*c_xy, s=80, facecolor="none", edgecolor=base.INK, linewidth=1.5, zorder=12)

    for leg in legs:
        _draw_route(ax, main_tr, leg)
    for t in transitions:
        _port_marker(ax, _xy(main_tr, [t["coords"]])[0])
    for code in stop_codes:
        _stop_marker(ax, _xy(main_tr, [stop_ll[code]])[0])

    # labels: stops (numbered), ports, leg totals
    for n, code in enumerate(stop_codes):
        dx, dy, ha = preset["stop_labels"].get(code, (14, 22, "left"))
        lat, lon = stop_ll[code]
        ax.annotate(f"{n + 1} · {_STEP[n]}\n{fmt_latlon(lat, lon)}", xy=_xy(main_tr, [stop_ll[code]])[0], xytext=(dx, dy),
                    textcoords="offset points", ha=ha, va="center", fontsize=9.5, weight="bold", color=base.INK,
                    linespacing=1.15, path_effects=halo, zorder=20,
                    arrowprops=dict(arrowstyle="-", color=base.INK_MUTED, linewidth=0.8, shrinkA=0, shrinkB=6))
    for t in transitions:
        if not t["name"]:
            continue
        dx, dy, ha = preset["port_labels"].get(t["name"], (10, 8, "left"))
        ax.annotate(t["name"], xy=_xy(main_tr, [t["coords"]])[0], xytext=(dx, dy), textcoords="offset points", ha=ha,
                    va="center", fontsize=8.5, color=base.INK_SECONDARY, path_effects=halo, zorder=20)
    for n, leg in enumerate(legs, 1):
        r = leg["result"]
        sea = max((s for s in leg["segments"] if s["mode"] == "sea"), key=lambda s: s["km"], default=None)
        anchor_seg = sea or max(leg["segments"], key=lambda s: s["km"])
        mid, direction = polyline_midpoint(_xy(main_tr, anchor_seg["coords"]))
        normal = np.array([-direction[1], direction[0]])
        if normal[1] < 0:
            normal = -normal
        detail = " · ".join(f"{m} {r[f'{m}_km']:,.0f}" for m in ("sea", "rail", "road", "air") if r[f"{m}_km"]) + " km"
        if n in preset.get("leg_label_flip", ()):
            normal = -normal
        align = "right" if normal[0] < -0.3 else "left" if normal[0] > 0.3 else "center"
        ax.annotate(f"Leg {n}  {r['total_km']:,.0f} km (≈{r['total_cost_eur_per_tonne']:,.0f} EUR/t)\n{detail}",
                    xy=mid, xytext=(normal[0] * 22, normal[1] * 22),
                    textcoords="offset points", ha=align, va="center", fontsize=9.5, color=base.INK, linespacing=1.3,
                    weight="bold", path_effects=halo, zorder=20)

    used_modes = [m for m in ("road", "rail", "sea", "air") if any(s["mode"] == m for leg in legs for s in leg["segments"])]
    handles = [Line2D([], [], color=base.INK, label=m, **MODE_STYLE[m]) for m in used_modes]
    handles += [
        Line2D([], [], marker="o", markersize=8, markerfacecolor=base.INK, markeredgecolor="white", markeredgewidth=1.5,
               linestyle="none", label="raster point (weighted medoid)"),
        Line2D([], [], marker="o", markersize=8, markerfacecolor="none", markeredgecolor=base.INK, markeredgewidth=1.5,
               linestyle="none", label="country centroid"),
        Line2D([], [], marker="s", markersize=7, markerfacecolor="white", markeredgecolor=base.INK, markeredgewidth=1.3,
               linestyle="none", label="port node"),
    ]
    legend = ax.legend(handles=handles, loc=preset["legend_loc"], fontsize=8.5, frameon=True, framealpha=0.95, borderpad=0.8,
                       handlelength=2.6, labelspacing=0.5)
    legend.get_frame().set_edgecolor(base.HAIRLINE)
    legend.get_frame().set_facecolor(base.SURFACE)
    for text in legend.get_texts():
        text.set_color(base.INK_SECONDARY)

    # ------------------------------------------------------------------ insets (one per stop)
    for i, (code, role) in enumerate(zip(stop_codes, _ROLES)):
        geom = stop_geometry(legs, i)
        iax = fig.add_subplot(inset_specs[i])
        iax.set_facecolor(OCEAN)
        for spine in iax.spines.values():
            spine.set_edgecolor(base.HAIRLINE)
            spine.set_linewidth(0.8)
        iax.set_xticks([])
        iax.set_yticks([])

        ghost = [all_crops] if i == 0 else []
        pts_ll = [c for s in geom["segments"] for c in s["coords"]] + [stop_ll[code]] + ghost + [c for a in geom["approaches"] for c in a]
        lat0, lon0 = float(np.mean([p[0] for p in pts_ll])), float(np.mean([p[1] for p in pts_ll]))
        crs = f"+proj=laea +lat_0={lat0} +lon_0={lon0} +datum=WGS84 +units=m"
        tr = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        inv = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
        pxy = _xy(tr, pts_ll)
        ext = fit_extent((pxy[:, 0].min(), pxy[:, 1].min(), pxy[:, 0].max(), pxy[:, 1].max()), aspect_of(iax), pad=0.32)
        iax.set_xlim(ext[0], ext[1])
        iax.set_ylim(ext[2], ext[3])
        iax.set_aspect("equal", adjustable="box")

        corners = [(ext[0], ext[2]), (ext[1], ext[2]), (ext[0], ext[3]), (ext[1], ext[3]), ((ext[0] + ext[1]) / 2, ext[2]), ((ext[0] + ext[1]) / 2, ext[3])]
        lonlat = np.array([inv.transform(x, y) for x, y in corners])
        lon_min, lon_max = lonlat[:, 0].min() - 0.1, lonlat[:, 0].max() + 0.1
        lat_min, lat_max = lonlat[:, 1].min() - 0.1, lonlat[:, 1].max() + 0.1
        local_land = _land_layer(units, crs, [(lon_min, lat_min, lon_max, lat_max)], simplify_m=300)
        local_land.plot(ax=iax, facecolor=base.LAND, edgecolor=base.HAIRLINE, linewidth=0.5, zorder=1)
        g = grids_crop if role == "cultivation" else grids
        norm = _draw_raster(iax, g, idx[code], role, [(lat_min, lat_max, lon_min, lon_max)], tr, ramps[role])
        local_land[local_land["ISO_A2_EH"] == code].plot(ax=iax, facecolor="none", edgecolor=base.INK_MUTED, linewidth=0.6, zorder=3)

        for a in geom["approaches"]:
            _draw_line(iax, _xy(tr, a), "road", halo_width=2.0, width_scale=0.55)
        for seg in geom["segments"]:
            _draw_line(iax, _xy(tr, seg["coords"]), seg["mode"])
        for node in geom["ports"]:
            pxy_t = _xy(tr, [node])[0]
            _port_marker(iax, pxy_t)
            port_name = nearest_port(port_list, node[0], node[1])
            if port_name:
                iax.annotate(port_name, xy=pxy_t, xytext=(9, -11), textcoords="offset points", ha="left", va="top",
                             fontsize=8.5, color=base.INK_SECONDARY, path_effects=halo, zorder=20)
        stop_xy = _xy(tr, [stop_ll[code]])[0]
        _stop_marker(iax, stop_xy, size=100)
        # keep the stop label and the all-crops label on opposite sides of the stop, so they never collide
        ghost_above = bool(ghost) and _xy(tr, [ghost[0]])[0][1] > stop_xy[1]
        iax.annotate(fmt_latlon(*stop_ll[code]), xy=stop_xy, xytext=(9, -10 if ghost_above else 9), textcoords="offset points",
                     ha="left", va="top" if ghost_above else "bottom", fontsize=8.5, weight="bold", color=base.INK,
                     path_effects=halo, zorder=20)
        for lat_e, lon_e in ghost:
            exy = _xy(tr, [(lat_e, lon_e)])[0]
            iax.scatter(*exy, s=34, facecolor=base.INK_SECONDARY, edgecolor="white", linewidth=1.2, zorder=14)
            iax.annotate("all-crops point\n(pipeline today)", xy=exy, xytext=(8, 8 if ghost_above else -8),
                         textcoords="offset points", ha="left", va="bottom" if ghost_above else "top", fontsize=7.5,
                         color=base.INK_SECONDARY, path_effects=halo, zorder=20)

        dataset = {"cultivation": f"CROPGRIDS {preset['crop_word']} harvested area, 2020",
                   "processing": "Non-residential built-up surface, 2022", "consumption": "Population density, 2020"}[role]
        colourbar_label = {"cultivation": f"{preset['crop_word']} harvested, % of land",
                           "processing": "non-residential built up, % of land", "consumption": "people per km²"}[role]
        iax.annotate(f"{i + 1} · {_STEP[i]} in {stop_names[code]}", (0, 1), xycoords="axes fraction", xytext=(0, 16),
                     textcoords="offset points", ha="left", va="bottom", fontsize=11.5, weight="bold", color=base.INK)
        iax.annotate(dataset, (0, 1), xycoords="axes fraction", xytext=(0, 4), textcoords="offset points", ha="left",
                     va="bottom", fontsize=8.5, color=base.INK_MUTED)
        _colourbar(fig, iax, norm, ramps[role], colourbar_label, plt)

    # ------------------------------------------------------------------ text
    total = sum(leg["result"]["total_km"] for leg in legs)
    total_cost = sum(leg["result"]["total_cost_eur_per_tonne"] for leg in legs)
    fig.text(0.012, 0.978, preset["title"], fontsize=17, weight="bold", color=base.INK, ha="left", va="top")
    fig.text(0.012, 0.935, f"{legs[0]['result']['total_km']:,.0f} km + {legs[1]['result']['total_km']:,.0f} km = {total:,.0f} km "
             f"(≈ {total_cost:,.0f} EUR/tonne, product class “{class_name}”). Each leg is the cheapest-cost route "
             f"the pipeline finds between two raster points - mode breakdown per leg on the map.",
             fontsize=10.5, color=base.INK_SECONDARY, ha="left", va="top")
    fig.text(0.012, 0.898, "Points are weighted medoids of 3,000 raster-weighted draws (0.05° grid); "
             "rings mark the old country centroids.", fontsize=9.5, color=base.INK_SECONDARY, ha="left", va="top")
    first_port = next((t["name"] for t in transitions if t["name"]), None)
    notes = [f"Cultivation point: CROPGRIDS v1.08 {preset['crop_word']} layer (the committed --legs roles run uses all crops; "
             "grey dot in inset 1). Processing and consumption points are the committed pipeline points. "
             f"Routes come from the graph search under generalized cost (EUR/tonne: money + time-value-of-money, "
             f"see generalized_cost_methodology.md), routed as {class_name} for this crop (config.CROP_PRODUCT_CLASSES)"
             + (f", which is why the first port is {first_port}." if first_port else ".")]
    for n, leg in enumerate(legs, 1):
        if any(s["mode"] == "sea" and max(c[0] for c in s["coords"]) > 70 for s in leg["segments"]):
            notes.append(f"Leg {n} follows the Northern Sea Route across the Arctic: the sea network has no ice or seasonal restrictions.")
            break
    note_lines = textwrap.wrap(" ".join(notes), 235)
    for k, line in enumerate(note_lines):
        fig.text(0.012, 0.030 + 0.016 * (len(note_lines) - 1 - k), line, fontsize=7.2, color=base.INK_MUTED, ha="left", va="bottom")
    fig.text(0.012, 0.010, "Sources: CROPGRIDS v1.08 (Tang et al. 2024, CC BY 4.0); EMC-BUILT-S non-residential R2025A (epoch 2022) and GHS-POP R2023A "
             "(epoch 2020), European Commission JRC; Natural Earth map units; road, rail and sea networks from scgraph (OSM, marnet); "
             "World Port Index.", fontsize=7.2, color=base.INK_MUTED, ha="left", va="bottom")

    base.FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(base.FIG_DIR / f"{preset['stem']}.png", dpi=300, facecolor=base.SURFACE)
    fig.savefig(base.FIG_DIR / f"{preset['stem']}.svg", dpi=200, facecolor=base.SURFACE)
    plt.close(fig)
    print(f"  wrote {base.FIG_DIR / (preset['stem'] + '.png')} and .svg")


def main(names):
    ctx = load_context()
    for name in names:
        render(name, ctx)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Figure: journey of a product, three stops, raster points and routed legs")
    parser.add_argument("--journey", choices=sorted(JOURNEYS) + ["all"], default="coffee")
    args = parser.parse_args()
    main(sorted(JOURNEYS) if args.journey == "all" else [args.journey])
