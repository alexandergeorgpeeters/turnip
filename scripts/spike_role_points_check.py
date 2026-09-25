"""Spike B for the raster-based role points: are the derived points and
within-country distances sane before they feed the journey stage?

Reads the committed data/raw/country_role_points.csv and
within_country_distances.csv (stage `points`) and the cached combined graph.
Reports:
  1. per-role point shift from the country centroid for a spread of countries
  2. every raster point lands in its own country's raster cells (on land, right country)
  3. network snapping: nearest-node distance and whether the point would need the
     main-network road fallback / exceed config.MAX_SNAP_APPROACH_KM
  4. Monte Carlo error of the within-country means (se / mean)
  5. road circuity calibration: graph journey km / great-circle km for random
     within-country pairs (road/rail-only routes) in large land-connected
     countries -> the value for config.ROAD_CIRCUITY
  6. within-country means vs the old disk formula, for context

Usage: python scripts/spike_role_points_check.py   (~2-3 min; needs the cached graph)
"""

import csv
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

import geopy.distance
import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from transport import airports, config, country_list, country_points, geo, journey, ports, postprocess, rasters  # noqa: E402

SHOW = ["US", "RU", "CN", "BR", "AU", "CA", "IN", "ID", "JP", "CL", "NO", "IT", "EG", "FR", "DE", "ES", "MT", "SG", "MC", "GF", "RE"]
CIRCUITY_COUNTRIES = ["US", "RU", "CN", "BR", "AU", "CA", "IN", "AR", "KZ", "DE", "FR", "ES", "TR", "MX", "ZA", "CD"]
ORIGINS_PER_COUNTRY = 2
DESTS_PER_ORIGIN = 12


def main():
    t0 = time.time()
    countries = country_list.load_countries()
    codes = [c["alpha_2"] for c in countries]
    by_code = {c["alpha_2"]: c for c in countries}
    points = country_points.load_role_points()
    within = country_points.load_within_distances()
    role_short = {"cultivation": "C", "processing": "P", "consumption": "U"}

    print("1. role point shift from the centroid (km) [source: m=raster medoid, c=centroid fallback]")
    for code in SHOW:
        cells = []
        for role in rasters.ROLES:
            p = points[(code, role)]
            shift = geopy.distance.distance((by_code[code]["lat"], by_code[code]["lon"]), (p["lat"], p["lon"])).km
            cells.append(f"{role_short[role]} {shift:6.0f} [{'m' if p['source'] == 'raster_medoid' else 'c'}]")
        print(f"  {code}: " + "   ".join(cells))

    print("\n2. raster points inside their own country's raster cells")
    grids = rasters.build_role_grids(codes)
    lat_c, lon_c = rasters.cell_centres()
    bad = []
    n_raster = 0
    for (code, role), p in points.items():
        if p["source"] != "raster_medoid":
            continue
        n_raster += 1
        i = min(max(int((90.0 - p["lat"]) / config.RASTER_GRID_DEG), 0), rasters.N_LAT - 1)
        j = min(max(int((p["lon"] + 180.0) / config.RASTER_GRID_DEG), 0), rasters.N_LON - 1)
        if grids["country"][i, j] != codes.index(code) + 1:
            bad.append(f"{code}/{role_short[role]}")
    print(f"  {n_raster - len(bad)}/{n_raster} inside; outside (border/coast jitter): {' '.join(bad) or '-'}")

    print("\n3. network snapping (loads the cached graph)")
    port_list = ports.load_ports(countries=countries)
    airport_list = airports.load_airports()
    combined, mode_ranges, component_of, _hub_type_ranges = journey.load_or_build_combined_graph(port_list, airport_list)
    road_kdtree = journey.build_mode_kdtree(combined, mode_ranges, "road", component_of)
    pts = [{"alpha_2": f"{c}|{r}", "lat": p["lat"], "lon": p["lon"]} for (c, r), p in points.items()]
    node_index = journey._build_country_node_index(combined, mode_ranges, component_of, road_kdtree, pts)
    main = Counter(component_of).most_common(1)[0][0]
    off_main, refused, snap_km = [], [], []
    for pt in pts:
        snap = node_index[pt["alpha_2"]]
        any_idx, road_idx = snap.node_idx, snap.road_idx
        near = geopy.distance.distance((pt["lat"], pt["lon"]), tuple(combined.nodes[any_idx])).km
        snap_km.append(near)
        if component_of[any_idx] != main:
            off_main.append(pt["alpha_2"])
            if geopy.distance.distance((pt["lat"], pt["lon"]), tuple(combined.nodes[road_idx])).km > config.MAX_SNAP_APPROACH_KM:
                refused.append(pt["alpha_2"])
    print(f"  nearest-node distance km: median {statistics.median(snap_km):.1f}, p95 {np.percentile(snap_km, 95):.1f}, max {max(snap_km):.1f}")
    print(f"  snapped off the main network (needs the fallback): {len(off_main)}; beyond the {config.MAX_SNAP_APPROACH_KM} km cap: {len(refused)} {refused[:10]}")

    print("\n4. within-country Monte Carlo error (se / mean)")
    rows = country_points_rows()
    ratios = [(r["se_km"] / r["mean_gc_km"], r["alpha_2"], r["role_a"], r["role_b"]) for r in rows if r["mean_gc_km"] and r["mean_gc_km"] > 5]
    print(f"  {len(ratios)} raster pairs (mean > 5 km): median se {100 * statistics.median(x[0] for x in ratios):.2f}%, "
          f"max {100 * max(ratios)[0]:.2f}% ({max(ratios)[1:]})")

    print("\n5. road circuity calibration (graph journey km / great-circle km, road/rail-only routes)")
    rng = np.random.default_rng(0)
    all_ratios, per_country = [], {}
    for code in CIRCUITY_COUNTRIES:
        if code not in by_code:
            continue
        w = grids["consumption"].ravel()
        cells = np.flatnonzero((grids["country"].ravel() == codes.index(code) + 1) & (w > 0))
        if len(cells) < 20:
            continue
        origins = country_points.weighted_sample(cells, w[cells], ORIGINS_PER_COUNTRY, rng)
        for o in origins:
            dests = country_points.weighted_sample(cells, w[cells], DESTS_PER_ORIGIN, rng)
            for d in dests:
                gc = geo.haversine_km_matrix([o], [d])[0, 0]
                if gc < 100:
                    continue
                r = journey.journey_for_pair_with_road_fallback(combined, mode_ranges, component_of, road_kdtree, o[0], o[1], d[0], d[1])
                seq = set((r["mode_sequence"] or "").split(","))
                if r["total_km"] is None or seq - {"road", "rail"}:
                    continue
                per_country.setdefault(code, []).append(r["total_km"] / gc)
                all_ratios.append(r["total_km"] / gc)
            oi = combined.geokdtree.closest_idx(point=(o[0], o[1]))
            journey._evict_origin_cache(combined, oi)
    for code, vals in per_country.items():
        print(f"  {code}: median {statistics.median(vals):.2f} over {len(vals)} pairs")
    if all_ratios:
        print(f"  ALL: median {statistics.median(all_ratios):.3f}, mean {statistics.mean(all_ratios):.3f}, "
              f"p10 {np.percentile(all_ratios, 10):.2f}, p90 {np.percentile(all_ratios, 90):.2f} over {len(all_ratios)} pairs "
              f"(config.ROAD_CIRCUITY = {config.ROAD_CIRCUITY})")

    print("\n6. within-country means (great-circle km, x circuity) vs the old disk formula")
    for code in SHOW:
        area = by_code[code]["area_km2"]
        disk = postprocess.compute_self_distance(area)["road"] if area else None
        cells = []
        for a, b in country_points.WITHIN_ROLE_PAIRS:
            v = within[(code, a, b)]
            cells.append(f"{role_short[a]}-{role_short[b]} " + (f"{v['mean_gc_km'] * config.ROAD_CIRCUITY:6.0f}" if v["mean_gc_km"] else "  disk"))
        print(f"  {code}: " + "   ".join(cells) + f"   | old disk {disk}")
    print(f"\ntotal {time.time() - t0:.0f}s")


def country_points_rows():
    with open(config.WITHIN_COUNTRY_DISTANCES_CSV, newline="", encoding="utf-8") as f:
        return [
            {**r, "mean_gc_km": float(r["mean_gc_km"]) if r["mean_gc_km"] else None, "se_km": float(r["se_km"]) if r["se_km"] else None}
            for r in csv.DictReader(f)
        ]


if __name__ == "__main__":
    main()
