"""Spike: route_service on the real graph - geometry, stops and cost breakdown for a few pairs.

Routes each pair (origin cultivation point -> destination consumption point, the
committed role points) under the chosen classes with route_service.RouteService, the
engine the webapp uses, and prints timing, mode sequence, km, cost, the money/time
split, hub stops and the size of the drawn geometry. RouteService raises if a leg's
breakdown does not add up to the journey's own cost, so a clean run is that check on
real routes. Optional --edit changes one cost parameter (e.g. transfer_hours.sea_port=0)
and prints the same legs again, to see the recalculation.

Usage: python scripts/spike_route_service.py [--classes normal_ambient,fresh_refrigerated]
                                             [--pairs NG-AE,NG-SA,US-VN] [--edit transfer_hours.sea_port=0]
Needs the cached graph (data/raw/combined_graph_cache.pkl); no rasters, no geopandas.
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from transport import airports, config, country_list, country_points, inland_ports, journey, ports, route_service  # noqa: E402


def parse_edit(text):
    """'transfer_hours.sea_port=0' -> {"transfer_hours": {"sea_port": 0.0}}; 'road_free_hours=8' -> {"road_free_hours": 8.0}."""
    key, value = text.split("=")
    name, _, sub = key.partition(".")
    return {name: {sub: float(value)}} if sub else {name: float(value)}


def describe(label, leg, seconds):
    if not leg["ok"]:
        print(f"  {label}: {leg['reason']}  ({seconds:.1f} s)", flush=True)
        return
    b = leg["breakdown"]
    points = sum(len(s["coords"]) for s in leg["segments"])
    print(f"  {label}: {leg['mode_sequence']:24s} {leg['total_km']:>8,.0f} km {leg['hours']:>6,.0f} h "
          f"{leg['total_cost_eur_per_tonne']:>8,.0f} EUR/t (money {b['money']:,.0f} + time {b['time']:,.0f}; "
          f"hub waits {b['transfer']['cost']:,.0f})  {points} polyline points  ({seconds:.1f} s)", flush=True)
    for stop in leg["stops"]:
        print(f"      hub {stop['hub_type']:8s} {stop['from_mode']}->{stop['to_mode']} at "
              f"({stop['lat']:.2f}, {stop['lon']:.2f}) {stop['hours']:.0f} h", flush=True)


def main(classes, pairs, edit):
    countries = country_list.load_countries()
    by_code = {c["alpha_2"]: c for c in countries}
    role_points = country_points.load_role_points()
    port_list = ports.load_ports(countries=countries)
    t0 = time.time()
    km_graph = journey.load_or_build_km_graph(port_list, airports.load_airports(), inland_ports.load_inland_ports(existing_ports=port_list))
    service = route_service.RouteService(*km_graph)
    print(f"graph + kd-tree ready in {time.time() - t0:.0f} s", flush=True)

    variants = [("defaults", config.DEFAULT_COST_PARAMS)]
    if edit:
        variants.append((f"edited {edit}", config.DEFAULT_COST_PARAMS.from_dict(parse_edit(edit), config.DEFAULT_COST_PARAMS)))
    for title, params in variants:
        for cls in classes:
            urgency, temperature = cls.split("_")
            print(f"\n{title} / {cls}", flush=True)
            for a, b in pairs:
                start = (role_points[(a, "cultivation")]["lat"], role_points[(a, "cultivation")]["lon"])
                end = (role_points[(b, "consumption")]["lat"], role_points[(b, "consumption")]["lon"])
                t = time.time()
                leg = service.route_leg(start, end, params, urgency, temperature,
                                        by_code[a].get("area_km2"), by_code[b].get("area_km2"))
                describe(f"{a}->{b}", leg, time.time() - t)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="route_service on the real graph")
    parser.add_argument("--classes", default="normal_ambient,fresh_refrigerated")
    parser.add_argument("--pairs", default="NG-AE,NG-SA,FR-AE,US-VN")
    parser.add_argument("--edit", default=None, help="one parameter edit, e.g. transfer_hours.sea_port=0")
    args = parser.parse_args()
    main(args.classes.split(","), [tuple(p.split("-")) for p in args.pairs.split(",")], args.edit)
