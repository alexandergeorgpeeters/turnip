"""S3: small-scale integration spike on the REAL assembled unified journey
graph (world_highways + world_railways + marnet + a synthetic large-airport
complete graph, merged via real World Port Index ports and OurAirports
large airports) - before committing to the full 246-country run.

Confirms:
- The graph actually builds in reasonable time/memory.
- "Port selection emerges naturally" - hand-picked pairs route through
  plausible hubs without any manual port curation.
- decompose_path_km's totals reconcile (transfer bucket near-zero).

Usage: python scripts/spike_journey_integration.py
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from transport import airports, journey, ports  # noqa: E402

# (label, lat, lon) - real country centroids from country_list.csv, plus a
# couple of specific well-known city points for readability.
TEST_PAIRS = [
    ("USA centroid", (38.0, -97.0), "China centroid", (35.0, 105.0)),
    ("USA centroid", (38.0, -97.0), "Germany centroid", (51.0, 9.0)),
    ("Switzerland centroid", (47.0, 8.0), "France centroid", (46.0, 2.0)),
    ("Switzerland centroid", (47.0, 8.0), "Austria centroid", (47.33, 13.33)),
    ("Fiji centroid", (-18.0, 178.0), "New Zealand centroid", (-41.0, 174.0)),
    ("Mongolia centroid", (46.86, 103.84), "Russia centroid", (60.0, 100.0)),
]


def main():
    print("loading port/airport data...")
    port_list = ports.load_ports()
    airport_list = airports.load_airports()
    print(f"  {len(port_list)} ports, {len(airport_list)} airports")

    print("\nbuilding combined graph (this loads world_highways, world_railways, marnet - may take a minute)...")
    t0 = time.time()
    combined, mode_ranges, component_of, _hub_type_ranges = journey.build_combined_graph(port_list, airport_list)
    build_time = time.time() - t0
    print(f"  built in {build_time:.1f}s: {len(combined.nodes)} total nodes")
    for r in mode_ranges:
        print(f"    {r.mode}: [{r.start}, {r.end}) = {r.end - r.start} nodes")

    print("\nrunning test pairs...")
    for label_a, coord_a, label_b, coord_b in TEST_PAIRS:
        t0 = time.time()
        result = journey.journey_for_pair(combined, mode_ranges, component_of, *coord_a, *coord_b)
        dt = time.time() - t0
        print(f"\n  {label_a} -> {label_b} ({dt:.2f}s):")
        if result["undecidable_reason"]:
            print(f"    UNDECIDABLE: {result['undecidable_reason']}")
        else:
            print(f"    mode_sequence: {result['mode_sequence']}")
            print(f"    road={result['road_km']}km rail={result['rail_km']}km "
                  f"sea={result['sea_km']}km air={result['air_km']}km "
                  f"transfer={result['transfer_km']}km total={result['total_km']}km")


if __name__ == "__main__":
    main()
