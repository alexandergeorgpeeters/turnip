"""Check progress of an in-progress (or the last completed) journey-stage
run, without needing to watch its live terminal - reads how many unique
pairs are currently checkpointed in data/raw/journeys_pairs.jsonl against
the total possible pairs, and prints the last completed run's timing from
data/raw/journey_run_stats.json if present.

Read-only - safe to run repeatedly from a second terminal while
`python scripts/run_pipeline.py --stage journey` is still running elsewhere.

Usage: python scripts/check_journey_progress.py            # centroid run
       python scripts/check_journey_progress.py --legs roles  # cultivation/processing/consumption run
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from transport import config, country_list  # noqa: E402


def main(legs="centroid"):
    n = len(country_list.load_countries())
    if legs == "roles":
        # one journey per ordered country pair a != b for each role leg
        total_pairs, jsonl = len(config.ROLE_LEGS) * n * (n - 1), config.ROLE_JOURNEYS_PAIRS_JSONL
    else:
        total_pairs, jsonl = n * (n - 1) // 2, config.JOURNEYS_PAIRS_JSONL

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
    main(parser.parse_args().legs)
