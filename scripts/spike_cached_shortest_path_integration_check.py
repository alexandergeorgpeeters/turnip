"""Small spot-check (NOT a full run) that the actual production entry point
(journey_for_pair_with_road_fallback, as called by compute_all_journeys) still
behaves correctly now that journey_for_pair uses algorithm_fn=
"cached_shortest_path" internally. Reuses the cached combined graph if
present (fast) or builds it (slow, one-time).

Usage: python scripts/spike_cached_shortest_path_integration_check.py
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from transport import airports, country_list, journey, ports  # noqa: E402

# Same pairs spot-checked earlier in the project (pre-algorithm-switch), so
# results are directly comparable against known-good prior output.
TEST_PAIRS = [
    ("US", "CN"), ("US", "DE"), ("CH", "FR"), ("CH", "AT"),
    ("FJ", "NZ"), ("MN", "RU"), ("AU", "NZ"),
]


def main():
    countries = country_list.load_countries()
    by_code = {c["alpha_2"]: c for c in countries}
    port_list = ports.load_ports(countries=countries)
    airport_list = airports.load_airports()

    t0 = time.time()
    combined, mode_ranges, component_of, _hub_type_ranges = journey.load_or_build_combined_graph(port_list, airport_list)
    print(f"graph ready in {time.time() - t0:.1f}s: {len(combined.nodes)} nodes")
    road_kdtree = journey.build_mode_kdtree(combined, mode_ranges, "road", component_of)

    print("\nspot-checking real pairs via journey_for_pair_with_road_fallback (production entry point):")
    t0 = time.time()
    for a_code, b_code in TEST_PAIRS:
        a, b = by_code[a_code], by_code[b_code]
        r = journey.journey_for_pair_with_road_fallback(
            combined, mode_ranges, component_of, road_kdtree, a["lat"], a["lon"], b["lat"], b["lon"]
        )
        if r["undecidable_reason"]:
            print(f"  {a_code}->{b_code}: UNDECIDABLE ({r['undecidable_reason']})")
        else:
            print(
                f"  {a_code}->{b_code}: {r['mode_sequence']} road={r['road_km']} rail={r['rail_km']} "
                f"sea={r['sea_km']} air={r['air_km']} total={r['total_km']}km"
            )
    print(f"\n{len(TEST_PAIRS)} pairs in {time.time() - t0:.2f}s total")


if __name__ == "__main__":
    main()
