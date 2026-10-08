"""Score the model's km per mode against the PEFCR Feed / FeedPrint / AFP7 reference distances.

Every reference row is routed live on the real graph (origin cultivation point -> destination
consumption point, class bulk_ambient) and compared by km per mode; the error is split into mode
choice (a cost parameter can change it) and geometry (it cannot). Prints the score per source and
row kind for all / calibration / holdout lanes, the sea-km ratio, and the worst lanes, writes the lane
table to data/validation/reference_last_report.csv and appends a row (`ref:` columns) to
data/validation/history.csv. Method: docs/explanation/validation.md, decision 0022. Needs the cached
graph data/raw/combined_graph_cache.pkl; about a minute after the graph load.

Usage: python scripts/validate_reference.py [--params data/params/candidate_a.csv]
           [--edit transfer_hours.sea_port=24] [--pairs BR-NL,HU-BE] [--sources PEFCR,FeedPrint]
           [--kinds sea_only,domestic] [--label text] [--no-history]
"""

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import validate_model  # noqa: E402  (live_service)
from transport import config, observed, reference, validation  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
REPORT_CSV = observed.VALIDATION_DIR / "reference_last_report.csv"


def fmt(table):
    return table.to_string(float_format=lambda v: f"{v:,.2f}")


def main(args):
    lanes = reference.comparable_journeys(reference.load_reference())
    if args.sources:
        lanes = lanes[lanes["source"].isin(args.sources.split(","))]
    if args.kinds:
        lanes = lanes[lanes["row_kind"].isin(args.kinds.split(","))]
    if args.pairs:
        wanted = {tuple(p.split("-")) for p in args.pairs.split(",")}
        lanes = lanes[[(o, d) in wanted for o, d in zip(lanes["origin"], lanes["destination"])]]
    lanes = reference.add_split(lanes)

    base = config.load_cost_params(args.params) if args.params else config.DEFAULT_COST_PARAMS
    params = validation.parse_edits(args.edit, base)
    service, role_points, areas, tqdm = validate_model.live_service()
    predictions = reference.predict_live(
        service, lanes, params, role_points, areas, progress=lambda it, total: tqdm(it, total=total, desc="lanes"))
    scored = reference.score_lanes(lanes, predictions)
    print(f"\nrouted {len(scored)} of {len(lanes)} lanes (params {validation.params_fingerprint(params)})")

    heads = {}
    for name, part in (("all", scored), ("calibration", scored[scored["split"] == "calibration"]), ("holdout", scored[scored["split"] == "holdout"])):
        table = reference.score_table(part)
        heads[name] = reference.headline(table)
        print(f"\n== {name}: error = share of reference km on the wrong mode, split into mode choice and geometry; "
              f"floor = what a single route cannot avoid; d_* = mean model - reference km ==\n{fmt(table)}")
        print("headline (mean over cells with >= %d lanes): %s" % (
            reference.MIN_CELL_LANES, ", ".join(f"{k} {v:.3f}" for k, v in heads[name].items())))
    print("\n== sea_only rows: model sea km / reference port-to-port sea km ==\n" + fmt(reference.sea_geometry(scored)))
    for bucket in ("mode_choice", "geometry"):
        print(f"\n== worst {bucket} lanes ==\n" + fmt(reference.worst_lanes(scored, bucket)))

    scored.to_csv(REPORT_CSV, index=False, float_format="%.3f")
    if not args.no_history:
        row = {"label": args.label, "predictions": "reference", "git": validation.git_state(),
               "params": validation.params_fingerprint(params), "edits": ";".join(args.edit or []),
               "params_file": Path(args.params).name if args.params else "", "lanes": len(scored)}
        for split, head in heads.items():
            key = "ref:ALL" if split == "all" else f"ref:{split}"
            row[key] = round(head.get("error", float("nan")), 4)
        row["ref:mode_choice"] = round(heads["all"].get("mode_choice", float("nan")), 4)
        row["ref:geometry"] = round(heads["all"].get("geometry", float("nan")), 4)
        for (source, kind), value in reference.score_table(scored)["error"].items():
            row[f"ref:{source}:{kind}"] = round(value, 4)
        validation.append_history(row)
        print(f"\nappended a row to {validation.HISTORY_CSV.relative_to(ROOT)}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Score the model's km per mode against the reference distances")
    parser.add_argument("--params", default=None, help="CSV of cost parameters (only the keys it changes)")
    parser.add_argument("--edit", action="append", default=None, help="cost parameter edit, e.g. transfer_hours.sea_port=24")
    parser.add_argument("--pairs", default=None, help="only these lanes, e.g. BR-NL,HU-BE (origin-destination)")
    parser.add_argument("--sources", default=None, help="comma-separated: PEFCR, FeedPrint, AFP7")
    parser.add_argument("--kinds", default=None, help="comma-separated row kinds")
    parser.add_argument("--label", default="")
    parser.add_argument("--no-history", action="store_true")
    main(parser.parse_args())
