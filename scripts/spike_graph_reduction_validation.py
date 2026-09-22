"""Small, representative (NOT full-run) validation of scgraph's built-in
GeoGraph.reduce() - efficiency plan item 3 ("graph reduction"). reduce()
bypasses degree-2 "pass-through" nodes (long OSM road/rail chains with no
real junction) by replacing them with shortcut edges to the nearest real
boundary node, while keeping node indices stable - get_shortest_path's
result path is transparently expanded back to the true, full node sequence.
See the plan file / README roadmap for the full mechanism, traced directly
from the installed scgraph source (graph_utils.py, graph_reducer.py).

This script:
1. Loads/builds the real combined graph (cached after first run).
2. Computes journey_for_pair results for a small representative sample of
   real country pairs - reusing the SAME 8-country origin set as
   spike_cached_shortest_path_validation.py for direct comparability -
   BEFORE calling reduce().
3. Times combined.reduce(iterations=-1) once (iterate to full convergence).
4. Re-computes the exact same pairs AFTER reduction, on the SAME combined
   object/process (this is the realistic scenario: build_combined_graph
   would call reduce() once, then serve the whole run from that one
   reduced object).
5. Compares every field (mode_sequence, all *_km, undecidable_reason) -
   not just total distance - since a reduced-graph bug could plausibly
   preserve total length while scrambling mode attribution.

Do NOT wire combined.reduce() into build_combined_graph/
load_or_build_combined_graph unless this reports zero mismatches.

Usage: python scripts/spike_graph_reduction_validation.py
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from transport import airports, country_list, journey, ports  # noqa: E402

SCRIPT_START = time.time()


def log(msg):
    print(f"[+{time.time() - SCRIPT_START:6.1f}s] {msg}")


# Same set used in spike_cached_shortest_path_validation.py, for direct
# comparability between the two spikes.
ORIGIN_CODES = ["FR", "DE", "FJ", "JP", "RU", "AU", "CA", "BR"]
N_DESTINATIONS = 40


def run_journeys(combined, mode_ranges, component_of, by_code, destination_codes):
    """{(origin_code, dest_code): result_dict} for every reachable pair in
    ORIGIN_CODES x destination_codes."""
    results = {}
    for origin_code in ORIGIN_CODES:
        origin = by_code[origin_code]
        for dest_code in destination_codes:
            if dest_code == origin_code:
                continue
            dest = by_code[dest_code]
            result = journey.journey_for_pair(
                combined, mode_ranges, component_of, origin["lat"], origin["lon"], dest["lat"], dest["lon"]
            )
            results[(origin_code, dest_code)] = result
    return results


def main():
    log("loading countries/ports/airports...")
    countries = country_list.load_countries()
    port_list = ports.load_ports(countries=countries)
    airport_list = airports.load_airports()

    log("loading/building combined graph (cached after first run)...")
    t0 = time.time()
    combined, mode_ranges, component_of, _hub_type_ranges = journey.load_or_build_combined_graph(port_list, airport_list)
    log(f"graph ready in {time.time() - t0:.1f}s: {len(combined.nodes)} nodes")

    import random

    by_code = {c["alpha_2"]: c for c in countries}
    random.seed(7)  # same seed as spike_cached_shortest_path_validation.py
    destination_codes = random.sample([c["alpha_2"] for c in countries], N_DESTINATIONS)

    log(f"computing {len(ORIGIN_CODES)} origins x {N_DESTINATIONS} destinations BEFORE reduce()...")
    t0 = time.time()
    before = run_journeys(combined, mode_ranges, component_of, by_code, destination_codes)
    before_time = time.time() - t0
    log(f"before-reduce compute time: {before_time:.2f}s ({len(before)} pairs attempted)")

    log("running combined.reduce(iterations=-1) (reduce to full convergence)...")
    t0 = time.time()
    combined.reduce(iterations=-1)
    reduce_time = time.time() - t0
    log(f"reduce() time: {reduce_time:.2f}s")

    log("computing the SAME pairs AFTER reduce()...")
    t0 = time.time()
    after = run_journeys(combined, mode_ranges, component_of, by_code, destination_codes)
    after_time = time.time() - t0
    log(f"after-reduce compute time: {after_time:.2f}s ({len(after)} pairs attempted)")

    log("=== summary ===")
    log(f"reduce() one-time cost: {reduce_time:.2f}s")
    log(f"compute time before: {before_time:.2f}s, after: {after_time:.2f}s, "
        f"speedup: {before_time / after_time if after_time else float('inf'):.2f}x")

    fields = ["mode_sequence", "road_km", "rail_km", "sea_km", "air_km", "transfer_km", "total_km", "undecidable_reason"]
    mismatches = []
    for key in before:
        b, a = before[key], after.get(key)
        if a is None:
            mismatches.append((key, "missing_after", b, a))
            continue
        for f in fields:
            bv, av = b.get(f), a.get(f)
            if f.endswith("_km") and bv is not None and av is not None:
                if abs(bv - av) > 0.5:
                    mismatches.append((key, f, bv, av))
            elif bv != av:
                mismatches.append((key, f, bv, av))

    log(f"correctness: compared {len(before)} pairs, {len(mismatches)} field mismatches")
    for m in mismatches[:20]:
        log(f"  MISMATCH {m[0]} field={m[1]}: before={m[2]!r} after={m[3]!r}")


if __name__ == "__main__":
    main()
