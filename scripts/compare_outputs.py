"""Compare two result CSVs of the same kind (by_class or by_role, plain or .csv.gz).

    python scripts/compare_outputs.py old.csv.gz new.csv [--top 15] [--tolerance 0.5]

Joins on the key columns present in both files (iso codes, roles, product_class) and reports how
many rows differ, the largest km and cost differences, and changed mode sequences. Use it to prove
that a recalculation of an old release matches (tolerance = km/EUR rounding) and, between
versions, to see what a change did. Exit code 1 when anything differs beyond the tolerance.
"""

import argparse
import sys

import pandas as pd

KEYS = ["origin_iso2", "destination_iso2", "origin_role", "destination_role", "product_class"]
NUMERIC = ["journey_total_km", "journey_total_cost_eur_per_tonne"]


def load(path):
    # keep_default_na=False: Namibia's ISO code "NA" is not a missing value
    return pd.read_csv(path, keep_default_na=False, na_values=[""], low_memory=False)


def compare(old, new, tolerance=0.5, top=15):
    keys = [k for k in KEYS if k in old.columns and k in new.columns]
    merged = old.merge(new, on=keys, how="outer", suffixes=("_old", "_new"), indicator=True)
    report = {
        "keys": keys,
        "only_old": int((merged["_merge"] == "left_only").sum()),
        "only_new": int((merged["_merge"] == "right_only").sum()),
    }
    both = merged[merged["_merge"] == "both"].copy()
    report["rows_compared"] = len(both)
    for col in NUMERIC:
        diff = (both[f"{col}_new"] - both[f"{col}_old"]).abs()
        both[f"{col}_diff"] = diff
        report[f"{col}_changed"] = int((diff > tolerance).sum())
        report[f"{col}_max_diff"] = float(diff.max()) if len(diff) else 0.0
    both["mode_changed"] = both["journey_mode_sequence_old"].fillna("") != both["journey_mode_sequence_new"].fillna("")
    report["mode_sequence_changed"] = int(both["mode_changed"].sum())
    worst = both.sort_values("journey_total_km_diff", ascending=False).head(top)
    return report, worst[[*keys, "journey_total_km_old", "journey_total_km_new", "journey_mode_sequence_old",
                          "journey_mode_sequence_new"]]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("old")
    parser.add_argument("new")
    parser.add_argument("--top", type=int, default=15)
    parser.add_argument("--tolerance", type=float, default=0.5, help="absolute km / EUR per tonne; default 0.5")
    args = parser.parse_args()
    report, worst = compare(load(args.old), load(args.new), args.tolerance, args.top)
    for k, v in report.items():
        print(f"{k}: {v}")
    if len(worst):
        print(f"\nlargest total_km differences:\n{worst.to_string(index=False)}")
    differs = (report["only_old"] or report["only_new"] or report["mode_sequence_changed"]
               or report["journey_total_km_changed"] or report["journey_total_cost_eur_per_tonne_changed"])
    sys.exit(1 if differs else 0)


if __name__ == "__main__":
    main()
