"""Spike: what the point snap (journey.snap_point), the hub connector caps
(config.HUB_CONNECT_MAX_KM) and the navigable-river whitelist do on the REAL graph.

Reports, all on small samples (minutes, not a pipeline run; the first run after a change
to the caps or the whitelist rebuilds the graph cache, ~10-12 minutes):

(a) hub connector edges left in the graph, by mode: none may exceed its cap; the countries
    whose seaports lost every road link to the cap (expected: AQ, CX, FK, FM, GL, MP, SH, VU);
(b) how the 246 country centroids and all role points enter the graph: the mode of the node
    the search starts on under the OLD rule (nearest node of any mode) and under snap_point,
    and whether every snapped node resolves back to itself when its own coordinate is handed
    to scgraph (the trick get_shortest_path relies on);
(c) the routes that motivated the change (Georgia, Angola, Kyrgyzstan, Guinea, Mali, CAR,
    Iceland, UAE to Belgium / USA / China);
(d) a fixed 28-origin x all-destination sample under medium_ambient, against the numbers the
    same sample gave before the change.

Usage: python scripts/spike_snap_and_caps.py [--class medium_ambient] [--skip-sample]
Needs the cached graph (rebuilt automatically when stale) and the raster-derived role points.
"""

import argparse
import random
import sys
import time
from collections import Counter
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR.parent / "src"))
sys.path.insert(0, str(SCRIPTS_DIR))

import numpy as np  # noqa: E402

import plot_product_class_comparison_figure as cmp_fig  # noqa: E402  (load_context)
from transport import config, country_points, journey  # noqa: E402

MOTIVATING_ORIGINS = ["GE", "AO", "KG", "GN", "ML", "CF", "IS", "AE"]
DESTINATIONS = ["BE", "US", "CN"]

# The 28-origin sample as measured on the graph BEFORE the snap/caps/whitelist change
# (medium_ambient, 96 h port hold, 26 km/h sea; 2026-09-24). That run used journey_for_pair
# (primary attempt only), so its 5,575 pairs exclude the ~10% that needed the road fallback -
# the very pairs that started on an isolated fragment. The new run decides 6,615, so the
# comparison is directional, not like for like.
SAMPLE_SEED = 11
SAMPLE_RANDOM_ORIGINS = 22
SAMPLE_FIXED_ORIGINS = ["BE", "NG", "CN", "GE", "AO", "KG"]
BASELINE = {"pairs": 5575, "air_pct": 22.5, "waterway_gt2000_pct": 5.2, "road_gt5000_pct": 6.2, "median_cost": 1661}


def connector_report(combined_km_graph, nodes, mode_ranges):
    """Longest connector edge per mode (weight / circuity = straight km) and per-mode counts."""
    mode_of = [None] * len(nodes)
    for r in mode_ranges:
        for i in range(r.start, r.end):
            mode_of[i] = r.mode
    longest, count = {}, Counter()
    for r in mode_ranges:
        if r.mode != "connector":
            continue
        for u in range(r.start, r.end):
            for v, w in combined_km_graph[u].items():
                m = mode_of[v]
                if m == "connector" or m == "air":
                    continue
                count[m] += 1
                longest[m] = max(longest.get(m, 0.0), w / config.CONNECTOR_CIRCUITY)
    return longest, count


def main(cls, skip_sample):
    ctx = cmp_fig.load_context()
    by_code = ctx["by_code"]
    factors = config.PRODUCT_CLASSES[cls]
    t0 = time.time()
    combined, mode_ranges, component_of, hub_type_ranges = journey.load_or_build_combined_graph(
        ctx["port_list"], ctx["airport_list"], ctx["inland_port_list"], cost_factors=factors
    )
    print(f"graph ready in {time.time() - t0:.0f}s: {len(combined.nodes):,} nodes, fingerprint {journey._network_fingerprint()}")

    print("\n(a) hub connector edges left (straight km):")
    # combined is class-scaled; recover km per connector edge through the inventory of the real-km cache instead
    import pickle

    with open(config.COMBINED_GRAPH_CACHE_PKL, "rb") as f:
        cached = pickle.load(f)
    longest, count = connector_report(cached["graph"], cached["nodes"], cached["mode_ranges"])
    for mode in ("road", "rail", "waterway", "sea"):
        cap = config.HUB_CONNECT_MAX_KM.get(mode)
        flag = "" if cap is None or longest.get(mode, 0) <= cap * 1.001 else "   <-- OVER THE CAP"
        print(f"  {mode:9s} {count[mode]:6d} edges, longest {longest.get(mode, 0):7.0f} km (cap {cap}){flag}")
    del cached

    print("\n(b) how points enter the graph (old rule = nearest node of any mode; new = snap_point)")
    road_kdtree = journey.build_mode_kdtree(combined, mode_ranges, "road", component_of)
    countries = list(by_code.values())
    role_points = journey.build_role_points(countries, country_points.load_role_points())
    for label, pts in (("country centroids", countries), ("role points", role_points)):
        old, new, moved, not_self, off = Counter(), Counter(), [], [], []
        for p in pts:
            snap = journey.snap_point(combined, mode_ranges, component_of, road_kdtree, p["lat"], p["lon"], p.get("area_km2"))
            old_idx = combined.geokdtree.closest_idx(point=(p["lat"], p["lon"]))
            old[journey.node_to_mode(old_idx, mode_ranges)] += 1
            new_mode = journey.node_to_mode(snap.node_idx, mode_ranges)
            new[new_mode] += 1
            if snap.node_idx != old_idx:
                moved.append(p["alpha_2"])
            if combined.geokdtree.closest_idx(point=(snap.lat, snap.lon)) != snap.node_idx:
                not_self.append(p["alpha_2"])
            if new_mode != "road":
                off.append((p["alpha_2"], new_mode, round(snap.approach_km)))
        print(f"  {label} ({len(pts)}): old {dict(old)}")
        print(f"    new {dict(new)}; {len(moved)} points enter elsewhere than before")
        print(f"    snapped node NOT resolving to itself when its coordinate is queried: {len(not_self)} {not_self[:10]}")
        print(f"    still off the road network (islands / remote), first 25: {off[:25]}")

    print(f"\n(c) motivating routes ({cls}); road km includes the point -> road approach legs")
    for o in MOTIVATING_ORIGINS:
        for d in DESTINATIONS:
            a, b = by_code[o], by_code[d]
            r = journey.journey_for_pair_with_road_fallback(
                combined, mode_ranges, component_of, road_kdtree, a["lat"], a["lon"], b["lat"], b["lon"],
                cost_factors=factors, hub_type_ranges=hub_type_ranges, area_a=a.get("area_km2"), area_b=b.get("area_km2"),
            )
            if r["undecidable_reason"]:
                print(f"  {o}->{d}: {r['undecidable_reason']}")
            else:
                print(f"  {o}->{d}: {r['mode_sequence']:32s} {r['total_km']:8,.0f} km  {r['total_cost_eur_per_tonne']:7,.0f} EUR/t"
                      f"   road {r['road_km']:,.0f} rail {r['rail_km']:,.0f} sea {r['sea_km']:,.0f} air {r['air_km']:,.0f} ww {r['waterway_km']:,.0f} ferry {r['ferry_km']:,.0f}")
        origin = journey.snap_point(combined, mode_ranges, component_of, road_kdtree, by_code[o]["lat"], by_code[o]["lon"], by_code[o].get("area_km2"))
        journey._evict_origin_cache(combined, origin.node_idx, origin.road_idx)

    if skip_sample:
        return
    print("\n(d) 28-origin sample against every destination")
    codes = sorted(by_code)
    random.seed(SAMPLE_SEED)
    origins = sorted(set(random.sample(codes, SAMPLE_RANDOM_ORIGINS)) | set(SAMPLE_FIXED_ORIGINS))
    rows = []
    t0 = time.time()
    for o in origins:
        a = by_code[o]
        snap_a = journey.snap_point(combined, mode_ranges, component_of, road_kdtree, a["lat"], a["lon"], a.get("area_km2"))
        for d in codes:
            if d == o:
                continue
            b = by_code[d]
            r = journey.journey_for_pair_with_road_fallback(
                combined, mode_ranges, component_of, road_kdtree, a["lat"], a["lon"], b["lat"], b["lon"],
                origin_snap=snap_a, cost_factors=factors, hub_type_ranges=hub_type_ranges, area_b=b.get("area_km2"),
            )
            if not r["undecidable_reason"]:
                r["_pair"] = f"{o}-{d}"
                rows.append(r)
        journey._evict_origin_cache(combined, snap_a.node_idx, snap_a.road_idx)
    n = len(rows)
    pct = lambda key, thr: 100 * sum(1 for r in rows if r[key] > thr) / n  # noqa: E731
    print(f"  {n} pairs in {time.time() - t0:.0f}s (before the change: {BASELINE['pairs']})")
    print(f"  pairs with an air leg:            {pct('air_km', 0):5.1f}%   (before {BASELINE['air_pct']}%)")
    print(f"  waterway over 2,000 km:           {pct('waterway_km', 2000):5.1f}%   (before {BASELINE['waterway_gt2000_pct']}%)")
    print(f"  pairs with a ferry crossing:      {pct('ferry_km', 0):5.1f}%   (ferry over 2,000 km: {pct('ferry_km', 2000):.1f}%)")
    print(f"  road over 5,000 km:               {pct('road_km', 5000):5.1f}%   (before {BASELINE['road_gt5000_pct']}%)")
    longest = sorted(rows, key=lambda r: r["waterway_km"], reverse=True)[:8]
    print("  longest waterway runs:", [(r["_pair"], round(r["waterway_km"])) for r in longest])
    longest = sorted(rows, key=lambda r: r["ferry_km"], reverse=True)[:8]
    print("  longest ferry runs:   ", [(r["_pair"], round(r["ferry_km"])) for r in longest])
    print(f"  median cost EUR/t:                {float(np.median([r['total_cost_eur_per_tonne'] for r in rows])):7,.0f}   (before {BASELINE['median_cost']:,})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Effect of the snap rule, connector caps and waterway whitelist")
    parser.add_argument("--class", dest="cls", default="medium_ambient", choices=list(config.PRODUCT_CLASSES))
    parser.add_argument("--skip-sample", action="store_true", help="skip the 28-origin sample (d)")
    args = parser.parse_args()
    main(args.cls, args.skip_sample)
