"""Spike: routing_engine (CSR arrays + scipy Dijkstra) against the scgraph engine.

For each class and pair (origin cultivation point -> destination consumption point) this
routes the leg with RouteService (scgraph, the reference) and with the fast engine, and
prints cost, km, mode sequence for both, whether they agree, and the timings that decide
whether the webapp can drop the ~10 s rescale: building the FastGraph (once), pricing a
class (per parameter change), and one query from a new origin / a repeated origin.

Usage: python scripts/spike_fast_engine.py [--classes normal_ambient,fresh_refrigerated,bulk_ambient]
                                          [--pairs NG-AE,NG-SA,FR-AE,US-VN,BR-NL,IN-FR,CN-BR,AU-GB]
Needs the cached graph (data/raw/combined_graph_cache.pkl); no rasters, no geopandas.
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from transport import (  # noqa: E402
    airports, config, cost_model, country_list, country_points, inland_ports, journey, ports, route_service, routing_engine,
)


def main(classes, pairs):
    countries = country_list.load_countries()
    by_code = {c["alpha_2"]: c for c in countries}
    role_points = country_points.load_role_points()
    port_list = ports.load_ports(countries=countries)
    km_graph = journey.load_or_build_km_graph(port_list, airports.load_airports(), inland_ports.load_inland_ports(existing_ports=port_list))
    combined_km, mode_ranges, component_of, hub_type_ranges = km_graph
    service = route_service.RouteService(*km_graph, max_scaled=1)
    road_tree = service.road_kdtree

    t = time.time()
    fast = routing_engine.FastGraph(combined_km, mode_ranges, hub_type_ranges)
    print(f"FastGraph built in {time.time() - t:.1f} s ({fast.n:,} nodes, {len(fast.indices):,} edges)", flush=True)

    mismatches = 0
    for cls in classes:
        urgency, temperature = cls.split("_")
        bundle = cost_model.build_class_bundle(config.DEFAULT_COST_PARAMS, urgency, temperature)
        t = time.time()
        priced = routing_engine.PricedGraph(fast, bundle)
        print(f"\n{cls}: priced in {time.time() - t:.2f} s", flush=True)
        for a, b in pairs:
            start = (role_points[(a, "cultivation")]["lat"], role_points[(a, "cultivation")]["lon"])
            end = (role_points[(b, "consumption")]["lat"], role_points[(b, "consumption")]["lon"])
            area_a, area_b = by_code[a].get("area_km2"), by_code[b].get("area_km2")

            t = time.time()
            ref = service.route_leg(start, end, config.DEFAULT_COST_PARAMS, urgency, temperature, area_a, area_b)
            t_ref = time.time() - t

            t = time.time()
            got = journey.journey_for_pair_with_road_fallback(
                combined_km, mode_ranges, component_of, road_tree, *start, *end, cost_factors=bundle,
                hub_type_ranges=hub_type_ranges, area_a=area_a, area_b=area_b,
                journey_fn=routing_engine.journey_fn(priced, component_of, with_path=False),
            )
            t_new = time.time() - t
            t = time.time()
            journey.journey_for_pair_with_road_fallback(  # same origin again: tree already held
                combined_km, mode_ranges, component_of, road_tree, *start, *end, cost_factors=bundle,
                hub_type_ranges=hub_type_ranges, area_a=area_a, area_b=area_b,
                journey_fn=routing_engine.journey_fn(priced, component_of, with_path=False),
            )
            t_again = time.time() - t

            if not ref["ok"]:
                same = got["undecidable_reason"] is not None
                print(f"  {a}->{b}: scgraph {ref['reason']} | fast {got['undecidable_reason']}  {'OK' if same else 'MISMATCH'}", flush=True)
                mismatches += not same
                continue
            same = (
                abs(ref["total_cost_eur_per_tonne"] - got["total_cost_eur_per_tonne"]) <= 0.02
                and abs(ref["total_km"] - got["total_km"]) <= 0.5
                and ref["mode_sequence"] == got["mode_sequence"]
            )
            mismatches += not same
            print(f"  {a}->{b}: scgraph {ref['total_cost_eur_per_tonne']:>9,.2f} EUR/t {ref['total_km']:>9,.1f} km {ref['mode_sequence']:22s}"
                  f" | fast {got['total_cost_eur_per_tonne']:>9,.2f} EUR/t {got['total_km']:>9,.1f} km {got['mode_sequence']:22s}"
                  f" {'OK' if same else 'MISMATCH'}   [scgraph {t_ref:.1f} s | fast new origin {t_new:.2f} s, repeat {t_again:.3f} s]", flush=True)
    print(f"\n{mismatches} mismatches", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="fast routing engine vs scgraph")
    parser.add_argument("--classes", default="normal_ambient,fresh_refrigerated,bulk_ambient")
    parser.add_argument("--pairs", default="NG-AE,NG-SA,FR-AE,US-VN,BR-NL,IN-FR,CN-BR,AU-GB")
    args = parser.parse_args()
    main(args.classes.split(","), [tuple(p.split("-")) for p in args.pairs.split(",")])
