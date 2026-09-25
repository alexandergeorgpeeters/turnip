"""Diagnostic spike for the navigable-river whitelist (waterway.py, config.NAVIGABLE_RIVERS_CSV).

Run against the REAL HydroRIVERS data after editing data/raw/navigable_rivers.csv, and
before deleting the graph cache:

(a) resolves every whitelist anchor to its HydroRIVERS MAIN_RIV (the river system) and
    reports, per system, the discharge of the anchor reach, the reaches and km kept at
    the system's max_ord_flow and the bounding box - a wrong anchor shows up as a
    surprising box or a tiny km total; two rows resolving to one MAIN_RIV are flagged;
(b) compares the whitelist against the old discharge network (ORD_FLOW <= 4): km kept,
    km dropped, and the systems that are dropped on purpose (Niger, Congo, Nile,
    Syr Darya, ...) with their size, so it is visible what the whitelist removes;
(c) with --graph, builds the waterway GeoGraph from the whitelist and checks a few
    corridors that must stay connected (Rhine, Danube, Mississippi, Yangtze, Amazon,
    Parana, Volga).

Usage: python scripts/spike_waterway_whitelist.py [--graph]
(reads the ~1.3 GB shapefile a few times: a minute or two, not a pipeline run)
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

import geopy.distance  # noqa: E402

from transport import config, journey, waterway  # noqa: E402

# Systems the whitelist leaves out ON PURPOSE (label, lat, lon): rivers that pass the discharge
# filter but have little or no commercial freight, or seasonal/limited navigation.
DROPPED_ON_PURPOSE = [
    ("Niger at Niamey", 13.5, 2.1),
    ("Syr Darya at Kyzylorda", 44.85, 65.5),
    ("Nile at Khartoum", 15.6, 32.5),
    ("Congo at Kinshasa", -4.3, 15.3),
    ("Amu Darya at Termez", 37.25, 67.3),
    ("Zambezi at Tete", -16.15, 33.6),
]

# Corridors that must stay connected in the whitelist graph (label, (lat, lon), label, (lat, lon)).
CORRIDORS = [
    ("Rotterdam", (51.92, 4.48), "Duisburg (Rhine)", (51.45, 6.75)),
    ("Constanta", (44.18, 28.65), "Vienna (Danube)", (48.21, 16.37)),
    ("New Orleans", (29.95, -90.07), "St. Louis (Mississippi)", (38.63, -90.20)),
    ("Shanghai", (31.2, 121.5), "Wuhan (Yangtze)", (30.6, 114.3)),
    ("Belem", (-1.45, -48.5), "Manaus (Amazon)", (-3.13, -60.0)),
    ("Buenos Aires", (-34.6, -58.4), "Rosario (Parana)", (-32.95, -60.65)),
    ("Astrakhan", (46.35, 48.05), "Kazan (Volga)", (55.8, 49.1)),
]


def main(build_graph):
    import geopandas as gpd

    shp = config.HYDRORIVERS_SHP
    waterway.ensure_extracted()
    entries = waterway.load_navigable_rivers()
    print(f"{len(entries)} whitelist entries from {config.NAVIGABLE_RIVERS_CSV}")

    t0 = time.time()
    main_rivers = waterway.resolve_main_rivers(shp, entries)
    print(f"resolved anchors in {time.time() - t0:.0f}s")
    by_main = {}
    for system, main in main_rivers.items():
        by_main.setdefault(main, []).append(system)
    for main, systems in by_main.items():
        if len(systems) > 1:
            print(f"  NOTE: {systems} share MAIN_RIV {main} (one river system; the loosest max_ord_flow applies)")

    t0 = time.time()
    kept = waterway.filter_whitelisted_rivers(shp, entries, main_rivers)
    print(f"\nwhitelist keeps {len(kept):,} reaches ({time.time() - t0:.0f}s)")

    # km per system: LENGTH_KM is not in the filtered frame, so re-read it for the kept ids only
    lengths = gpd.read_file(shp, columns=["MAIN_RIV", "ORD_FLOW", "LENGTH_KM"], where="ORD_FLOW <= 5")
    limit = {}
    for e in entries:
        m = main_rivers[e["system"]]
        limit[m] = max(limit.get(m, 0), e["max_ord_flow"])
    lengths["limit"] = lengths["MAIN_RIV"].map(limit)
    print(f"\n{'system':34s} {'MAIN_RIV':>10s} {'ord<=':>5s} {'reaches':>8s} {'km':>8s}   bbox (lat, lon)")
    for e in entries:
        m = main_rivers[e["system"]]
        sel = lengths[(lengths["MAIN_RIV"] == m) & (lengths["ORD_FLOW"] <= e["max_ord_flow"])]
        if sel.empty:
            print(f"{e['system']:34s} {m:10d} {e['max_ord_flow']:5d} {'0':>8s}   (nothing kept - check the anchor)")
            continue
        b = sel.geometry.total_bounds
        print(f"{e['system']:34s} {m:10d} {e['max_ord_flow']:5d} {len(sel):8,d} {sel['LENGTH_KM'].sum():8,.0f}   "
              f"({b[1]:.0f}..{b[3]:.0f}, {b[0]:.0f}..{b[2]:.0f})")

    old = lengths[lengths["ORD_FLOW"] <= config.WATERWAY_MAX_ORD_FLOW]
    kept_km = lengths[lengths["limit"].notna() & (lengths["ORD_FLOW"] <= lengths["limit"])]["LENGTH_KM"].sum()
    print(f"\nold discharge network (ORD_FLOW <= {config.WATERWAY_MAX_ORD_FLOW}): {len(old):,} reaches, {old['LENGTH_KM'].sum():,.0f} km")
    print(f"whitelist network within it: {kept_km:,.0f} km ({100 * kept_km / old['LENGTH_KM'].sum():.0f}%)")

    print("\nsystems dropped on purpose (check they are NOT in the whitelist):")
    dropped = [{"system": n, "anchor_lat": la, "anchor_lon": lo, "max_ord_flow": 4} for n, la, lo in DROPPED_ON_PURPOSE]
    dmain = waterway.resolve_main_rivers(shp, dropped)
    for n, m in dmain.items():
        km = lengths[(lengths["MAIN_RIV"] == m)]["LENGTH_KM"].sum()
        print(f"  {n:28s} MAIN_RIV {m:10d} {'IN WHITELIST (!)' if m in limit else 'dropped':16s} {km:8,.0f} km at ORD_FLOW<=5")

    if build_graph:
        print("\nbuilding the whitelist waterway graph (from the cached GeoJSON if present)...")
        t0 = time.time()
        g = waterway.build_waterway_geograph(use_cache=False, selection="whitelist")
        print(f"  {len(g.nodes):,} nodes, {time.time() - t0:.0f}s")
        # scgraph deletes a real node when a query fails, so check the components first
        component_of = journey.compute_components(g.graph_object.graph)
        for a_name, a, b_name, b in CORRIDORS:
            if component_of[g.geokdtree.closest_idx(point=a)] != component_of[g.geokdtree.closest_idx(point=b)]:
                print(f"  {a_name} -> {b_name}: NOT CONNECTED")
                continue
            r = g.get_shortest_path(
                origin_node={"latitude": a[0], "longitude": a[1]},
                destination_node={"latitude": b[0], "longitude": b[1]},
                output_units="km", silent=True,
            )
            print(f"  {a_name} -> {b_name}: {r['length']:,.0f} km along the network (great circle {geopy.distance.distance(a, b).km:,.0f} km)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Diagnostics for the navigable-river whitelist")
    parser.add_argument("--graph", action="store_true", help="also build the graph and test corridors")
    main(parser.parse_args().graph)
