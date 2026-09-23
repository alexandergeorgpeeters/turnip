"""Small (NOT full-run) timing + correctness validation of
journey.compute_all_journeys' workers>1 path - efficiency plan item 4
("multiprocessing"). Runs the REAL production entry point
(compute_all_journeys -> _init_worker/_compute_journeys_for_node_cluster) against
a small, representative subset of countries, so this exercises the actual
integration rather than a hand-rolled stand-in for it - same posture as the
other spike_*_validation.py scripts in this repo.

Writes to temporary jsonl files (config.JOURNEYS_PAIRS_JSONL is swapped out
for the duration of each run and restored after) - never touches the real
data/raw/journeys_pairs.jsonl.

Usage: python scripts/spike_multiprocessing_validation.py [workers]
(workers defaults to os.cpu_count())
"""

import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from transport import airports, config, country_list, journey, ports  # noqa: E402

SCRIPT_START = time.time()


def log(msg):
    print(f"[+{time.time() - SCRIPT_START:6.1f}s] {msg}")


# A deliberately varied, small subset - enough pairs (up to C(20,2)=190) to
# be a meaningful timing sample without approaching a full 30,135-pair run.
SUBSET_CODES = [
    "FR", "DE", "FJ", "JP", "RU", "AU", "CA", "BR",  # same core set used elsewhere
    "US", "CN", "GB", "IN", "ZA", "MX", "EG", "NZ", "CH", "AT", "MN", "MS",
]


def run(countries, ports_list, airports_list, workers, jsonl_path):
    jsonl_path.parent.mkdir(parents=True, exist_ok=True)
    if jsonl_path.exists():
        jsonl_path.unlink()
    original_path = config.JOURNEYS_PAIRS_JSONL
    config.JOURNEYS_PAIRS_JSONL = jsonl_path
    try:
        t0 = time.time()
        journey.compute_all_journeys(
            countries, ports_list, airports_list, resume=False, use_graph_cache=True, workers=workers
        )
        elapsed = time.time() - t0
    finally:
        config.JOURNEYS_PAIRS_JSONL = original_path
    return elapsed


def load_records(path):
    records = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rec = json.loads(line)
                records[(rec["from"], rec["to"])] = rec
    return records


def main():
    workers = int(sys.argv[1]) if len(sys.argv) > 1 else (os.cpu_count() or 4)
    log(f"using workers={workers}")

    log("loading countries/ports/airports...")
    all_countries = country_list.load_countries()
    countries = [c for c in all_countries if c["alpha_2"] in SUBSET_CODES]
    n_pairs = len(countries) * (len(countries) - 1) // 2
    log(f"{len(countries)} of {len(SUBSET_CODES)} requested codes found in the real country list ({n_pairs} pairs)")
    port_list = ports.load_ports(countries=all_countries)
    airport_list = airports.load_airports()

    log("warming the combined-graph cache first (shared by both runs below)...")
    journey.load_or_build_combined_graph(port_list, airport_list)

    seq_path = Path(tempfile.gettempdir()) / "spike_mp_sequential.jsonl"
    par_path = Path(tempfile.gettempdir()) / "spike_mp_parallel.jsonl"

    log("running SEQUENTIAL (workers=1)...")
    seq_time = run(countries, port_list, airport_list, 1, seq_path)
    log(f"sequential: {seq_time:.2f}s")

    log(f"running PARALLEL (workers={workers})...")
    par_time = run(countries, port_list, airport_list, workers, par_path)
    log(f"parallel: {par_time:.2f}s")

    speedup = seq_time / par_time if par_time else float("inf")
    log("=== summary ===")
    log(f"sequential: {seq_time:.2f}s, parallel (workers={workers}): {par_time:.2f}s, speedup: {speedup:.2f}x")
    log("(this subset is deliberately small - per-worker graph-cache-load overhead "
        "may dominate here even if a real ~30k-pair run would still benefit)")

    seq_records = load_records(seq_path)
    par_records = load_records(par_path)
    log(f"correctness: sequential wrote {len(seq_records)} records, parallel wrote {len(par_records)}")

    fields = ["mode_sequence", "road_km", "rail_km", "sea_km", "air_km", "transfer_km", "total_km", "undecidable_reason"]
    mismatches = []
    for key, seq_rec in seq_records.items():
        par_rec = par_records.get(key)
        if par_rec is None:
            mismatches.append((key, "missing_in_parallel", None, None))
            continue
        for f in fields:
            if seq_rec.get(f) != par_rec.get(f):
                mismatches.append((key, f, seq_rec.get(f), par_rec.get(f)))
    log(f"{len(mismatches)} field mismatches out of {len(seq_records)} records compared")
    for m in mismatches[:20]:
        log(f"  MISMATCH {m[0]} field={m[1]}: sequential={m[2]!r} parallel={m[3]!r}")

    seq_path.unlink(missing_ok=True)
    par_path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
