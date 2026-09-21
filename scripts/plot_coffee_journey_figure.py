"""Figure: journey of a coffee - grown in Brazil, processed in Italy, consumed in Canada.

One Atlantic map with the route the pipeline decides for the two legs
(Brazil -> Italy, Italy -> Canada), plus three zoom insets, one per stop, that
show the method itself: the role raster, the representative point computed from
it, and the road leg to the port.

  * Cultivation point: weighted medoid of the CROPGRIDS COFFEE harvested-area
    layer in Brazil (same sampler, seed and candidate count as the pipeline).
    The committed `--legs roles` run uses ALL crops for cultivation, whose
    Brazil point sits ~550 km away in soy and corn country; it is shown as a
    small grey dot in inset 1.
  * Processing (Italy) and consumption (Canada) points are the committed
    pipeline points in data/raw/country_role_points.csv.
  * Routes: the pipeline's own primary routing call on the cached combined
    graph, so the km per leg and mode are exactly what the journey stage
    computes for these two points. The path polyline comes from scgraph's
    `coordinate_path`; modes per edge from journey._edge_modes_and_km.

Reuses the tokens and helpers of scripts/plot_role_points_figure.py.
Needs requirements-raster.txt and the cached graph
(data/raw/combined_graph_cache.pkl, built by any journey run).

Usage: python scripts/plot_coffee_journey_figure.py
Writes docs/figures/coffee_journey_br_it_ca.png (300 dpi) and .svg.
"""

import math
import sys
from pathlib import Path

import numpy as np

SCRIPTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS_DIR.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(SCRIPTS_DIR))

import plot_role_points_figure as base  # noqa: E402  (tokens, ramps, raster helpers)
from transport import airports, config, country_list, country_points, geo, journey, ports, rasters  # noqa: E402

FIG_STEM = "coffee_journey_br_it_ca"
OCEAN = "#f1f4f6"  # faint cool grey so land and sea separate; no role hue

MAIN_CRS = "+proj=laea +lat_0=12 +lon_0=-32 +datum=WGS84 +units=m"
CLIP_BOX_MAIN = (-150.0, -60.0, 60.0, 85.0)  # lon/lat box the country outlines are cut to before projecting

# Route line styles: mode identity is line style + direct labels, never colour
# (the role hues are reserved for the three stops).
MODE_STYLE = {
    "road": {"linestyle": "-", "linewidth": 2.3},
    "sea": {"linestyle": (0, (6, 3)), "linewidth": 2.3},
    "rail": {"linestyle": (0, (1, 2)), "linewidth": 2.3},
    "air": {"linestyle": (0, (6, 2, 1, 2)), "linewidth": 2.3},
}

# The three stops: (country, role, numbered title, raster label for the colourbar, dataset line)
STOPS = [
    ("BR", "cultivation", "1 · Grown in Brazil", "coffee harvested, % of land", "CROPGRIDS coffee harvested area, 2020"),
    ("IT", "processing", "2 · Processed in Italy", "non-residential built up, % of land", "Non-residential built-up surface, 2022"),
    ("CA", "consumption", "3 · Consumed in Canada", "people per km²", "Population density, 2020"),
]
STOP_WINDOWS = {  # lat_min, lat_max, lon_min, lon_max of the raster cells drawn on the main map
    "BR": (-34.0, 5.5, -74.5, -34.0),
    "IT": (35.5, 47.5, 6.0, 19.0),
    "CA": (41.5, 84.0, -142.0, -52.0),
}
_LOWERCASE_NAME_WORDS = {"de", "da", "do", "dos", "das", "del", "of", "the"}


# --- pure helpers (importable without matplotlib; see tests/test_coffee_figure_helpers.py) ---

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

def coffee_grid():
    """CROPGRIDS coffee harvested area (ha) on the north-up 0.05 deg grid."""
    import netCDF4

    path = config.EXTRACTED_DIR / "CROPGRIDSv1.08_NC_maps" / "CROPGRIDSv1.08_coffee.nc"
    with netCDF4.Dataset(path) as d:
        values = np.ma.filled(d[config.CROPGRIDS_VARIABLE][:], 0).astype("float64")
    return np.flipud(np.where(values > 0, values, 0.0))


def coffee_point(country_grid, coffee, country_idx):
    """The pipeline's representative point (weighted medoid, same seed convention
    as country_points.compute_role_tables for cultivation) on the coffee layer."""
    cells = np.flatnonzero((country_grid.ravel() == country_idx) & (coffee.ravel() > 0))
    rng = np.random.default_rng([config.POINT_SAMPLE_SEED, country_idx, 0])
    sample = country_points.weighted_sample(cells, coffee.ravel()[cells], config.POINT_SAMPLE_SIZE, rng)
    best = sample[country_points.medoid_index(sample, np.arange(min(config.POINT_MEDOID_CANDIDATES, len(sample))))]
    return float(best[0]), float(best[1])


def route_leg(combined, mode_ranges, component_of, a, b):
    """The pipeline's route between two points: numbers from journey.journey_for_pair
    (the primary routing attempt the journey stage makes), geometry from the same
    get_shortest_path call. Raises if the leg is undecidable or needs the road fallback."""
    result = journey.journey_for_pair(combined, mode_ranges, component_of, a[0], a[1], b[0], b[1])
    if result["undecidable_reason"]:
        raise RuntimeError(f"leg {a} -> {b} is not routable by the primary attempt: {result['undecidable_reason']}")
    found = combined.get_shortest_path(
        origin_node={"latitude": a[0], "longitude": a[1]}, destination_node={"latitude": b[0], "longitude": b[1]},
        output_units="km", algorithm_fn="cached_shortest_path", output_path=True, silent=True,
    )
    path, coordinate_path = found["path"], found["coordinate_path"]
    node_coords = [combined.nodes[i] for i in path]
    segments = mode_segments(journey._edge_modes_and_km(combined, path, mode_ranges), node_coords)
    for mode in ("road", "rail", "sea", "air"):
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


def _land_layer(units, transformer_crs, box_lonlat, simplify_m):
    """Countries clipped to a lon/lat box and projected (GeoDataFrame)."""
    from shapely.geometry import box

    clipped = units.clip(box(*box_lonlat))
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


def main():
    import geopandas as gpd
    import matplotlib.colors as mcolors
    import matplotlib.patheffects as pe
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    from matplotlib.lines import Line2D
    from pyproj import Transformer

    families = {f.name for f in font_manager.fontManager.ttflist}
    plt.rcParams["font.family"] = "Segoe UI" if "Segoe UI" in families else "DejaVu Sans"
    halo = [pe.withStroke(linewidth=2.6, foreground="white")]

    countries = country_list.load_countries()
    codes = [c["alpha_2"] for c in countries]
    by_code = {c["alpha_2"]: c for c in countries}
    role_points = country_points.load_role_points()
    grids = rasters.build_role_grids(codes)
    coffee = coffee_grid()
    grids_coffee = {**grids, "cultivation": coffee}  # the coffee layer replaces the all-crops grid for Brazil
    idx = {code: codes.index(code) + 1 for code in ("BR", "IT", "CA")}

    # --- the three stops ---
    stop_ll = {
        "BR": coffee_point(grids["country"], coffee, idx["BR"]),
        "IT": (role_points[("IT", "processing")]["lat"], role_points[("IT", "processing")]["lon"]),
        "CA": (role_points[("CA", "consumption")]["lat"], role_points[("CA", "consumption")]["lon"]),
    }
    all_crops_br = (role_points[("BR", "cultivation")]["lat"], role_points[("BR", "cultivation")]["lon"])

    # --- the two routed legs, exactly as the journey stage computes them ---
    port_list = ports.load_ports(countries=countries)
    combined, mode_ranges, component_of = journey.load_or_build_combined_graph(port_list, airports.load_airports())
    legs = [
        route_leg(combined, mode_ranges, component_of, stop_ll["BR"], stop_ll["IT"]),
        route_leg(combined, mode_ranges, component_of, stop_ll["IT"], stop_ll["CA"]),
    ]
    for n, leg in enumerate(legs, 1):
        r = leg["result"]
        print(f"leg {n}: {r['total_km']:,.1f} km  {r['mode_sequence']}  (road {r['road_km']}, sea {r['sea_km']}, rail {r['rail_km']}, air {r['air_km']})")

    # ports = nodes where the route switches between road and sea
    transitions = []
    for leg in legs:
        for a, b in zip(leg["segments"], leg["segments"][1:]):
            node = a["coords"][-1]
            transitions.append({"coords": node, "name": nearest_port(port_list, node[0], node[1])})
    print("port nodes:", [(t["name"], np.round(t["coords"], 2).tolist()) for t in transitions])

    ramps = {role: mcolors.LinearSegmentedColormap.from_list(role, base.derive_ramp(base.ROLE_HUE[role])) for role in base.ROLE_HUE}
    units = gpd.read_file(f"zip://{config.COUNTRY_BOUNDARIES_ZIP}")

    # --- layout: main map left, three stacked insets right ---
    width_in, height_in = 14.0, 9.7
    fig = plt.figure(figsize=(width_in, height_in), facecolor=base.SURFACE)
    gs = fig.add_gridspec(1, 2, width_ratios=[2.2, 1], left=0.02, right=0.985, top=0.855, bottom=0.125, wspace=0.05)
    inner = gs[0, 1].subgridspec(3, 1, hspace=0.72)

    def aspect_of(ax):
        pos = ax.get_position()
        return (pos.width * width_in) / (pos.height * height_in)

    # ------------------------------------------------------------------ main map
    main_tr = Transformer.from_crs("EPSG:4326", MAIN_CRS, always_xy=True)
    ax = fig.add_subplot(gs[0, 0])
    ax.set_facecolor(OCEAN)
    for spine in ax.spines.values():
        spine.set_edgecolor(base.HAIRLINE)
        spine.set_linewidth(0.8)
    ax.set_xticks([])
    ax.set_yticks([])

    route_xy = [_xy(main_tr, seg["coords"]) for leg in legs for seg in leg["segments"]]
    centroids = {code: (by_code[code]["lat"], by_code[code]["lon"]) for code in idx}
    key_points = np.vstack(route_xy + [_xy(main_tr, list(centroids.values()))])
    bounds = (key_points[:, 0].min(), key_points[:, 1].min(), key_points[:, 0].max(), key_points[:, 1].max())
    xmin, xmax, ymin, ymax = fit_extent(bounds, aspect_of(ax), pad=0.10)
    ax.set_xlim(xmin, xmax)
    ax.set_ylim(ymin, ymax)
    ax.set_aspect("equal", adjustable="box")

    land = _land_layer(units, MAIN_CRS, CLIP_BOX_MAIN, simplify_m=4000)
    land.plot(ax=ax, facecolor=base.LAND, edgecolor=base.HAIRLINE, linewidth=0.4, zorder=1)
    norms = {}
    for code, role, *_ in STOPS:
        g = grids_coffee if code == "BR" else grids
        norms[code] = _draw_raster(ax, g, idx[code], role, [STOP_WINDOWS[code]], main_tr, ramps[role])
    focal = land[land["ISO_A2_EH"].isin(list(idx))]
    focal.plot(ax=ax, facecolor="none", edgecolor=base.INK_MUTED, linewidth=0.5, zorder=3)

    # centroid rings with a thin connector to each point: the centroid-to-point idea, at map scale
    for code, role, *_ in STOPS:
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
    for code, *_ in STOPS:
        _stop_marker(ax, _xy(main_tr, [stop_ll[code]])[0])

    # labels: stops (numbered), ports, leg totals
    stop_label_offset = {"BR": (-22, -30, "right"), "IT": (14, -30, "left"), "CA": (-22, 22, "right")}
    for code, role, title, _, _ in STOPS:
        dx, dy, ha = stop_label_offset[code]
        lat, lon = stop_ll[code]
        ax.annotate(f"{title.split(' in ')[0]}\n{fmt_latlon(lat, lon)}", xy=_xy(main_tr, [stop_ll[code]])[0], xytext=(dx, dy),
                    textcoords="offset points", ha=ha, va="center", fontsize=9.5, weight="bold", color=base.INK,
                    linespacing=1.15, path_effects=halo, zorder=20,
                    arrowprops=dict(arrowstyle="-", color=base.INK_MUTED, linewidth=0.8, shrinkA=0, shrinkB=6))
    port_label_offset = [(10, -14, "left"), (-10, 8, "right"), (12, -16, "left")]  # in route order: Rio, La Spezia (leg 1 end), La Spezia/Toronto...
    seen = set()
    for t in transitions:
        key = (round(t["coords"][0], 2), round(t["coords"][1], 2))
        if key in seen or not t["name"]:
            continue
        seen.add(key)
        dx, dy, ha = {"Rio de Janeiro": (12, -14, "left"), "La Spezia": (-12, 6, "right"), "Toronto": (14, -16, "left")}.get(t["name"], (10, 8, "left"))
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
        detail = " · ".join(f"{m} {r[f'{m}_km']:,.0f} km" for m in ("sea", "road", "rail", "air") if r[f"{m}_km"])
        align = "right" if normal[0] < -0.3 else "left" if normal[0] > 0.3 else "center"
        ax.annotate(f"Leg {n}  {r['total_km']:,.0f} km\n{detail}", xy=mid, xytext=(normal[0] * 22, normal[1] * 22),
                    textcoords="offset points", ha=align, va="center", fontsize=9.5, color=base.INK, linespacing=1.3,
                    weight="bold", path_effects=halo, zorder=20)

    used_modes = [m for m in ("road", "sea", "rail", "air") if any(s["mode"] == m for leg in legs for s in leg["segments"])]
    handles = [Line2D([], [], color=base.INK, label=m, **MODE_STYLE[m]) for m in used_modes]
    handles += [
        Line2D([], [], marker="o", markersize=8, markerfacecolor=base.INK, markeredgecolor="white", markeredgewidth=1.5,
               linestyle="none", label="raster point (weighted medoid)"),
        Line2D([], [], marker="o", markersize=8, markerfacecolor="none", markeredgecolor=base.INK, markeredgewidth=1.5,
               linestyle="none", label="country centroid"),
        Line2D([], [], marker="s", markersize=7, markerfacecolor="white", markeredgecolor=base.INK, markeredgewidth=1.3,
               linestyle="none", label="port node"),
    ]
    legend = ax.legend(handles=handles, loc="lower left", fontsize=8.5, frameon=True, framealpha=0.95, borderpad=0.8,
                       handlelength=2.6, labelspacing=0.5)
    legend.get_frame().set_edgecolor(base.HAIRLINE)
    legend.get_frame().set_facecolor(base.SURFACE)
    for text in legend.get_texts():
        text.set_color(base.INK_SECONDARY)

    # ------------------------------------------------------------------ insets
    # extents come from the road geometry of each stop; leg index / segment index of that road
    inset_specs = {
        "BR": {"legs_segments": [(0, 0)], "extra": [all_crops_br], "ports": [t for t in transitions[:1]]},
        "IT": {"legs_segments": [(0, -1)], "extra": [], "ports": [transitions[1]] if len(transitions) > 1 else []},
        "CA": {"legs_segments": [(1, -1)], "extra": [], "ports": [transitions[-1]]},
    }
    for i, (code, role, title, colourbar_label, dataset) in enumerate(STOPS):
        spec = inset_specs[code]
        iax = fig.add_subplot(inner[i, 0])
        iax.set_facecolor(OCEAN)
        for spine in iax.spines.values():
            spine.set_edgecolor(base.HAIRLINE)
            spine.set_linewidth(0.8)
        iax.set_xticks([])
        iax.set_yticks([])

        road_coords = [c for (li, si) in spec["legs_segments"] for c in legs[li]["segments"][si]["coords"]]
        approach = [legs[0]["approach_end"]] if code == "IT" else [legs[1]["approach_end"]] if code == "CA" else [legs[0]["approach_start"]]
        pts_ll = road_coords + [stop_ll[code]] + spec["extra"] + [c for a in approach for c in a]
        lat0 = float(np.mean([p[0] for p in pts_ll]))
        lon0 = float(np.mean([p[1] for p in pts_ll]))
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
        lon_min, lon_max, lat_min, lat_max = lonlat[:, 0].min() - 0.1, lonlat[:, 0].max() + 0.1, lonlat[:, 1].min() - 0.1, lonlat[:, 1].max() + 0.1
        local_land = _land_layer(units, crs, (lon_min, lat_min, lon_max, lat_max), simplify_m=300)
        local_land.plot(ax=iax, facecolor=base.LAND, edgecolor=base.HAIRLINE, linewidth=0.5, zorder=1)
        g = grids_coffee if code == "BR" else grids
        norm = _draw_raster(iax, g, idx[code], role, [(lat_min, lat_max, lon_min, lon_max)], tr, ramps[role])
        local_land[local_land["ISO_A2_EH"] == code].plot(ax=iax, facecolor="none", edgecolor=base.INK_MUTED, linewidth=0.6, zorder=3)

        for (li, si) in spec["legs_segments"]:
            _draw_line(iax, _xy(tr, legs[li]["segments"][si]["coords"]), "road")
        for a in approach:
            _draw_line(iax, _xy(tr, a), "road", halo_width=2.0, width_scale=0.55)
        for t in spec["ports"]:
            pxy_t = _xy(tr, [t["coords"]])[0]
            _port_marker(iax, pxy_t)
            if t["name"]:
                iax.annotate(t["name"], xy=pxy_t, xytext=(9, -11), textcoords="offset points", ha="left", va="top",
                             fontsize=8.5, color=base.INK_SECONDARY, path_effects=halo, zorder=20)
        stop_xy = _xy(tr, [stop_ll[code]])[0]
        _stop_marker(iax, stop_xy, size=100)
        iax.annotate(fmt_latlon(*stop_ll[code]), xy=stop_xy, xytext=(9, 9), textcoords="offset points", ha="left",
                     va="bottom", fontsize=8.5, weight="bold", color=base.INK, path_effects=halo, zorder=20)
        for lat_e, lon_e in spec["extra"]:
            exy = _xy(tr, [(lat_e, lon_e)])[0]
            iax.scatter(*exy, s=34, facecolor=base.INK_SECONDARY, edgecolor="white", linewidth=1.2, zorder=14)
            iax.annotate("all-crops point\n(pipeline today)", xy=exy, xytext=(8, -8), textcoords="offset points", ha="left",
                         va="top", fontsize=7.5, color=base.INK_SECONDARY, path_effects=halo, zorder=20)

        iax.annotate(title, (0, 1), xycoords="axes fraction", xytext=(0, 16), textcoords="offset points", ha="left",
                     va="bottom", fontsize=11.5, weight="bold", color=base.INK)
        iax.annotate(dataset, (0, 1), xycoords="axes fraction", xytext=(0, 4), textcoords="offset points", ha="left",
                     va="bottom", fontsize=8.5, color=base.INK_MUTED)
        _colourbar(fig, iax, norm, ramps[role], colourbar_label, plt)

    # ------------------------------------------------------------------ text
    total = sum(leg["result"]["total_km"] for leg in legs)
    sequences = [leg["result"]["mode_sequence"].replace(",", ", ") for leg in legs]
    how = f"both legs {sequences[0]}" if sequences[0] == sequences[1] else f"leg 1 {sequences[0]}; leg 2 {sequences[1]}"
    fig.text(0.012, 0.978, "Journey of a coffee: grown in Brazil, processed in Italy, consumed in Canada", fontsize=17,
             weight="bold", color=base.INK, ha="left", va="top")
    fig.text(0.012, 0.935, f"{legs[0]['result']['total_km']:,.0f} km + {legs[1]['result']['total_km']:,.0f} km = {total:,.0f} km. "
             f"Each leg is the cheapest-cost route the pipeline finds between two raster points ({how}).",
             fontsize=10.5, color=base.INK_SECONDARY, ha="left", va="top")
    first_port = next((t["name"] for t in transitions if t["name"]), "the port")
    fig.text(0.012, 0.898, "Points are weighted medoids of 3,000 raster-weighted draws (0.05° grid); "
             "rings mark the old country centroids.", fontsize=9.5, color=base.INK_SECONDARY, ha="left", va="top")
    fig.text(0.012, 0.030, "Cultivation point: CROPGRIDS v1.08 coffee layer (the committed --legs roles run uses all crops; grey dot in inset 1). "
             "Processing and consumption points are the committed pipeline points. Routes come from the graph search with untuned "
             f"cost factors, which is why the port is {first_port}.", fontsize=7.2, color=base.INK_MUTED, ha="left", va="bottom")
    fig.text(0.012, 0.010, "Sources: CROPGRIDS v1.08 (Tang et al. 2024, CC BY 4.0); EMC-BUILT-S non-residential R2025A (epoch 2022) and GHS-POP R2023A "
             "(epoch 2020), European Commission JRC; Natural Earth map units; road, rail and sea networks from scgraph (OSM, marnet); "
             "World Port Index.", fontsize=7.2, color=base.INK_MUTED, ha="left", va="bottom")

    base.FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(base.FIG_DIR / f"{FIG_STEM}.png", dpi=300, facecolor=base.SURFACE)
    fig.savefig(base.FIG_DIR / f"{FIG_STEM}.svg", dpi=200, facecolor=base.SURFACE)
    print(f"wrote {base.FIG_DIR / (FIG_STEM + '.png')} and .svg")


if __name__ == "__main__":
    main()
