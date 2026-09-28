"""Figure: one journey A -> B, routed under each of the six product classes.

Six equal-extent map panels (columns = urgency: bulk | normal | fresh, rows =
temperature: ambient | refrigerated) show the route the pipeline chooses for the
SAME pair of points under each class's generalized-cost weights. Nothing but the
cost weights changes between panels, so every difference in route is the model's
own trade-off between money (EUR/tonne-km), time value and reefer surcharge.

  * Points: the origin country's committed cultivation point and the destination
    country's committed consumption point (data/raw/country_role_points.csv).
  * Routes: journey.journey_for_pair on the cached combined graph rescaled per
    class (via plot_product_journey_figure.route_leg), so km, mode split and cost
    are exactly what the journey stage computes for these points.

Presets (PAIRS): france_india, uae_vietnam, nigeria_saudi_arabia. Add one by
adding an entry: countries, projection, label offsets.

Reuses the drawing helpers of scripts/plot_product_journey_figure.py. Needs the
cached graph (data/raw/combined_graph_cache.pkl, built by any journey run); no
rasters.

Usage: python scripts/plot_product_class_comparison_figure.py [--pair NAME | all]
Writes docs/figures/product_classes_<pair>.png (300 dpi) and .svg.
"""

import gc
import sys
import textwrap
from pathlib import Path

import numpy as np

SCRIPTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS_DIR.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(SCRIPTS_DIR))

import plot_product_journey_figure as pjf  # noqa: E402  (route_leg and the drawing primitives)
import plot_role_points_figure as base  # noqa: E402  (colour tokens, FIG_DIR)
from transport import airports, config, country_list, country_points, inland_ports, journey, ports  # noqa: E402

# main_crs: projection shared by all six panels; land_boxes: lon/lat boxes the land is cut to before
# projecting; *_labels: (dx, dy, ha) offsets in points from the stop / port marker.
PAIRS = {
    "france_india": {
        "from": ("FR", "France"), "to": ("IN", "India"), "stem": "product_classes_fr_in",
        "main_crs": "+proj=laea +lat_0=28 +lon_0=50 +datum=WGS84 +units=m",
        "land_boxes": [(-30.0, -20.0, 120.0, 75.0)], "simplify_m": 4000, "map_pad": 0.16,
        "stop_labels": {"FR": (-14, 16, "right"), "IN": (14, -16, "left")},
    },
    "uae_vietnam": {
        "from": ("AE", "the UAE"), "to": ("VN", "Vietnam"), "stem": "product_classes_ae_vn",
        "main_crs": "+proj=laea +lat_0=15 +lon_0=85 +datum=WGS84 +units=m",
        "land_boxes": [(30.0, -25.0, 150.0, 55.0)], "simplify_m": 4000, "map_pad": 0.16,
        "stop_labels": {"AE": (-14, 16, "right"), "VN": (14, 16, "left")},
    },
    "nigeria_saudi_arabia": {
        "from": ("NG", "Nigeria"), "to": ("SA", "Saudi Arabia"), "stem": "product_classes_ng_sa",
        "main_crs": "+proj=laea +lat_0=5 +lon_0=25 +datum=WGS84 +units=m",
        "land_boxes": [(-40.0, -50.0, 100.0, 55.0)], "simplify_m": 4000, "map_pad": 0.14,
        "stop_labels": {"NG": (-14, -16, "right"), "SA": (0, 24, "center")},
    },
}


# --- pure helpers (importable without matplotlib; see tests/test_journey_figure_helpers.py) ---

def class_grid_position(class_name):
    """(row, column) of a product class in the 2 x 3 grid: row = temperature, column = urgency."""
    spec = config.PRODUCT_CLASSES[class_name]
    return config.TEMPERATURES.index(spec["temperature"]), config.URGENCIES.index(spec["urgency"])


def class_label(class_name):
    """'fresh_refrigerated' -> 'Fresh · refrigerated'."""
    spec = config.PRODUCT_CLASSES[class_name]
    return f"{spec['urgency'].capitalize()} · {spec['temperature']}"


def mode_breakdown(result):
    """'sea 8,385 · rail 1,196 · road 811 km' - modes with distance, longest first."""
    parts = sorted(((result[f"{m}_km"], m) for m in ("road", "rail", "sea", "air", "waterway", "ferry") if result.get(f"{m}_km")), reverse=True)
    return " · ".join(f"{m} {km:,.0f}" for km, m in parts) + " km"


# --- data ---

def load_context():
    """Everything the presets share. No rasters: the panels show land and routes only."""
    import geopandas as gpd

    countries = country_list.load_countries()
    port_list = ports.load_ports(countries=countries)
    return {
        "by_code": {c["alpha_2"]: c for c in countries},
        "role_points": country_points.load_role_points(),
        "units": gpd.read_file(f"zip://{config.COUNTRY_BOUNDARIES_ZIP}"),
        "port_list": port_list, "airport_list": airports.load_airports(),
        "inland_port_list": inland_ports.load_inland_ports(existing_ports=port_list),
    }


def pair_points(ctx, name):
    (a, _), (b, _) = PAIRS[name]["from"], PAIRS[name]["to"]
    rp = ctx["role_points"]
    return (rp[(a, "cultivation")]["lat"], rp[(a, "cultivation")]["lon"]), (rp[(b, "consumption")]["lat"], rp[(b, "consumption")]["lon"])


def route_all(ctx, names):
    """{pair name: {class name: routed leg}}. Classes are the outer loop so each
    class's rescaled graph is built once and shared by every pair."""
    legs = {name: {} for name in names}
    for class_name, cost_factors in config.PRODUCT_CLASSES.items():
        combined, mode_ranges, component_of, hub_type_ranges = journey.load_or_build_combined_graph(
            ctx["port_list"], ctx["airport_list"], ctx["inland_port_list"], cost_factors=cost_factors
        )
        for name in names:
            a, b = pair_points(ctx, name)
            legs[name][class_name] = pjf.route_leg(combined, mode_ranges, component_of, a, b, hub_type_ranges, cost_factors)
        del combined
        gc.collect()
    return legs


def print_table(name, legs):
    print(f"\n{name}")
    for class_name, leg in legs.items():
        r = leg["result"]
        print(f"  {class_name:20s} {r['total_km']:>9,.0f} km  ~{r['total_cost_eur_per_tonne']:>8,.0f} EUR/t  {r['mode_sequence']}  ({mode_breakdown(r)})")


# --- drawing ---

def render(name, ctx, legs):
    import matplotlib.patheffects as pe
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    from matplotlib.lines import Line2D
    from pyproj import Transformer

    preset = PAIRS[name]
    families = {f.name for f in font_manager.fontManager.ttflist}
    plt.rcParams["font.family"] = "Segoe UI" if "Segoe UI" in families else "DejaVu Sans"
    halo = [pe.withStroke(linewidth=2.6, foreground="white")]

    (a_code, a_name), (b_code, b_name) = preset["from"], preset["to"]
    stops = {a_code: pair_points(ctx, name)[0], b_code: pair_points(ctx, name)[1]}
    port_list = ctx["port_list"]

    width_in, height_in = 14.0, 9.6
    fig = plt.figure(figsize=(width_in, height_in), facecolor=base.SURFACE)
    gs = fig.add_gridspec(2, 3, left=0.02, right=0.985, top=0.80, bottom=0.165, wspace=0.05, hspace=0.30)
    axes = {c: fig.add_subplot(gs[class_grid_position(c)]) for c in config.PRODUCT_CLASSES}

    def aspect_of(axes_):
        pos = axes_.get_position()
        return (pos.width * width_in) / (pos.height * height_in)

    crs = preset["main_crs"]
    tr = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    all_xy = np.vstack([pjf._xy(tr, seg["coords"]) for leg in legs.values() for seg in leg["segments"]])
    xmin, xmax, ymin, ymax = pjf.fit_extent(
        (all_xy[:, 0].min(), all_xy[:, 1].min(), all_xy[:, 0].max(), all_xy[:, 1].max()),
        aspect_of(next(iter(axes.values()))), pad=preset["map_pad"],
    )
    land = pjf._land_layer(ctx["units"], crs, preset["land_boxes"], simplify_m=preset["simplify_m"])
    stop_codes = [a_code, b_code]
    stop_names = {a_code: a_name.replace("the ", ""), b_code: b_name.replace("the ", "")}

    for class_name, ax in axes.items():
        leg = legs[class_name]
        r = leg["result"]
        ax.set_facecolor(pjf.OCEAN)
        for spine in ax.spines.values():
            spine.set_edgecolor(base.HAIRLINE)
            spine.set_linewidth(0.8)
        ax.set_xticks([])
        ax.set_yticks([])
        ax.set_xlim(xmin, xmax)
        ax.set_ylim(ymin, ymax)
        ax.set_aspect("equal", adjustable="box")
        land.plot(ax=ax, facecolor=base.LAND, edgecolor=base.HAIRLINE, linewidth=0.4, zorder=1)
        land[land["ISO_A2_EH"].isin(stop_codes)].plot(ax=ax, facecolor="none", edgecolor=base.INK_MUTED, linewidth=0.5, zorder=3)

        pjf._draw_route(ax, tr, leg)
        for s, s_next in zip(leg["segments"], leg["segments"][1:]):
            node = s["coords"][-1]
            pjf._port_marker(ax, pjf._xy(tr, [node])[0])
            port_name = pjf.nearest_port(port_list, node[0], node[1])
            if port_name:
                ax.annotate(port_name, xy=pjf._xy(tr, [node])[0], xytext=(8, 7), textcoords="offset points", ha="left",
                            va="center", fontsize=7, color=base.INK_SECONDARY, path_effects=halo, zorder=20)
        for code in stop_codes:
            pjf._stop_marker(ax, pjf._xy(tr, [stops[code]])[0], size=90)
            dx, dy, ha = preset["stop_labels"].get(code, (12, 14, "left"))
            ax.annotate(stop_names[code], xy=pjf._xy(tr, [stops[code]])[0], xytext=(dx, dy), textcoords="offset points",
                        ha=ha, va="center",
                        fontsize=8.5, weight="bold", color=base.INK, path_effects=halo, zorder=20,
                        arrowprops=dict(arrowstyle="-", color=base.INK_MUTED, linewidth=0.7, shrinkA=0, shrinkB=5))

        ax.annotate(class_label(class_name), (0, 1), xycoords="axes fraction", xytext=(0, 26), textcoords="offset points",
                    ha="left", va="bottom", fontsize=12, weight="bold", color=base.INK)
        ax.annotate(f"{r['total_km']:,.0f} km · ≈ {r['total_cost_eur_per_tonne']:,.0f} EUR/tonne", (0, 1), xycoords="axes fraction",
                    xytext=(0, 13), textcoords="offset points", ha="left", va="bottom", fontsize=9.5, color=base.INK_SECONDARY)
        ax.annotate(mode_breakdown(r), (0, 1), xycoords="axes fraction", xytext=(0, 2), textcoords="offset points",
                    ha="left", va="bottom", fontsize=8.5, color=base.INK_MUTED)

    used = [m for m in ("road", "rail", "sea", "air", "waterway", "ferry")
            if any(s["mode"] == m for leg in legs.values() for s in leg["segments"])]
    handles = [Line2D([], [], color=base.INK, label=m, **pjf.MODE_STYLE[m]) for m in used]
    handles += [
        Line2D([], [], marker="o", markersize=8, markerfacecolor=base.INK, markeredgecolor="white", markeredgewidth=1.5,
               linestyle="none", label="raster point (weighted medoid)"),
        Line2D([], [], marker="s", markersize=7, markerfacecolor="white", markeredgecolor=base.INK, markeredgewidth=1.3,
               linestyle="none", label="port node"),
    ]
    legend = fig.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.5, 0.082), ncol=len(handles), fontsize=9,
                        frameon=True, framealpha=0.95, borderpad=0.7, handlelength=2.6, columnspacing=1.8)
    legend.get_frame().set_edgecolor(base.HAIRLINE)
    legend.get_frame().set_facecolor(base.SURFACE)
    for text in legend.get_texts():
        text.set_color(base.INK_SECONDARY)

    costs = {c: legs[c]["result"]["total_cost_eur_per_tonne"] for c in legs}
    cheapest, dearest = min(costs, key=costs.get), max(costs, key=costs.get)
    vot = config.URGENCY_VOT_EUR_PER_TONNE_HOUR
    fig.text(0.012, 0.978, f"One journey, six product classes: from {a_name} to {b_name}", fontsize=17, weight="bold",
             color=base.INK, ha="left", va="top")
    fig.text(0.012, 0.935, f"The same two points, routed six times; only the cost weights change. Cheapest: {class_label(cheapest).lower()} "
             f"(≈ {costs[cheapest]:,.0f} EUR/tonne). Dearest: {class_label(dearest).lower()} (≈ {costs[dearest]:,.0f} EUR/tonne).",
             fontsize=10.5, color=base.INK_SECONDARY, ha="left", va="top")
    fig.text(0.012, 0.898, f"Columns: urgency, i.e. the value of time (bulk {vot['bulk']}, normal {vot['normal']}, fresh {vot['fresh']} "
             "EUR per tonne-hour). Rows: temperature; refrigeration raises the money cost of every mode except air.",
             fontsize=9.5, color=base.INK_SECONDARY, ha="left", va="top")

    notes = ("Routes minimise generalized cost per tonne (money per tonne-km + time value per hour of travel, plus a one-time hold "
             "at every mode-change hub; see docs/explanation/generalized-cost.md). Slow cheap modes (sea, rail) win when time is nearly "
             "free; air and road win when it is not. Points are the committed all-crops cultivation point of the origin and consumption "
             "point of the destination. Costs are model outputs per tonne, not freight quotes.")
    note_lines = textwrap.wrap(notes, 235)
    for k, line in enumerate(note_lines):
        fig.text(0.012, 0.030 + 0.016 * (len(note_lines) - 1 - k), line, fontsize=7.2, color=base.INK_MUTED, ha="left", va="bottom")
    fig.text(0.012, 0.010, "Sources: Natural Earth map units; EMC-BUILT-S non-residential R2025A and GHS-POP R2023A (European Commission JRC) "
             "for the points; road, rail and sea networks from scgraph (OSM, marnet); World Port Index.",
             fontsize=7.2, color=base.INK_MUTED, ha="left", va="bottom")

    base.FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(base.FIG_DIR / f"{preset['stem']}.png", dpi=300, facecolor=base.SURFACE)
    fig.savefig(base.FIG_DIR / f"{preset['stem']}.svg", dpi=200, facecolor=base.SURFACE)
    plt.close(fig)
    print(f"  wrote {base.FIG_DIR / (preset['stem'] + '.png')} and .svg")


def main(names):
    ctx = load_context()
    legs = route_all(ctx, names)
    for name in names:
        print_table(name, legs[name])
        render(name, ctx, legs[name])


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Figure: one journey routed under each of the six product classes")
    parser.add_argument("--pair", choices=sorted(PAIRS) + ["all"], default="france_india")
    args = parser.parse_args()
    main(sorted(PAIRS) if args.pair == "all" else [args.pair])
