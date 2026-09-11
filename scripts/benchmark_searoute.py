"""Benchmark searoute's per-call latency before committing to the full
~30k-pair run, so we can pick serial vs. parallel execution.

Usage: python scripts/benchmark_searoute.py [--sample-size 150]
"""

import argparse
import random
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

import searoute  # noqa: E402

from transport import compute_distances, config  # noqa: E402

# A few known landlocked and island/archipelago countries, to make sure the
# sample stresses cases most likely to be slow or to raise exceptions -
# rather than relying on chance from a purely random sample.
LANDLOCKED = ["CH", "AT", "BO", "PY", "ML", "TD", "MN", "KZ", "HU", "CZ", "SK", "RW"]
ISLANDS = ["JP", "GB", "IS", "NZ", "MG", "LK", "CY", "MT", "FJ", "PH", "ID", "CU"]


def stratified_sample(countries, sample_size, seed=42):
    rng = random.Random(seed)
    by_code = {c["alpha_2"]: c for c in countries}

    pairs = set()
    landlocked_present = [c for c in LANDLOCKED if c in by_code]
    islands_present = [c for c in ISLANDS if c in by_code]

    for code in landlocked_present:
        other = rng.choice([c["alpha_2"] for c in countries if c["alpha_2"] != code])
        pairs.add(tuple(sorted((code, other))))
    for code in islands_present:
        other = rng.choice(islands_present + landlocked_present)
        if other != code:
            pairs.add(tuple(sorted((code, other))))

    all_codes = [c["alpha_2"] for c in countries]
    while len(pairs) < sample_size:
        a, b = rng.sample(all_codes, 2)
        pairs.add(tuple(sorted((a, b))))

    pairs = list(pairs)[:sample_size]
    return [(by_code[a], by_code[b]) for a, b in pairs]


def time_searoute_call(country_a, country_b):
    start = time.perf_counter()
    error = None
    try:
        searoute.searoute(
            [country_a["lon"], country_a["lat"]],
            [country_b["lon"], country_b["lat"]],
            units="km",
        )
    except Exception as e:  # noqa: BLE001 - just measuring/logging here
        error = f"{type(e).__name__}: {e}"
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

    cold_time, cold_error = time_searoute_call(*sample[0])
    print(f"cold call: {cold_time:.3f}s" + (f" (error: {cold_error})" if cold_error else ""))

    warm_times = []
    errors = []
    for a, b in sample[1:]:
        t, error = time_searoute_call(a, b)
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
