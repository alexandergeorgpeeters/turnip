"""Spike: the Ro-Ro ferry mode (ferry.py, journey.add_ferry_network, decision 0021) on the REAL graph.

(a) terminals: how many of the CSV's terminals entered the graph, which were dropped for having
    no road node of a real road network (config.FERRY_MIN_ROAD_COMPONENT_NODES) within
    config.FERRY_ROAD_CONNECT_MAX_KM, the terminal -> road
    distances (a long one means the coordinate or the road data needs a look), and the link count;
(b) chosen pairs under the chosen classes: mode sequence, km, cost and the crossings taken
    (origin cultivation point -> destination consumption point, the committed role points), incl.
    the pairs the mode exists for (GB-IE, IE-NL, DK-SE, MA-ES, TR-IT, TN-IT, GR-IT) and long hauls
    where a ferry must NOT take over (NG-AE, DE-CN);
(c) fixed links: whether a road path already joins the two ends of a strait (Denmark-Sweden,
    France-UK, Sicily-mainland), i.e. where the ferry duplicates a bridge or tunnel or where the road
    data lacks one.

Usage: python scripts/spike_ferry_routes.py [--classes normal_ambient,fresh_refrigerated] [--pairs GB-IE,MA-ES]
The first run after a change to ferry_routes.csv (or the ferry constants) rebuilds the graph cache,
~10-12 minutes. Needs the raster-derived role points; no full pipeline run.
"""

import argparse
import gc
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR.parent / "src"))
sys.path.insert(0, str(SCRIPTS_DIR))

import plot_product_class_comparison_figure as cmp_fig  # noqa: E402  (load_context)
import plot_product_journey_figure as pjf  # noqa: E402  (route_leg)
from transport import config, ferry, journey  # noqa: E402

DEFAULT_PAIRS = "GB-IE,IE-NL,IE-FR,NL-GB,FR-GB,DK-SE,SE-DE,MA-ES,ES-MA,TR-IT,TN-IT,GR-IT,IT-MT,NG-AE,DE-CN"
# (label, terminal name at one end, terminal name at the other end): ferry crossings whose two ends a
# road path may already join.
FIXED_LINK_CHECKS = [
    ("Helsingoer-Helsingborg (Oresund bridge)", "Helsingoer", "Helsingborg"),
    ("Rostock-Gedser / Puttgarden-Roedby (Great Belt, Fehmarn)", "Rostock", "Gedser"),
    ("Dover-Calais (Channel Tunnel)", "Dover", "Calais"),
    ("Villa San Giovanni-Messina (no fixed link)", "Villa San Giovanni", "Messina"),
    ("Algeciras-Tanger Med (none)", "Algeciras", "Tanger Med"),
]


def terminal_report(km_graph, terminals, links):
    combined, mode_ranges, component_of, hub_type_ranges = km_graph
    ferry_range = next((r for r in mode_ranges if r.mode == "ferry"), None)
    if ferry_range is None:
        print("(a) no ferry range in the graph: the cache was built without ferries")
        return {}
    k = ferry_range.end - ferry_range.start
    graph, nodes = combined.graph_object.graph, combined.nodes
    connector_start = ferry_range.start - k
    by_coord = {(t["lat"], t["lon"]): t["name"] for t in terminals}
    kept = {by_coord.get(tuple(nodes[ferry_range.start + i])): i for i in range(k)}
    dropped = [t["name"] for t in terminals if t["name"] not in kept]
    print(f"(a) {len(terminals)} terminals in the CSV, {k} in the graph, {len(dropped)} dropped for having no real road network within "
          f"{config.FERRY_ROAD_CONNECT_MAX_KM} km: {dropped}")
    road_km = {}
    for name, i in kept.items():
        connector = connector_start + i
        km = [w / config.CONNECTOR_CIRCUITY for v, w in graph[connector].items() if v != ferry_range.start + i]
        road_km[name] = km[0] if km else None
    far = sorted(((km, n) for n, km in road_km.items() if km is not None and km > 8), reverse=True)
    print(f"    terminal -> road node straight km: median {sorted(v for v in road_km.values() if v is not None)[len(road_km) // 2]:.1f}, "
          f"over 8 km: {[(n, round(km, 1)) for km, n in far]}")
    ferry_edges = sum(len(graph[ferry_range.start + i]) - 1 for i in range(k)) // 2
    print(f"    {ferry_edges} sailing links in the graph of {len(links)} in the CSV (a link needs both terminals kept)")
    return kept


def crossings(leg, name_of):
    """['Dover-Calais', ...] for the ferry segments of a leg (a segment can chain several links)."""
    out = []
    for seg in leg["segments"]:
        if seg["mode"] != "ferry":
            continue
        names = [name_of.get((round(lat, 4), round(lon, 4)), f"({lat:.2f},{lon:.2f})") for lat, lon in seg["coords"]]
        out.append("-".join(dict.fromkeys(names)))
    return out


def main(classes, pairs):
    ctx = cmp_fig.load_context()
    rp = ctx["role_points"]
    terminals, links = ferry.load_ferry_network()
    name_of = {(round(t["lat"], 4), round(t["lon"], 4)): t["name"] for t in terminals}
    print(f"ferry network: tiers {config.FERRY_TIERS}, circuity {config.FERRY_CIRCUITY}, "
          f"{config.TRANSFER_TIME_HOURS['ferry_terminal']} h per terminal, {config.MODE_SPEED_KMH['ferry']} km/h, "
          f"{config.MODE_MONEY_PER_TKM['ferry']} EUR/tkm")
    km_graph = journey.load_or_build_km_graph(ctx["port_list"], ctx["airport_list"], ctx["inland_port_list"])
    terminal_report(km_graph, terminals, links)
    del km_graph
    gc.collect()

    for cls in classes:
        factors = config.PRODUCT_CLASSES[cls]
        graph = journey.load_or_build_combined_graph(
            ctx["port_list"], ctx["airport_list"], ctx["inland_port_list"], cost_factors=factors
        )
        print(f"\n(b) {cls}")
        for a, b in pairs:
            leg = pjf.route_leg(
                *graph[:3], (rp[(a, "cultivation")]["lat"], rp[(a, "cultivation")]["lon"]),
                (rp[(b, "consumption")]["lat"], rp[(b, "consumption")]["lon"]), graph[3], factors,
            )
            r = leg["result"]
            ferries = crossings(leg, name_of)
            print(f"  {a}->{b}: {r['mode_sequence']:30s} {r['total_km']:>8,.0f} km (ferry {r['ferry_km']:>6,.0f})"
                  f"  ~{r['total_cost_eur_per_tonne']:>7,.0f} EUR/t  {ferries or ''}")
        if cls == classes[0]:
            print("\n(c) fixed links: road-only cost between the two terminals of a strait (a path exists = a bridge/tunnel/land route)")
            combined, mode_ranges, component_of, hub_type_ranges = graph
            for label, a, b in FIXED_LINK_CHECKS:
                ta = next((t for t in terminals if t["name"] == a), None)
                tb = next((t for t in terminals if t["name"] == b), None)
                if ta is None or tb is None:
                    print(f"  {label}: terminal missing from the CSV")
                    continue
                road_only = _road_only_km(combined, mode_ranges, component_of, ta, tb)
                print(f"  {label}: {road_only}")
        del graph
        gc.collect()


def _road_only_km(combined, mode_ranges, component_of, ta, tb):
    """Whether both terminals' nearest road nodes lie in one road-connected stretch that does not
    need the ferry: BFS over road nodes only (no connectors, no ferry, no sea)."""
    road = next(r for r in mode_ranges if r.mode == "road")
    graph = combined.graph_object.graph
    tree, index_map = journey.build_mode_kdtree(combined, mode_ranges, "road")

    def nearest_road(t):
        return index_map[tree.closest_idx(point=(t["lat"], t["lon"]))]

    start, goal = nearest_road(ta), nearest_road(tb)
    seen, stack = {start}, [start]
    while stack:
        u = stack.pop()
        if u == goal:
            return "road path EXISTS without the ferry (bridge, tunnel or land route in the road data)"
        for v in graph[u]:
            if v not in seen and road.start <= v < road.end:
                seen.add(v)
                stack.append(v)
    return "no road path without the ferry"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="The ferry mode on the real graph")
    parser.add_argument("--classes", default="normal_ambient,fresh_refrigerated")
    parser.add_argument("--pairs", default=DEFAULT_PAIRS)
    args = parser.parse_args()
    main(args.classes.split(","), [tuple(p.split("-")) for p in args.pairs.split(",")])
