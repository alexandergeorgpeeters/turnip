"""Figure: country centroid vs raster-derived role points, for France, the USA
and Russia.

A 3 x 4 grid. Rows are the three countries; columns are (1) the country
centroid, the single point per country the pipeline used until now, then the
raster the representative point of each role is computed from, with that
point: (2) cultivation (CROPGRIDS harvested area), (3) processing
(non-residential built-up surface), (4) consumption (population density). In
the raster columns the old centroid is drawn too, with a dashed connector and
the shift in km, so the move is readable inside each panel.

Values are shown as intensity per km2, not raw cell sums: a 0.05 deg cell
shrinks with cos(latitude), so raw sums would misleadingly dim Russia's north.
Colour is a log scale per panel (the three countries differ by orders of
magnitude); zero cells stay the neutral land colour so "none here" reads as
empty rather than as a low value.

Inputs are all already on disk: the committed data/raw/country_role_points.csv
and country_list.csv, the cached role grids (rasters.build_role_grids, built by
the points stage) and the Natural Earth map units in data/external/boundaries.
Needs requirements-raster.txt (rasterio, geopandas, matplotlib).

Usage: python scripts/plot_role_points_figure.py [--preset fr_us_ru | in_br_ng]
Writes docs/figures/role_points_<preset>.png (300 dpi) and .svg (the raster
meshes are embedded as bitmaps; text and outlines stay vector).
"""

import math
import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from transport import config, country_list, country_points, geo, rasters  # noqa: E402

FIG_DIR = REPO_ROOT / "docs" / "figures"

# --- tokens (light theme, dataviz reference palette) ---
SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_SECONDARY = "#52514e"
INK_MUTED = "#898781"
HAIRLINE = "#c3c2b7"
LAND = "#efeee9"  # the country where the raster has no value

# Role hue = categorical slots 1-3, the ones the palette validates all-pairs
# (scripts/validate_palette.js: CVD dE 9.2, normal-vision dE 24.0; the aqua is
# below 3:1 on the surface, which the colourbar numbers and panel titles relieve).
ROLE_HUE = {"consumption": "#2a78d6", "processing": "#eb6834", "cultivation": "#1baf7a"}
# The palette's blue sequential ramp, steps 150-700 (100 is dropped so the
# faintest weighted cell stays distinguishable from the empty land colour).
BLUE_RAMP = [
    "#b7d3f6", "#9ec5f4", "#86b6ef", "#6da7ec", "#5598e7", "#3987e5",
    "#2a78d6", "#256abf", "#1c5cab", "#184f95", "#104281", "#0d366b",
]

# One letter per role for the small marks of the other roles' points (consumption is
# "U" for use, since "C" is cultivation).
ROLE_LETTER = {"cultivation": "C", "processing": "P", "consumption": "U"}

# (grid key, panel title, dataset line, colourbar label)
ROLE_PANELS = [
    ("cultivation", "Cultivation", "CROPGRIDS harvested area, 2020", "% of land harvested"),
    ("processing", "Processing", "Non-residential built-up, 2022", "% of land built up"),
    ("consumption", "Consumption", "Population density, 2020", "people per km²"),
]

# lon/lat windows are (lat_min, lat_max, lon_min, lon_max); clip is the same box
# as (lon_min, lat_min, lon_max, lat_max) for the outline. One equal-area
# projection per country, shared by its four panels.
def _aea(lat_1, lat_2, lat_0, lon_0):
    return f"+proj=aea +lat_1={lat_1} +lat_2={lat_2} +lat_0={lat_0} +lon_0={lon_0} +datum=WGS84 +units=m"


VIEW_LIBRARY = {
    "FR": {"label": "France", "note": "mainland + Corsica", "crs": "EPSG:2154",
           "windows": [(41.0, 51.5, -5.5, 10.0)], "clip": (-5.5, 41.0, 10.0, 51.5), "merge_seam": False},
    "US": {"label": "United States", "note": "contiguous 48 states", "crs": "EPSG:5070",
           "footnote": "United States: contiguous 48 states shown, Alaska and Hawaii are in the sample but outside the frame.",
           "windows": [(24.0, 50.0, -125.0, -66.0)], "clip": (-125.0, 24.0, -66.0, 50.0), "merge_seam": False},
    # Continuous across 180 deg: the Chukotka cells sit at lon -180..-168 in the
    # grid, and this Albers (centred on 100E) places them east of 180E.
    "RU": {"label": "Russia", "note": None, "crs": _aea(50, 70, 56, 100),
           "windows": [(41.0, 82.0, 19.0, 180.0), (41.0, 82.0, -180.0, -168.0)], "clip": None, "merge_seam": True},
    "BR": {"label": "Brazil", "note": "mainland", "footnote": "Brazil: mainland frame, offshore islands are outside it.", "crs": _aea(-2, -22, -12, -54),
           "windows": [(-34.0, 5.5, -74.5, -34.0)], "clip": (-74.5, -34.0, -34.0, 5.5), "merge_seam": False},
    "IN": {"label": "India", "note": None, "crs": _aea(12, 28, 21, 80),
           "windows": [(6.0, 36.0, 67.0, 98.0)], "clip": (67.0, 6.0, 98.0, 36.0), "merge_seam": False},
    "NG": {"label": "Nigeria", "note": None, "crs": _aea(5, 13, 9, 8),
           "windows": [(3.5, 14.5, 2.0, 15.0)], "clip": (2.0, 3.5, 15.0, 14.5), "merge_seam": False},
    "AU": {"label": "Australia", "note": "mainland + Tasmania", "crs": "EPSG:3577",
           "windows": [(-44.0, -10.0, 112.0, 154.0)], "clip": (112.0, -44.0, 154.0, -10.0), "merge_seam": False},
    "CA": {"label": "Canada", "note": None, "crs": _aea(50, 70, 60, -96),
           "windows": [(41.0, 84.0, -142.0, -52.0)], "clip": (-142.0, 41.0, -52.0, 84.0), "merge_seam": False},
}

# preset -> countries (rows, in order), output stem, whether the subtitle explains the selection
PRESETS = {
    "fr_us_ru": {"codes": ["FR", "US", "RU"], "stem": "role_points_fr_us_ru", "selection_note": False,
                 "show_other_roles": False},
    # Big producers whose cultivation, processing and consumption points do not
    # align: chosen from data/raw/country_role_points.csv by harvested-area rank
    # and by the separation of the three role points (see main()).
    # The other two roles' points are drawn as small grey dots too: the point of this
    # figure is that the three roles do not coincide with each other, not only with the centroid.
    "in_br_ng": {"codes": ["IN", "BR", "NG"], "stem": "role_points_in_br_ng", "selection_note": True,
                 "show_other_roles": True},
}


# --- pure helpers (importable without matplotlib; see tests/test_figure_helpers.py) ---

def cell_area_km2(lat_deg):
    """Area of one grid cell centred at lat_deg (same formula as spike_raster_inspect)."""
    return (111.195 * config.RASTER_GRID_DEG) ** 2 * np.cos(np.radians(lat_deg))


def to_intensity(role, values, area_km2):
    """Cell value -> per-km2 intensity in the unit the colourbar prints:
    cultivation: harvested ha per km2, which numerically IS "% of land"
    (1 km2 = 100 ha), clipped at 100 because multi-cropping can exceed it;
    processing: non-residential built-up m2 per km2 as % of land (m2/km2/1e4);
    consumption: people per km2."""
    v = np.asarray(values, dtype="float64") / area_km2
    if role == "cultivation":
        return np.clip(v, 0, 100)
    if role == "processing":
        return v / 1e4
    return v


def log_limits(values, low_pct=5.0, high_pct=99.5):
    """(vmin, vmax) for a log colour scale from the positive finite values:
    percentile-clipped so a few extreme cells (a city, a greenhouse district)
    do not flatten everything else. Always vmax > vmin > 0."""
    v = np.asarray(values, dtype="float64")
    v = v[np.isfinite(v) & (v > 0)]
    if len(v) == 0:
        raise ValueError("no positive values to scale")
    lo, hi = np.percentile(v, [low_pct, high_pct])
    if hi <= lo:
        hi = lo * 10
    return float(lo), float(hi)


def nice_log_ticks(vmin, vmax, max_ticks=4):
    """1-3-10 tick values inside [vmin, vmax] (at most max_ticks, thinned evenly)."""
    ticks = [m * 10.0**e for e in range(-4, 7) for m in (1, 3) if vmin <= m * 10.0**e <= vmax]
    while len(ticks) > max_ticks:
        ticks = ticks[::2] if len(ticks) > 2 * max_ticks else ticks[:: len(ticks) // max_ticks + 1]
    return ticks or [vmin, vmax]


def format_tick(value):
    return f"{value:g}"


# OKLab, only to derive the orange/aqua ramps from the blue ramp's lightness steps.
_M1 = np.array([[0.4122214708, 0.5363325363, 0.0514459929],
                [0.2119034982, 0.6806995451, 0.1073969566],
                [0.0883024619, 0.2817188376, 0.6299787005]])
_M2 = np.array([[0.2104542553, 0.7936177850, -0.0040720468],
                [1.9779984951, -2.4285922050, 0.4505937099],
                [0.0259040371, 0.7827717662, -0.8086757660]])


def hex_to_oklch(hex_color):
    rgb = np.array([int(hex_color[i : i + 2], 16) for i in (1, 3, 5)]) / 255.0
    lin = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    L, a, b = _M2 @ np.cbrt(_M1 @ lin)
    return float(L), float(math.hypot(a, b)), float(math.atan2(b, a))


def oklch_to_hex(L, C, h):
    """Nearest in-gamut sRGB hex: chroma is reduced until the colour fits."""
    for scale in np.linspace(1.0, 0.0, 201):
        a, b = C * scale * math.cos(h), C * scale * math.sin(h)
        lin = np.linalg.inv(_M1) @ (np.linalg.inv(_M2) @ np.array([L, a, b])) ** 3
        if np.all(lin >= -1e-4) and np.all(lin <= 1.0001):
            break
    lin = np.clip(lin, 0, 1)
    srgb = np.where(lin <= 0.0031308, 12.92 * lin, 1.055 * lin ** (1 / 2.4) - 0.055)
    return "#" + "".join(f"{int(round(x * 255)):02x}" for x in np.clip(srgb, 0, 1))


def derive_ramp(base_hex, reference=BLUE_RAMP, reference_base="#2a78d6"):
    """A one-hue ramp for base_hex with the same lightness steps as the blue
    reference and the same chroma profile relative to its own base colour."""
    if base_hex == reference_base:
        return list(reference)
    _, c_ref_base, _ = hex_to_oklch(reference_base)
    _, c_base, h_base = hex_to_oklch(base_hex)
    ramp = []
    for step in reference:
        L, C, _ = hex_to_oklch(step)
        ramp.append(oklch_to_hex(L, c_base * C / c_ref_base, h_base))
    return ramp


def ramp_lightness(ramp):
    return [hex_to_oklch(c)[0] for c in ramp]


def role_shifts_km(countries_by_code, role_points, codes):
    """{(code, role): km from the country centroid to the role point}."""
    out = {}
    for code in codes:
        c = countries_by_code[code]
        for role, *_ in ROLE_PANELS:
            p = role_points[(code, role)]
            out[(code, role)] = float(geo.haversine_km_matrix([[c["lat"], c["lon"]]], [[p["lat"], p["lon"]]])[0, 0])
    return out


# --- drawing ---

def _cultivation_weights():
    """{(alpha_2, "cultivation"): total harvested ha} from country_role_points.csv."""
    import csv

    with open(config.COUNTRY_ROLE_POINTS_CSV, newline="", encoding="utf-8") as f:
        return {(r["alpha_2"], r["role"]): float(r["total_weight"]) for r in csv.DictReader(f)}


def _window_cells(grids, country_idx, role, window, transformer):
    """(X, Y, values) for one lon/lat window: projected cell-corner lattice and
    the role's per-km2 intensity, NaN outside the country or where zero."""
    lat_min, lat_max, lon_min, lon_max = window
    d = config.RASTER_GRID_DEG
    i0, i1 = int(math.floor((90 - lat_max) / d)), min(int(math.ceil((90 - lat_min) / d)), rasters.N_LAT)
    j0, j1 = int(math.floor((lon_min + 180) / d)), min(int(math.ceil((lon_max + 180) / d)), rasters.N_LON)
    inside = grids["country"][i0:i1, j0:j1] == country_idx
    lat_centres = 90 - d * (np.arange(i0, i1) + 0.5)
    values = to_intensity(role, grids[role][i0:i1, j0:j1], cell_area_km2(lat_centres)[:, None])
    values = np.where(inside & (values > 0), values, np.nan)
    lon_edges, lat_edges = -180 + d * np.arange(j0, j1 + 1), 90 - d * np.arange(i0, i1 + 1)
    x, y = transformer.transform(*np.meshgrid(lon_edges, lat_edges))
    return x, y, values


def _country_outline(units, view, transformer):
    """Projected outline (shapely) of the view's country, clipped to the view box."""
    import shapely.ops
    from shapely.geometry import box

    geom = shapely.ops.unary_union(list(units.loc[units["ISO_A2_EH"] == view["code"], "geometry"]))
    if view["clip"]:
        geom = geom.intersection(box(*view["clip"]))
    parts = [shapely.ops.transform(transformer.transform, g) for g in getattr(geom, "geoms", [geom])]
    projected = shapely.ops.unary_union(parts)
    if view["merge_seam"]:  # the antimeridian pieces touch only up to float error
        projected = projected.buffer(2000).buffer(-2000)
    minx, miny, maxx, maxy = projected.bounds
    # Sub-cell detail is invisible against 5.6 km cells but multiplies the SVG size.
    return projected.simplify(0.0003 * max(maxx - minx, maxy - miny), preserve_topology=True)


def _draw_marker(ax, xy, kind, zorder):
    """Ink marker with a white halo so it reads on any ramp shade: 'centroid' is a
    hollow ring, 'point' a filled dot."""
    if kind == "centroid":
        ax.scatter(*xy, s=95, facecolor="none", edgecolor="white", linewidth=3.6, zorder=zorder)
        ax.scatter(*xy, s=95, facecolor="none", edgecolor=INK, linewidth=1.6, zorder=zorder + 1)
    else:
        ax.scatter(*xy, s=58, facecolor=INK, edgecolor="white", linewidth=1.6, zorder=zorder + 2)


def main(preset="fr_us_ru"):
    import geopandas as gpd
    import matplotlib.colors as mcolors
    import matplotlib.patheffects as pe
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    from matplotlib.lines import Line2D
    from pyproj import Transformer

    families = {f.name for f in font_manager.fontManager.ttflist}
    plt.rcParams["font.family"] = "Segoe UI" if "Segoe UI" in families else "DejaVu Sans"

    countries = country_list.load_countries()
    codes = [c["alpha_2"] for c in countries]
    by_code = {c["alpha_2"]: c for c in countries}
    role_points = country_points.load_role_points()
    role_points_weight = _cultivation_weights()
    grids = rasters.build_role_grids(codes)
    units = gpd.read_file(f"zip://{config.COUNTRY_BOUNDARIES_ZIP}")
    config_preset = PRESETS[preset]
    country_views = [{"code": code, **VIEW_LIBRARY[code]} for code in config_preset["codes"]]
    shifts = role_shifts_km(by_code, role_points, config_preset["codes"])
    cmaps = {
        role: mcolors.LinearSegmentedColormap.from_list(role, derive_ramp(ROLE_HUE[role]))
        for role, *_ in ROLE_PANELS
    }

    # Projected geometry and extent per country (shared by its four panels).
    prepared = []
    for view in country_views:
        transformer = Transformer.from_crs("EPSG:4326", view["crs"], always_xy=True)
        outline = _country_outline(units, view, transformer)
        minx, miny, maxx, maxy = outline.bounds
        pad = 0.03 * max(maxx - minx, maxy - miny)
        extent = (minx - pad, maxx + pad, miny - pad, maxy + pad)
        prepared.append((view, transformer, outline, extent))

    ratios = [(e[3] - e[2]) / (e[1] - e[0]) for _, _, _, e in prepared]
    width_in, left, right, top, bottom, wspace, hspace = 13.0, 0.075, 0.985, 0.845, 0.135, 0.05, 0.42
    cell_w = (right - left) * width_in / (4 + 3 * wspace)
    height_in = cell_w * sum(ratios) * (1 + 2 * hspace / 3) / (top - bottom)
    fig = plt.figure(figsize=(width_in, height_in), facecolor=SURFACE)
    gs = fig.add_gridspec(3, 4, height_ratios=ratios, left=left, right=right, top=top, bottom=bottom,
                          wspace=wspace, hspace=hspace)

    halo = [pe.withStroke(linewidth=2.6, foreground="white")]
    for r, (view, transformer, outline, extent) in enumerate(prepared):
        code = view["code"]
        country_idx = codes.index(code) + 1
        c = by_code[code]
        centroid_xy = transformer.transform(c["lon"], c["lat"])
        for col in range(4):
            ax = fig.add_subplot(gs[r, col])
            ax.set_xlim(extent[0], extent[1])
            ax.set_ylim(extent[2], extent[3])
            ax.set_aspect("equal", adjustable="box")
            ax.axis("off")
            ax.set_facecolor(SURFACE)
            gpd.GeoSeries([outline]).plot(ax=ax, facecolor=LAND, edgecolor=HAIRLINE, linewidth=0.7, zorder=1)

            if col == 0:
                _draw_marker(ax, centroid_xy, "centroid", zorder=10)
            else:
                role, title, dataset, unit = ROLE_PANELS[col - 1]
                windows = [_window_cells(grids, country_idx, role, w, transformer) for w in view["windows"]]
                finite = np.concatenate([v[np.isfinite(v)] for _, _, v in windows])
                vmin, vmax = log_limits(finite)
                norm = mcolors.LogNorm(vmin=vmin, vmax=vmax, clip=True)
                for x, y, v in windows:
                    ax.pcolormesh(x, y, np.ma.masked_invalid(v), cmap=cmaps[role], norm=norm,
                                  rasterized=True, zorder=2, shading="flat")
                gpd.GeoSeries([outline]).plot(ax=ax, facecolor="none", edgecolor=HAIRLINE, linewidth=0.7, zorder=3)

                p = role_points[(code, role)]
                point_xy = transformer.transform(p["lon"], p["lat"])
                ax.plot([centroid_xy[0], point_xy[0]], [centroid_xy[1], point_xy[1]], color="white",
                        linewidth=3.2, zorder=9, solid_capstyle="round")
                ax.plot([centroid_xy[0], point_xy[0]], [centroid_xy[1], point_xy[1]], color=INK_SECONDARY,
                        linewidth=1.2, linestyle=(0, (3, 2)), zorder=10)
                if config_preset["show_other_roles"]:
                    for other_role, _, _, _ in ROLE_PANELS:
                        if other_role == role:
                            continue
                        q = role_points[(code, other_role)]
                        qxy = transformer.transform(q["lon"], q["lat"])
                        ax.scatter(*qxy, s=30, facecolor=INK_SECONDARY, edgecolor="white", linewidth=1.2, zorder=12)
                        ax.annotate(ROLE_LETTER[other_role], xy=qxy, xytext=(5, 4), textcoords="offset points",
                                    fontsize=7.5, weight="bold", color=INK_SECONDARY, path_effects=halo, zorder=13)
                _draw_marker(ax, centroid_xy, "centroid", zorder=11)
                _draw_marker(ax, point_xy, "point", zorder=11)
                # Long connector: label at its middle, to the right when it is steeper than
                # 45 deg (above would run into the markers), above otherwise. Short connector
                # (< 10 % of the frame): beyond the raster point, away from the centroid ring.
                dx, dy = point_xy[0] - centroid_xy[0], point_xy[1] - centroid_xy[1]
                if math.hypot(dx, dy) < 0.10 * (extent[1] - extent[0]):
                    anchor = point_xy
                    offset = (11 if dx >= 0 else -11, 9 if dy >= 0 else -9)
                    align, valign = ("left" if dx >= 0 else "right"), ("bottom" if dy >= 0 else "top")
                else:
                    anchor = ((centroid_xy[0] + point_xy[0]) / 2, (centroid_xy[1] + point_xy[1]) / 2)
                    steep = abs(dy) > abs(dx)
                    offset, align, valign = ((10, 0), "left", "center") if steep else ((0, 8), "center", "bottom")
                ax.annotate(f"{shifts[(code, role)]:,.0f} km", xy=anchor, xytext=offset, textcoords="offset points",
                            ha=align, va=valign, fontsize=8.5, color=INK, weight="bold", path_effects=halo, zorder=20)

                cax = ax.inset_axes([0.14, -0.115, 0.72, 0.03])
                cb = fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=cmaps[role]), cax=cax, orientation="horizontal")
                ticks = nice_log_ticks(vmin, vmax)
                cb.set_ticks(ticks)
                cb.set_ticklabels([format_tick(t) for t in ticks])
                cb.ax.minorticks_off()
                cb.ax.tick_params(labelsize=7.5, length=2, width=0.6, colors=INK_SECONDARY, pad=1.5)
                cb.outline.set_edgecolor(HAIRLINE)
                cb.outline.set_linewidth(0.6)
                cb.ax.set_xlabel(f"{unit}, log scale", fontsize=7.5, color=INK_SECONDARY, labelpad=1.5)

            if r == 0:
                main_title, sub = (
                    ("Country centroid", "current approach: one point per country")
                    if col == 0 else (ROLE_PANELS[col - 1][1], ROLE_PANELS[col - 1][2])
                )
                ax.annotate(main_title, (0.5, 1), xycoords="axes fraction", xytext=(0, 15), textcoords="offset points",
                            ha="center", va="bottom", fontsize=11.5, weight="bold", color=INK)
                ax.annotate(sub, (0.5, 1), xycoords="axes fraction", xytext=(0, 3), textcoords="offset points",
                            ha="center", va="bottom", fontsize=8.5, color=INK_MUTED)
            if col == 0:
                ax.annotate(view["label"], (0, 0.5), xycoords="axes fraction", xytext=(-10, 0),
                            textcoords="offset points", rotation=90, ha="right", va="center",
                            fontsize=12, weight="bold", color=INK)
                if view["note"]:
                    ax.annotate(view["note"], (0, 0.5), xycoords="axes fraction", xytext=(-26, 0),
                                textcoords="offset points", rotation=90, ha="right", va="center",
                                fontsize=8, color=INK_MUTED)

    lo, hi = min(shifts.values()), max(shifts.values())
    fig.text(0.012, 0.978, f"Where crops, factories and people are moves a country’s representative point "
             f"by {round(lo, -2):,.0f} to {round(hi, -2):,.0f} km", fontsize=15.5, weight="bold", color=INK,
             ha="left", va="top")
    fig.text(0.012, 0.938, "Each role’s point is the weighted medoid of 3,000 cells drawn in proportion to the raster "
             "(0.05° grid). The centroid is the single point the pipeline used until now.",
             fontsize=9.5, color=INK_SECONDARY, ha="left", va="top")
    if config_preset["selection_note"]:
        cultivation_mass = {code: role_points_weight[(code, "cultivation")] for code in codes}
        rank_of = {code: i + 1 for i, code in enumerate(sorted(codes, key=lambda k: -cultivation_mass[k]))}
        separation = max(
            float(geo.haversine_km_matrix([[role_points[(code, a)]["lat"], role_points[(code, a)]["lon"]]],
                                          [[role_points[(code, b)]["lat"], role_points[(code, b)]["lon"]]])[0, 0])
            for code in config_preset["codes"]
            for a, b in (("cultivation", "processing"), ("processing", "consumption"), ("cultivation", "consumption"))
        )
        ranks = ", ".join(str(rank_of[c]) for c in config_preset["codes"])
        fig.text(0.012, 0.912, f"Three major producers (harvested-area rank {ranks} of {len(codes)}) chosen because "
                 f"where crops grow, are processed and are consumed do not align: up to {round(separation, -1):,.0f} km apart.",
                 fontsize=9.5, color=INK_SECONDARY, ha="left", va="top")
    handles = [
        Line2D([], [], marker="o", markersize=8, markerfacecolor="none", markeredgecolor=INK, markeredgewidth=1.6,
               linestyle="none", label="country centroid"),
        Line2D([], [], marker="o", markersize=7, markerfacecolor=INK, markeredgecolor="white", markeredgewidth=1.2,
               linestyle="none", label="raster point (weighted medoid)"),
        Line2D([], [], color=INK_SECONDARY, linewidth=1.2, linestyle=(0, (3, 2)), label="shift from the centroid"),
    ]
    if config_preset["show_other_roles"]:
        handles.append(Line2D([], [], marker="o", markersize=5.5, markerfacecolor=INK_SECONDARY, markeredgecolor="white",
                              linestyle="none", label="other roles' points (C cultivation, P processing, U consumption)"))
    legend = fig.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.5, 0.028), ncol=len(handles), frameon=False,
                        fontsize=9, handletextpad=0.5, columnspacing=2.0)
    for text in legend.get_texts():
        text.set_color(INK_SECONDARY)
    fig.text(0.012, 0.012, "Sources: CROPGRIDS v1.08 (Tang et al. 2024, CC BY 4.0); EMC-BUILT-S non-residential R2025A "
             "(epoch 2022) and GHS-POP R2023A (epoch 2020), European Commission JRC; Natural Earth map units. "
             + " ".join(v["footnote"] for v in country_views if "footnote" in v),
             fontsize=6.8, color=INK_MUTED, ha="left", va="bottom")

    FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG_DIR / f"{config_preset['stem']}.png", dpi=300, facecolor=SURFACE)
    fig.savefig(FIG_DIR / f"{config_preset['stem']}.svg", dpi=200, facecolor=SURFACE)
    print(f"wrote {FIG_DIR / (config_preset['stem'] + '.png')} and .svg ({width_in:.0f} x {height_in:.1f} in)")
    for (code, role), km in sorted(shifts.items()):
        print(f"  {code} {role:12s} shift {km:6.0f} km")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Figure: country centroid vs raster-derived role points")
    parser.add_argument("--preset", choices=sorted(PRESETS), default="fr_us_ru",
                        help="fr_us_ru: France/USA/Russia (README figure); in_br_ng: three major producers "
                        "whose role points do not align (India, Brazil, Nigeria)")
    main(parser.parse_args().preset)
