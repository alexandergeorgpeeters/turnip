"""Diff our computed distances against Ecobalyse's published transports.json
for the countries that overlap, as a correctness sanity check (same formulas
should produce matching or near-matching numbers).

Requires data/external/transports.json (fetched from
https://raw.githubusercontent.com/MTES-MCT/ecobalyse/main/public/data/transports.json).

Usage: python scripts/validate_against_ecobalyse.py
"""

import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from transport import config, postprocess  # noqa: E402

AIR_ROAD_TOLERANCE_PCT = 1.0
SEA_TOLERANCE_PCT = 10.0


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def get_distance(nested, a, b):
    if a in nested and b in nested[a]:
        return nested[a][b]
    if b in nested and a in nested[b]:
        return nested[b][a]
    return None


def compare(ours_nested, ecobalyse_nested, our_codes):
    """Only compares pairs where both sides are real ISO codes present in our
    own resolved country list - this naturally excludes Ecobalyse's
    region-proxy pseudo-codes (REO, REE, "---", ...), since those never
    appear in our_codes."""
    codes = sorted(our_codes)
    rows = []
    for i, a in enumerate(codes):
        for b in codes[i + 1 :]:
            theirs = get_distance(ecobalyse_nested, a, b)
            if theirs is None:
                continue  # ecobalyse doesn't compute this pair at all
            ours = get_distance(ours_nested, a, b) or {}
            for mode in ("road", "air", "sea"):
                ov, tv = ours.get(mode), theirs.get(mode)
                if ov is None and tv is None:
                    continue
                pct_diff = None
                if ov is not None and tv is not None and tv != 0:
                    pct_diff = 100 * (ov - tv) / tv
                tolerance = SEA_TOLERANCE_PCT if mode == "sea" else AIR_ROAD_TOLERANCE_PCT
                flagged = (
                    (ov is None) != (tv is None)  # one null, other not
                    or (pct_diff is not None and abs(pct_diff) > tolerance)
                )
                rows.append(
                    {
                        "from": a,
                        "to": b,
                        "mode": mode,
                        "ours_km": ov,
                        "ecobalyse_km": tv,
                        "pct_diff": round(pct_diff, 2) if pct_diff is not None else None,
                        "flagged": flagged,
                    }
                )
    return rows


def report_self_distances(ecobalyse_nested, countries_lookup):
    """Informational only, not pass/fail: since our self-distance is now
    computed per-country from land area (see postprocess.compute_self_distance)
    rather than Ecobalyse's flat 500km constant, the two are not expected to
    match - this just prints the comparison for road/air (sea is null on
    both sides, nothing to compare there)."""
    print("\nself-distance (ours: area-based formula, ecobalyse: flat 500km) - informational only:")
    for code in ["FR"]:
        theirs = get_distance(ecobalyse_nested, code, code) or {}
        ours = postprocess.compute_self_distance(countries_lookup[code]["area_km2"])
        for mode in ("road", "air"):
            print(f"  {code} {mode}: ours={ours[mode]} ecobalyse={theirs.get(mode)}")


if __name__ == "__main__":
    if not config.ECOBALYSE_TRANSPORTS_JSON.exists():
        raise SystemExit(
            f"{config.ECOBALYSE_TRANSPORTS_JSON} not found - fetch it from "
            "https://raw.githubusercontent.com/MTES-MCT/ecobalyse/main/public/data/transports.json first"
        )
    if not config.DISTANCES_RAW_JSON.exists():
        raise SystemExit(f"{config.DISTANCES_RAW_JSON} not found - run the compute stage first")

    ecobalyse_nested = load_json(config.ECOBALYSE_TRANSPORTS_JSON)
    ours_nested = load_json(config.DISTANCES_RAW_JSON)

    countries_lookup = postprocess.load_countries_lookup()
    our_codes = set(countries_lookup.keys())

    rows = compare(ours_nested, ecobalyse_nested, our_codes)
    flagged = [r for r in rows if r["flagged"]]

    report_path = config.RAW_DIR / "ecobalyse_diff_report.csv"
    with open(report_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f, fieldnames=["from", "to", "mode", "ours_km", "ecobalyse_km", "pct_diff", "flagged"]
        )
        writer.writeheader()
        writer.writerows(rows)

    print(f"compared {len(rows)} (pair, mode) values across overlapping countries")
    print(f"flagged: {len(flagged)} ({100 * len(flagged) / len(rows):.1f}%)" if rows else "flagged: 0")
    print(f"full report written to {report_path}")
    if flagged:
        print("\nsample flagged rows:")
        for r in flagged[:10]:
            print(f"  {r['from']}-{r['to']} {r['mode']}: ours={r['ours_km']} ecobalyse={r['ecobalyse_km']} ({r['pct_diff']}%)")

    report_self_distances(ecobalyse_nested, countries_lookup)
