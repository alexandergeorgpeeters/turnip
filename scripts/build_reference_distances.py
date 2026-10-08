"""Workbook of reference transport distances -> data/validation/reference_distances.csv.

Reads data/validation/Feedprint/Transport_distances_PEFCR+Feedprint+AFP7.xlsx (sheet "Transport
distances"; needs openpyxl, a dev dependency), fixes the codes that are not ISO 2 (reference.CODE_FIXES),
classifies each row (reference.row_kind) and marks the rows that are not scored:
  zero        a pair without any km
  copy_of_NG  Niger's sea-only rows, which repeat Nigeria's figures (Niger is landlocked)
Method and the code judgments: docs/decisions/0022-reference-distance-comparator.md.

Usage: python scripts/build_reference_distances.py [--workbook path] [--out path]
"""

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from transport import country_list, country_points, reference  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
WORKBOOK = ROOT / "data" / "validation" / "Feedprint" / "Transport_distances_PEFCR+Feedprint+AFP7.xlsx"
SHEET = "Transport distances"
SOURCES = {"PEFCR": "PEFCR", "FeedPrint": "FeedPrint", "AFP7 distance": "AFP7"}


def read_rows(path):
    from openpyxl import load_workbook

    sheet = load_workbook(path, read_only=True, data_only=True)[SHEET]
    rows = [r for r in sheet.iter_rows(min_row=2, values_only=True) if r[1]]
    out = []
    for name_o, code_o, name_d, code_d, truck, train, barge, sea, source in (r[:9] for r in rows):
        o, d = reference.fix_code(code_o), reference.fix_code(code_d)
        km = [float(v or 0) for v in (truck, train, barge, sea)]
        kind = reference.row_kind(*km, domestic=(o == d))
        exclude = "zero" if kind == "zero" else ""
        if "NE" in (o, d) and kind == "sea_only":
            exclude = "copy_of_NG"
        out.append({
            "origin": o, "destination": d, "truck_km": km[0], "train_km": km[1], "inland_ship_km": km[2],
            "sea_km": km[3], "source": SOURCES[source], "row_kind": kind,
            "origin_raw": f"{code_o} {name_o}", "destination_raw": f"{code_d} {name_d}", "exclude": exclude,
        })
    return pd.DataFrame(out)


def main(args):
    df = read_rows(args.workbook)
    known = {c["alpha_2"] for c in country_list.load_countries()}
    points = country_points.load_role_points()
    codes = set(df["origin"]) | set(df["destination"])
    bad = sorted(c for c in codes if c not in known or (c, "cultivation") not in points or (c, "consumption") not in points)
    if bad:
        sys.exit(f"codes without a country or role points: {bad}; add them to reference.CODE_FIXES")
    df.to_csv(args.out, index=False)
    print(f"{len(df)} rows, {len(codes)} countries -> {Path(args.out).relative_to(ROOT)}")
    print(df.groupby(["row_kind", "source"]).size().unstack(fill_value=0).to_string())
    print("excluded:", df["exclude"][df["exclude"] != ""].value_counts().to_dict())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build data/validation/reference_distances.csv from the workbook")
    parser.add_argument("--workbook", default=str(WORKBOOK))
    parser.add_argument("--out", default=str(reference.REFERENCE_CSV))
    main(parser.parse_args())
