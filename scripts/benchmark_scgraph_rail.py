"""Benchmark rail_graph.rail_distance_km's per-call latency before
committing to the full ~30k-pair run, so we can pick serial vs. parallel
execution (mirrors benchmark_searoute.py's approach and decision gate).

Usage: python scripts/benchmark_scgraph_rail.py [--sample-size 150]
"""

import argparse
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from transport import compute_distances, rail_graph  # noqa: E402

# Reuse the same stratified-sample helper searoute's benchmark uses.
from benchmark_searoute import stratified_sample  # noqa: E402


def time_rail_call(country_a, country_b):
    start = time.perf_counter()
    _, error = rail_graph.rail_distance_km(country_a, country_b)
    return time.perf_counter() - start, error


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample-size", type=int, default=150)
    args = parser.parse_args()

    countries = compute_distances.load_countries()
    n = len(countries)
    total_pairs = n * (n - 1) // 2
    print(f"{n} countries -> {total_pairs} total pairs to compute in the full run")

    sample = stratified_sample(countries, args.sample_size)
    print(f"timing {len(sample)} sample pairs...")

    cold_time, cold_error = time_rail_call(*sample[0])
    print(f"cold call (includes ~3-5s geograph load): {cold_time:.3f}s" + (f" (error: {cold_error})" if cold_error else ""))

    warm_times = []
    errors = []
    for a, b in sample[1:]:
        t, error = time_rail_call(a, b)
        warm_times.append(t)
        if error:
            errors.append((a["alpha_2"], b["alpha_2"], error))

    mean_t = statistics.mean(warm_times)
    median_t = statistics.median(warm_times)
    p95_t = statistics.quantiles(warm_times, n=20)[18] if len(warm_times) >= 20 else max(warm_times)

    print(f"\nwarm calls: n={len(warm_times)}")
    print(f"  mean:   {mean_t:.4f}s")
    print(f"  median: {median_t:.4f}s")
    print(f"  p95:    {p95_t:.4f}s")
    print(f"  errors: {len(errors)}/{len(warm_times)} ({100 * len(errors) / len(warm_times):.1f}%)")
    if errors:
        print("  sample errors:")
        for a, b, err in errors[:5]:
            print(f"    {a}-{b}: {err}")

    extrapolated_serial = cold_time + total_pairs * mean_t
    print(f"\nextrapolated full-run serial time: {extrapolated_serial / 60:.1f} min")
    print("decision gate: <~30-45 min -> serial; ~45min-3hr -> parallelize (ProcessPoolExecutor)")
