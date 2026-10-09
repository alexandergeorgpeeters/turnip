"""Sweep cost parameters and score each setting against observed EU import trade.

Routes the biggest observed lanes live (route_service, the fast engine) under every combination of
the --grid values and reports dominant-mode agreement per setting, on the calibration lanes and on
the holdout lanes (partners the choice was not made on). It tells which parameters the observed
modal split can actually distinguish, and how far a parameter can move before the score drops; it
does not change the parameter registry. Method: docs/explanation/validation.md.

Usage: python scripts/validate_sweep.py --grid transfer_hours.sea_port=24,48,96 --grid speed_kmh.sea=26,32,38
           [--top 40] [--classes slow_ambient,medium_refrigerated] [--label sea_side]
           [--params data/params/candidate_a.csv]   (sweep around that set instead of the defaults)
Each setting costs about a minute at --top 40 (four classes); the graph is loaded once. Writes
data/validation/sweep_<label>.csv (label defaults to the grid's parameter names).
"""

import argparse
import itertools
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import validate_model  # noqa: E402  (load_lanes, live_service)
from transport import config, observed, validation  # noqa: E402


def parse_grid(specs):
    """['transfer_hours.sea_port=24,48', 'speed_kmh.sea=26,32'] -> ({name: [values]}, cross product as edit lists)."""
    axes = {}
    for spec in specs:
        key, values = spec.split("=")
        axes[key] = [v for v in values.split(",")]
    combos = [dict(zip(axes, combo)) for combo in itertools.product(*axes.values())]
    return axes, combos


def main(args):
    axes, combos = parse_grid(args.grid)
    lanes = validate_model.load_lanes(args.comext, args.years, args.coverage, args.holdout_fraction)
    if args.classes:
        lanes = lanes[lanes["product_class"].isin(args.classes.split(","))]
    lanes = lanes.sort_values("tonnes", ascending=False).groupby("product_class").head(args.top)
    service, role_points, areas, tqdm = validate_model.live_service()
    print(f"\n{len(combos)} settings x {len(lanes)} lanes ({(lanes['split'] == 'holdout').sum()} holdout)", flush=True)

    base = config.load_cost_params(args.params) if args.params else config.DEFAULT_COST_PARAMS
    rows, dumps = [], []
    for combo in tqdm(combos, desc="settings"):
        params = validation.parse_edits([f"{k}={v}" for k, v in combo.items()], base)
        t0 = time.time()
        predictions = validation.predict_live(service, lanes, params, role_points, areas)
        row = {**combo, "seconds": round(time.time() - t0)}
        for split, subset in (("calibration", lanes[lanes["split"] == "calibration"]), ("holdout", lanes[lanes["split"] == "holdout"]), ("all", lanes)):
            score = validation.score_lanes(subset, predictions)
            for cls in score.index:
                row[f"{split}:{cls}"] = round(score.loc[cls, "agree_tonnes_%"], 1)
                row[f"{split}:{cls}:eur"] = round(score.loc[cls, "agree_eur_%"], 1)
                for col in ("air_hits", "air_observed", "false_air"):
                    row[f"{split}:{cls}:{col}"] = int(score.loc[cls, col])
            row[f"{split}:pred_sea_%"] = round(score.loc["ALL", "pred_sea_%"], 1)
            row[f"{split}:obs_sea_%"] = round(score.loc["ALL", "obs_sea_%"], 1)
        rows.append(row)
        if args.dump_lanes:
            merged = validation.merge_lanes(lanes, predictions)
            keep = validation.LANE_KEYS + ["tonnes", "eur", "dominant_mode", "dominant_share", "split", "predicted_mode", "total_km", "cost_eur_per_tonne"]
            dumps.append(merged[keep].assign(setting=" ".join(f"{k}={v}" for k, v in combo.items())))
    if dumps:
        lane_out = observed.VALIDATION_DIR / f"sweep_{args.label or 'lanes'}_lanes.csv"
        pd.concat(dumps).to_csv(lane_out, index=False)
        print(f"wrote {lane_out}", flush=True)
    result = pd.DataFrame(rows)
    label = args.label or "-".join(k.replace(".", "_") for k in axes)
    out = observed.VALIDATION_DIR / f"sweep_{label}.csv"
    result.to_csv(out, index=False)
    cols = list(axes) + ["calibration:ALL", "holdout:ALL", "all:pred_sea_%", "all:obs_sea_%"]
    for cls in lanes["product_class"].unique():
        cols += [c for c in (f"all:{cls}", f"all:{cls}:eur", f"all:{cls}:air_hits", f"all:{cls}:air_observed", f"all:{cls}:false_air") if c in result]
    print("\n" + result.sort_values("calibration:ALL", ascending=False)[cols].to_string(index=False))
    print(f"\nwrote {out}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Sweep cost parameters against observed EU import modal split")
    parser.add_argument("--grid", action="append", required=True, help="parameter=v1,v2,... (repeatable; the cross product is run)")
    parser.add_argument("--comext", default=str(validate_model.ROOT / "data" / "external" / "comext2.zip"))
    parser.add_argument("--years", type=int, nargs="+", default=list(observed.DEFAULT_YEARS))
    parser.add_argument("--coverage", type=float, default=0.9)
    parser.add_argument("--holdout-fraction", type=float, default=0.3)
    parser.add_argument("--classes", default=None)
    parser.add_argument("--top", type=int, default=40, help="biggest lanes per class to route")
    parser.add_argument("--label", default="")
    parser.add_argument("--dump-lanes", action="store_true", help="also write every lane's observed and predicted mode per setting (sweep_<label>_lanes.csv)")
    parser.add_argument("--params", default=None, help="CSV of cost parameters (only the keys it changes) to sweep around")
    main(parser.parse_args())
