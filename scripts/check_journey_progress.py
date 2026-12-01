"""Check progress of an in-progress (or the last completed) journey-stage
run, without needing to watch its live terminal - reads how many unique
pairs are currently checkpointed in the relevant journeys_pairs jsonl file
against the total possible pairs, and prints the last completed run's timing
from data/raw/journey_run_stats.json if present.

Read-only - safe to run repeatedly from a second terminal while
`python scripts/run_pipeline.py --stage journey` is still running elsewhere.

Usage: python scripts/check_journey_progress.py                              # config.DEFAULT_PRODUCT_CLASS
       python scripts/check_journey_progress.py --product-class slow_ambient
       python scripts/check_journey_progress.py --legs roles --product-class fast_ambient   # role run of one class
       python scripts/check_journey_progress.py --legs roles --cultivation by-crop   # per-crop run (sharded)
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from transport import config, country_list, journey  # noqa: E402


def main_by_crop():
    """Per-crop role run: one checkpoint shard per origin country. The analytic
    total isn't known without loading the points, so this reports what is
    checkpointed (a line count per shard - no JSON parse, ~21M lines at full
    size) rather than a percentage."""
    shard_dir = config.CROP_ROLE_JOURNEYS_DIR
    shards = sorted(shard_dir.glob("*.jsonl")) if shard_dir.exists() else []
    if not shards:
        print(f"no shards in {shard_dir} - no per-crop run has started (or the folder was moved/deleted).")
        return
    total = 0
    for shard in shards:
        with open(shard, "rb") as f:
            total += sum(1 for line in f if line.strip())
    print(f"{total} pairs checkpointed across {len(shards)} shards (origin countries) in {shard_dir}")
    if config.JOURNEY_RUN_STATS_JSON.exists():
        with open(config.JOURNEY_RUN_STATS_JSON, encoding="utf-8") as f:
            print(f"last completed run: {json.dumps(json.load(f), indent=2)}")


def main(legs="centroid", product_class=None):
    n = len(country_list.load_countries())
    product_class = product_class or config.DEFAULT_PRODUCT_CLASS
    if legs == "roles":
        # ordered pairs a != b per leg, unordered for a same-role leg (P->P)
        total_pairs, jsonl = journey.expected_role_pair_count(n), config.CLASS_ROLE_JOURNEYS_PAIRS_JSONL[product_class]
    else:
        total_pairs, jsonl = n * (n - 1) // 2, config.CLASS_JOURNEYS_PAIRS_JSONL[product_class]

    if not jsonl.exists():
        print(f"{jsonl} does not exist yet - no run has started (or the file was moved/deleted).")
        return

    keys = set()
    with open(jsonl, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rec = json.loads(line)
                keys.add((rec["from"], rec["to"]))
    done = len(keys)
    pct = 100 * done / total_pairs if total_pairs else 0
    print(f"{done} / {total_pairs} unique pairs checkpointed ({pct:.1f}%)")

    if config.JOURNEY_RUN_STATS_JSON.exists():
        with open(config.JOURNEY_RUN_STATS_JSON, encoding="utf-8") as f:
            stats = json.load(f)
        print(f"last completed run: {json.dumps(stats, indent=2)}")
        if done < total_pairs:
            print("(if a run is CURRENTLY in progress, the stats above are from the PREVIOUS "
                  "completed run, not this one - they're only written when a run finishes)")
    else:
        print("no completed-run stats yet (journey_run_stats.json is only written when a run finishes).")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--legs", choices=["centroid", "roles"], default="centroid")
    parser.add_argument("--product-class", choices=list(config.PRODUCT_CLASSES), default=None)
    parser.add_argument("--cultivation", choices=["all-crops", "by-crop"], default="all-crops")
    args = parser.parse_args()
    if args.legs == "roles" and args.cultivation == "by-crop":
        main_by_crop()
    else:
        main(args.legs, args.product_class)
