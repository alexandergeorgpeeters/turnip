"""Product-class diagnostic - builds the shared real-km graph once, then
applies each of config.PRODUCT_CLASSES's 6 generalized-cost bundles (urgency
x temperature) to it and compares routing on the same handful of real
country pairs, so you can SEE the cost bundles actually change which mode
gets picked, not just trust the numbers in config.py's comments. Run this
after any change to the generalized-cost parameters, mirroring
spike_graph_scale_check.py's role for the base graph.

Reports, per class, via the SAME journey.load_or_build_combined_graph every
real caller (including run_pipeline.py) uses - so this run also warms
config.COMBINED_GRAPH_CACHE_PKL for a subsequent real journey run, not just
an in-process demo:
  - ready time (the first class pays the real ~10-12 min cold build and
    writes the cache; every later class reads that same cache file and only
    pays for its own cheap in-memory rescale via journey.scale_combined_graph -
    seconds, not minutes. If a later class is slow too, that's the thing to
    investigate)
  - mode_sequence + total_km + total_cost_eur_per_tonne on a small set of
    real pairs chosen because a real-world shipper's product-class
    preference is well known for that route - so the DIRECTION of the
    class-driven shift is checkable against real logistics practice, not
    just "some numbers moved". Urgency and temperature are independent axes
    (doc sec 1.2), so at least one pair below isolates temperature alone
    (same urgency, ambient vs refrigerated) rather than only varying both
    together.

Usage: python scripts/spike_product_class_check.py
(builds the shared graph if not already cached - one-time ~10-12 min: the
same cost regardless of how many product classes you check, since the
expensive part happens exactly once now)
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from transport import airports, config, country_list, inland_ports, journey, ports  # noqa: E402

# (label, origin code, destination code, why this pair is a useful check)
PAIRS = [
    ("bulk grain route", "AR", "CN", "Argentina->China soybean/grain trade - real-world almost entirely bulk sea carrier"),
    ("fresh/air produce route", "KE", "NL", "Kenya->Netherlands cut flowers - a classic real air-freight perishables route"),
    ("frozen meat trade (temperature isolated)", "NZ", "GB",
     "New Zealand->UK lamb/dairy - compare slow_ambient vs slow_refrigerated here: same (low) urgency, only "
     "temperature differs, so the shift is purely the reefer surcharge, not VOT"),
    ("short-haul control", "FR", "DE", "adjacent countries - product class should matter less; a sanity check that classes don't break normal short routes"),
]


def main():
    countries = country_list.load_countries()
    by_code = {c["alpha_2"]: c for c in countries}
    port_list = ports.load_ports(countries=countries)
    airport_list = airports.load_airports()
    inland_port_list = inland_ports.load_inland_ports(existing_ports=port_list)
    print(f"{len(port_list)} ports, {len(inland_port_list)} inland ports, {len(airport_list)} airports\n")

    # Goes through the SAME load_or_build_combined_graph every real caller
    # uses (run_pipeline.py included) - the first call here builds the
    # shared real-km graph cold and writes it to config.COMBINED_GRAPH_CACHE_PKL
    # (so this run also warms the cache for a subsequent real journey run,
    # not just a one-off in-process demo); every later class in this loop
    # reads that same cache file (fast) and only pays for its own cheap
    # in-memory rescale (journey.scale_combined_graph).
    graphs = {}
    mode_ranges = component_of = hub_type_ranges = None
    for cls in config.PRODUCT_CLASSES:
        cost_factors = config.PRODUCT_CLASSES[cls]
        t0 = time.time()
        combined, mode_ranges, component_of, hub_type_ranges = journey.load_or_build_combined_graph(
            port_list, airport_list, inland_port_list, cost_factors
        )
        print(f"  {cls}: ready in {time.time() - t0:.1f}s ({len(combined.nodes)} nodes)")
        graphs[cls] = (combined, cost_factors)

    print("\nrouting comparison across classes (same country pair, different cost factors):")
    for label, origin_code, dest_code, why in PAIRS:
        o, d = by_code[origin_code], by_code[dest_code]
        print(f"\n{label}: {origin_code}->{dest_code} ({why})")
        for cls, (combined, cost_factors) in graphs.items():
            r = journey.journey_for_pair(
                combined, mode_ranges, component_of, o["lat"], o["lon"], d["lat"], d["lon"],
                cost_factors, hub_type_ranges,
            )
            print(f"  {cls:20s} {r['mode_sequence']!s:35s} total={r['total_km']}km "
                  f"cost={r['total_cost_eur_per_tonne']}EUR/t "
                  f"air={r['air_km']} sea={r['sea_km']} rail={r['rail_km']} waterway={r['waterway_km']}")


if __name__ == "__main__":
    main()
