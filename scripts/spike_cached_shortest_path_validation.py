"""Small, representative (NOT full-run) validation of cached_shortest_path
vs bidirectional_dijkstra, using REAL country centroids and real off-graph
queries - the previous attempt (see spike_journey_efficiency.py) used
on-graph synthetic points and hit unexplained environment noise, so this
repeats it more carefully: multiple trials (to catch noise directly, not
just note its absence), a correctness check (do both algorithms actually
agree on distance?), and a deliberately small destination sample per origin
rather than the full 246-country matrix.

Usage: python scripts/spike_cached_shortest_path_validation.py
"""

import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from transport import airports, country_list, journey, ports  # noqa: E402

SCRIPT_START = time.time()


def log(msg):
    print(f"[+{time.time() - SCRIPT_START:6.1f}s] {msg}")


# A deliberately varied set of real origins: well-connected (FR, DE),
# island/remote (FJ, JP), geographically lopsided/centroid-far-from-coast
# (RU, AU, CA, BR) - the kind of pairs most likely to expose edge-case
# timing or correctness differences.
ORIGIN_CODES = ["FR", "DE", "FJ", "JP", "RU", "AU", "CA", "BR"]
N_DESTINATIONS = 40  # representative sample, not the full 245
N_TRIALS = 3  # repeated trials per algorithm, to directly catch noise this time


def main():
    log("loading countries/ports/airports...")
    countries = country_list.load_countries()
    port_list = ports.load_ports(countries=countries)
    airport_list = airports.load_airports()

    log("loading/building combined graph (cached after first run)...")
    t0 = time.time()
    combined, mode_ranges, component_of, _hub_type_ranges = journey.load_or_build_combined_graph(port_list, airport_list)
    log(f"graph ready in {time.time() - t0:.1f}s: {len(combined.nodes)} nodes")

    by_code = {c["alpha_2"]: c for c in countries}
    random.seed(7)
    destination_codes = random.sample([c["alpha_2"] for c in countries], N_DESTINATIONS)

    all_bd_times, all_csp_times = [], []
    mismatches = []
    total_compared = 0

    for origin_code in ORIGIN_CODES:
        origin = by_code[origin_code]

        bd_trial_times, csp_trial_times = [], []
        bd_results, csp_results = {}, {}

        for trial in range(N_TRIALS):
            t0 = time.time()
            for dest_code in destination_codes:
                if dest_code == origin_code:
                    continue
                dest = by_code[dest_code]
                origin_idx = combined.geokdtree.closest_idx(point=(origin["lat"], origin["lon"]))
                dest_idx = combined.geokdtree.closest_idx(point=(dest["lat"], dest["lon"]))
                if component_of[origin_idx] != component_of[dest_idx]:
                    continue
                try:
                    r = combined.get_shortest_path(
                        origin_node={"latitude": origin["lat"], "longitude": origin["lon"]},
                        destination_node={"latitude": dest["lat"], "longitude": dest["lon"]},
                        output_units="km",
                        algorithm_fn="bidirectional_dijkstra",
                        output_path=True,
                        silent=True,
                    )
                    totals = journey.decompose_path_km(combined, r["path"], mode_ranges)
                    bd_results[dest_code] = round(sum(totals.values()), 1)
                except Exception:
                    pass
            bd_trial_times.append(time.time() - t0)

            t0 = time.time()
            for dest_code in destination_codes:
                if dest_code == origin_code:
                    continue
                dest = by_code[dest_code]
                origin_idx = combined.geokdtree.closest_idx(point=(origin["lat"], origin["lon"]))
                dest_idx = combined.geokdtree.closest_idx(point=(dest["lat"], dest["lon"]))
                if component_of[origin_idx] != component_of[dest_idx]:
                    continue
                try:
                    r = combined.get_shortest_path(
                        origin_node={"latitude": origin["lat"], "longitude": origin["lon"]},
                        destination_node={"latitude": dest["lat"], "longitude": dest["lon"]},
                        output_units="km",
                        algorithm_fn="cached_shortest_path",
                        output_path=True,
                        silent=True,
                    )
                    totals = journey.decompose_path_km(combined, r["path"], mode_ranges)
                    csp_results[dest_code] = round(sum(totals.values()), 1)
                except Exception:
                    pass
            csp_trial_times.append(time.time() - t0)

        all_bd_times.extend(bd_trial_times)
        all_csp_times.extend(csp_trial_times)

        for dest_code in bd_results:
            total_compared += 1
            if dest_code in csp_results and abs(bd_results[dest_code] - csp_results[dest_code]) > 0.5:
                mismatches.append((origin_code, dest_code, bd_results[dest_code], csp_results[dest_code]))

        log(
            f"{origin_code}: bidirectional_dijkstra trials={[f'{t:.2f}s' for t in bd_trial_times]}, "
            f"cached_shortest_path trials={[f'{t:.2f}s' for t in csp_trial_times]}, "
            f"{len(bd_results)} reachable of {N_DESTINATIONS - 1}"
        )

    log("=== summary ===")
    log(f"bidirectional_dijkstra: min={min(all_bd_times):.2f}s max={max(all_bd_times):.2f}s "
        f"mean={sum(all_bd_times)/len(all_bd_times):.2f}s (n={len(all_bd_times)} trials)")
    log(f"cached_shortest_path:   min={min(all_csp_times):.2f}s max={max(all_csp_times):.2f}s "
        f"mean={sum(all_csp_times)/len(all_csp_times):.2f}s (n={len(all_csp_times)} trials)")
    speedup = (sum(all_bd_times) / len(all_bd_times)) / (sum(all_csp_times) / len(all_csp_times))
    log(f"mean speedup: {speedup:.2f}x")
    bd_spread = max(all_bd_times) / min(all_bd_times) if min(all_bd_times) > 0 else float("inf")
    csp_spread = max(all_csp_times) / min(all_csp_times) if min(all_csp_times) > 0 else float("inf")
    log(f"timing spread (max/min) - bidirectional_dijkstra: {bd_spread:.1f}x, cached_shortest_path: {csp_spread:.1f}x "
        f"(large spread here would flag the same noise seen previously)")

    log(f"correctness: compared {total_compared} pairs, {len(mismatches)} mismatches (>0.5km difference)")
    for m in mismatches[:10]:
        log(f"  MISMATCH {m[0]}->{m[1]}: bidirectional_dijkstra={m[2]}km cached_shortest_path={m[3]}km")


if __name__ == "__main__":
    main()
