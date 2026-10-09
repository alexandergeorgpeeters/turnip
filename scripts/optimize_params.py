"""Screen and search the cost parameters against the reference distances and observed EU trade.

Two blocks (the reference distances only see bulk goods):
  --block bulk     rail/sea/waterway/ferry rates, slow value of time, hub holds and the road rule; the
                   objective is the reference mode-choice error on the calibration lanes (slow_ambient),
                   with Comext slow_ambient agreement (calibration and anchor partners) as guardrails (may lose 1 point each)
                   and a floor of 3% predicted rail; UA->NL/BE/FR sea is reported per setting.
  --block nonbulk  medium and fast value of time, reefer surcharges and air, scored on Comext alone;
                   run it after the bulk block with --params data/params/candidate_<label>.csv.
money_per_tkm.road is the numeraire and stays fixed. Search space: the registry's low/high.

Stages (--stage), each resumable through data/validation/optimization_<label>.csv:
  screen   one parameter at a time at low / high; prints which ones move a score and writes
           optimization_<label>_screening.csv (inert ones are frozen at their researched best in the search)
  search   Sobol sample of the non-inert parameters, then coordinate refinement of the best few
  choose   the set within noise of the best that is closest to the researched best values;
           writes data/params/candidate_<label>.csv and prints calibration, holdout, bound and flat keys

Usage: python scripts/optimize_params.py --block bulk --stage screen --label cycle1
       python scripts/optimize_params.py --block bulk --stage search --label cycle1 --n-sobol 256
       python scripts/optimize_params.py --block bulk --stage choose --label cycle1
       --sample 12 --label smoke   (a quick trial on 12 origins and the 10 biggest Comext lanes per class)
Needs the cached graph data/raw/combined_graph_cache.pkl. Method: docs/explanation/validation.md.
"""

import argparse
import math
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import validate_model  # noqa: E402  (live_service, load_lanes)
from transport import config, cost_model, observed, optimization as opt, reference, validation  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CONSTRAINTS_CSV = config.PARAMS_DIR / "ordering_constraints.csv"


class Evaluator:
    """Scores one parameter set: reference lanes (bulk block) and Comext lanes, on the real graph."""

    def __init__(self, args):
        self.block = args.block
        self.service, self.role_points, self.areas, self.tqdm = validate_model.live_service()
        lanes = validate_model.load_lanes(args.comext, args.years, args.coverage, args.holdout_fraction)
        wanted = ["slow_ambient"] if self.block == "bulk" else [c for c in lanes["product_class"].unique() if c != "slow_ambient"]
        lanes = lanes[lanes["product_class"].isin(wanted)]
        top = 10 if args.sample else args.top
        self.cx_lanes = lanes.sort_values("tonnes", ascending=False).groupby("product_class").head(top)
        self.anchor_lanes = self.corridor_lanes = self.air_lanes = lanes.iloc[0:0]
        if self.block == "nonbulk":  # every observed-air lane is routed, whatever its rank or split
            self.air_lanes = lanes[lanes["dominant_mode"] == "air"]
        if self.block == "bulk":
            anchors = args.anchor_partners.split(",") if args.anchor_partners else opt.anchor_partners(lanes)
            ranked = lanes.sort_values("tonnes", ascending=False)
            self.anchor_lanes = ranked[ranked["partner"].isin(anchors)].head(10 if args.sample else args.anchor_top)
            pairs = set(opt.CORRIDORS)
            self.corridor_lanes = lanes[[(p, r) in pairs for p, r in zip(lanes["partner"], lanes["reporter"])]]
            print(f"anchor partners ({len(anchors)}): {', '.join(anchors)}; {len(self.anchor_lanes)} anchor lanes, "
                  f"{len(self.corridor_lanes)} of {len(pairs)} corridors present", flush=True)
        self.routed_lanes = pd.concat([self.cx_lanes, self.anchor_lanes, self.corridor_lanes, self.air_lanes]).drop_duplicates(validation.LANE_KEYS)
        self.classes = sorted(self.cx_lanes["product_class"].unique())
        self.ref_lanes = None
        self.min_cell = reference.MIN_CELL_LANES
        if self.block == "bulk":
            ref = reference.add_split(reference.comparable_journeys(reference.load_reference()))
            if args.sample:
                origins = sorted(ref["origin"].unique())
                keep = {origins[int(i)] for i in np.linspace(0, len(origins) - 1, args.sample)}
                ref = ref[ref["origin"].isin(keep)]
                self.min_cell = 1
            self.ref_lanes = ref
        print(f"{len(self.cx_lanes)} Comext lanes ({', '.join(self.classes)})"
              + (f", {len(self.ref_lanes)} reference lanes" if self.ref_lanes is not None else ""), flush=True)

    def score_columns(self):
        return opt.score_columns(self.block, self.classes)

    def evaluate(self, flat):
        params = cost_model.CostParams.from_flat(flat)
        t0 = time.time()
        row = {}
        se_parts = []
        if self.ref_lanes is not None:
            predictions = reference.predict_live(self.service, self.ref_lanes, params, self.role_points, self.areas)
            scored = reference.score_lanes(self.ref_lanes, predictions)
            for split, tag in (("calibration", "cal"), ("holdout", "hold")):
                part = scored[scored["split"] == split]
                head = reference.headline(reference.score_table(part), self.min_cell)
                for m in ("error", "mode_choice", "geometry"):
                    row[f"ref_{tag}_{m}"] = head.get(m, float("nan"))
                if tag == "cal" and len(part):
                    mc = part["error"].where(part["bucket"] == "mode_choice", 0.0)
                    se_parts.append(float(mc.std() / math.sqrt(len(part))))
        predictions = validation.predict_live(self.service, self.routed_lanes, params, self.role_points, self.areas)
        for split, tag in (("calibration", "cal"), ("holdout", "hold")):
            subset = self.cx_lanes[self.cx_lanes["split"] == split]
            score = validation.score_lanes(subset, predictions)
            for cls in self.classes:
                row[f"cx_{tag}_{cls}"] = float(score.loc[cls, "agree_tonnes_%"]) if cls in score.index else float("nan")
            row[f"cx_{tag}_mean"] = float(np.nanmean([row[f"cx_{tag}_{c}"] for c in self.classes]))
            if self.block == "nonbulk":
                for cls in self.classes:
                    row[f"cx_{tag}_{cls}_eur"] = float(score.loc[cls, "agree_eur_%"]) if cls in score.index else float("nan")
                row[f"cx_{tag}_mean_eur"] = float(np.nanmean([row[f"cx_{tag}_{c}_eur"] for c in self.classes]))
            if tag == "cal" and self.block == "nonbulk":
                n = max(int(score.loc["ALL", "lanes"]), 1)
                p = row["cx_cal_mean_eur"] / 100.0
                se_parts.append(100.0 * math.sqrt(max(p * (1 - p), 0.0) / n))
        if self.block == "nonbulk":
            air = validation.score_lanes(self.air_lanes, predictions).loc["ALL"]
            row["cx_air_observed"], row["cx_air_missed"] = int(air["air_observed"]), int(air["air_observed"] - air["air_hits"])
            row["cx_false_air"] = int(validation.score_lanes(self.cx_lanes, predictions).loc["ALL", "false_air"])
        if self.block == "bulk":
            cal = validation.score_lanes(self.cx_lanes[self.cx_lanes["split"] == "calibration"], predictions)
            row["cx_cal_pred_rail_share"] = float(cal.loc["slow_ambient", "pred_rail_%"]) if "slow_ambient" in cal.index else float("nan")
            anchor = validation.score_lanes(self.anchor_lanes, predictions)
            row["cx_anchor_slow_ambient"] = float(anchor.loc["ALL", "agree_tonnes_%"]) if len(self.anchor_lanes) else float("nan")
            predicted = validation.merge_lanes(self.corridor_lanes, predictions).set_index(["partner", "reporter"])["predicted_mode"]
            for partner, reporter in opt.CORRIDORS:
                mode = predicted.get((partner, reporter))
                row[opt.corridor_column(partner, reporter)] = float("nan") if mode is None else float(mode == "sea")
        row["loss"] = opt.loss(row, self.block)
        row["loss_se"] = se_parts[0] if se_parts else 0.0
        row["seconds"] = round(time.time() - t0, 1)
        return row


class Runner:
    """Evaluates parameter sets through the resumable log."""

    def __init__(self, evaluator, log, constraints, tqdm):
        self.evaluator, self.log, self.constraints, self.tqdm = evaluator, log, constraints, tqdm
        self.baseline = None
        self.fresh = 0

    def run(self, flat, stage):
        """The logged row of `flat` (evaluated now when new). Infeasible sets are logged unscored."""
        key = opt.flat_id(flat)
        if key in self.log:
            return self.log[key]
        feasible = opt.is_feasible(flat, self.constraints)
        row = {"stage": stage, "id": key, "feasible": feasible, **flat}
        if feasible:
            row.update(self.evaluator.evaluate(flat))
            self.fresh += 1
        self.log.append(row)
        return self.log[key]

    def effective(self, row):
        return opt.effective_loss(row, self.baseline, self.evaluator.block)


def load_space_and_base(args):
    registry, meta = cost_model.read_params_csv(config.COST_PARAMETERS_CSV)
    base = config.load_cost_params(args.params) if args.params else registry
    return base.to_flat(), opt.apply_ranges(meta, args.range)


def inert_keys(path):
    if not path.exists():
        return set()
    table = pd.read_csv(path)
    return set(table.loc[table["inert"], "key"])


def stage_screen(runner, space_meta, base_flat, args, screening_path):
    keys = opt.screening_keys(args.block)
    space = opt.Space(keys, space_meta)
    runner.baseline = runner.run(base_flat, "baseline")
    results = {(key, side): None for key in keys for side in ("low", "high")}
    for (key, side) in runner.tqdm(list(results), desc="screening"):
        i = space.keys.index(key)
        target = space.low[i] if side == "low" else space.high[i]
        flat = opt.clip_feasible(base_flat, key, opt.clean_number(target), runner.constraints)
        results[(key, side)] = None if flat is None else runner.run(flat, "screen")
    table = opt.screening_table(runner.baseline, results, runner.evaluator.score_columns())
    table["best"] = [space_meta[k]["best"] for k in table["key"]]
    table["registry"] = [base_flat[k] for k in table["key"]]
    table.to_csv(screening_path, index=False, float_format="%.4f")
    show = [c for c in table.columns if c in ("key", "side", "value", "inert") or c.startswith("d_ref_cal_mode_choice") or c.startswith("d_cx_cal_")]
    print("\n== screening: change of each score against the baseline when one parameter goes to its low / high ==\n"
          + table[show].to_string(index=False, float_format=lambda v: f"{v:,.3f}"))
    inert = sorted(table.loc[table["inert"], "key"].unique())
    print(f"\ninert (frozen at their researched best in the search): {inert}")
    print(f"wrote {screening_path.relative_to(ROOT)}", flush=True)


def search_setup(runner, space_meta, base_flat, args, screening_path):
    """(space of the free keys, base flat with the inert and frozen keys fixed)."""
    free = list(opt.BLOCKS[args.block]) + (list(opt.SPEED_KEYS) if args.free_speeds else [])
    free = [k for k in dict.fromkeys(free) if k not in inert_keys(screening_path)]
    frozen = {k: space_meta[k]["best"] for k in inert_keys(screening_path) if space_meta[k]["best"] is not None}
    start = {**base_flat, **frozen}
    return opt.Space(free, space_meta), start


def stage_search(runner, space_meta, base_flat, args, screening_path):
    space, start = search_setup(runner, space_meta, base_flat, args, screening_path)
    runner.baseline = runner.run(base_flat, "baseline")
    print(f"free: {space.keys}", flush=True)
    sobol = opt.sobol_points(len(space.keys), args.n_sobol, args.seed)
    candidates = [space.flat_from_unit(u, start) for u in sobol]
    feasible = [f for f in candidates if opt.is_feasible(f, runner.constraints)]
    print(f"{len(feasible)} of {len(candidates)} Sobol points are feasible", flush=True)
    scored = [(runner.effective(runner.run(f, "sobol")), f) for f in runner.tqdm(feasible, desc="sobol")]

    scored = sorted([(v, f) for v, f in scored if v != math.inf], key=lambda t: t[0])
    if not scored:
        print("no Sobol point keeps the guardrail; nothing to refine", flush=True)
        return
    keep = max(args.refine_seeds, math.ceil(0.05 * len(scored)))
    seeds = scored[:min(args.refine_seeds, keep)]
    print(f"best of {len(scored)} guardrail-keeping points: loss {seeds[0][0]:.4f} (baseline {opt.loss(runner.baseline, args.block):.4f})", flush=True)
    for v, flat in seeds:
        current, current_loss = flat, v
        step = args.step
        for _ in range(args.refine_rounds):
            improved = False
            for candidate in runner.tqdm(opt.neighbours(space, current, step, start), desc=f"refine step {step:.2f}", leave=False):
                if not opt.is_feasible(candidate, runner.constraints):
                    continue
                value = runner.effective(runner.run(candidate, "refine"))
                if value < current_loss:
                    current, current_loss, improved = candidate, value, True
            step = step / 2
            if not improved and step < 0.02:
                break
        print(f"  seed {v:.4f} -> {current_loss:.4f}", flush=True)


def stage_choose(runner, space_meta, base_flat, args, screening_path):
    runner.baseline = runner.run(base_flat, "baseline")
    frame = runner.log.frame()
    frame = frame[frame["feasible"].astype(str) == "True"]
    searched = frame[frame["stage"].isin(["sobol", "refine", "baseline"])]
    free = opt.varying_keys(searched, list(opt.BLOCKS[args.block]) + (list(opt.SPEED_KEYS) if args.free_speeds else []))
    space = opt.Space(free, space_meta)
    pick, info = opt.choose(searched, space, base_flat, args.block, runner.baseline, args.noise)
    out = config.PARAMS_DIR / f"candidate_{args.label}.csv"
    opt.write_candidate(out, pick, base_flat, f"optimize_params.py --block {args.block} --label {args.label}")

    base = runner.baseline
    print(f"\nchosen set {pick['id']} (stage {pick['stage']}); {info['n_within']} sets within noise "
          f"(tolerance {info['tolerance']:.4f}) of the best loss {info['best_loss']:.4f}")
    rows = []
    for key in space.keys:
        i = space.keys.index(key)
        rows.append({"key": key, "registry": base_flat[key], "chosen": pick[key], "best": space.best[key],
                     "low": space.low[i], "high": space.high[i],
                     "on_bound": key in info["on_bound"], "flat": key in info["flat"]})
    print("\n== parameters ==\n" + pd.DataFrame(rows).to_string(index=False, float_format=lambda v: f"{v:,.4g}"))
    score_cols = [c for c in runner.log.columns if c.startswith(("ref_", "cx_"))]
    compare = pd.DataFrame({"baseline": {c: base[c] for c in score_cols}, "chosen": {c: pick[c] for c in score_cols}})
    compare["change"] = compare["chosen"].astype(float) - compare["baseline"].astype(float)
    print("\n== scores (ref_* = share of reference km on the wrong mode, lower is better; cx_* = Comext agreement %) ==\n"
          + compare.to_string(float_format=lambda v: f"{v:,.3f}"))
    print(f"\nparameters on a bound: {info['on_bound']}\nflat directions (the data did not pin them down): {info['flat']}")
    print(f"wrote {out.relative_to(ROOT)}; check it with scripts/validate_reference.py --params and validate_model.py "
          f"--predictions live --params", flush=True)


def main(args):
    base_flat, meta = load_space_and_base(args)
    constraints = opt.load_constraints(CONSTRAINTS_CSV)
    screening_path = observed.VALIDATION_DIR / f"optimization_{args.label}_screening.csv"
    evaluator = Evaluator(args)
    log = opt.EvalLog(observed.VALIDATION_DIR / f"optimization_{args.label}.csv", cost_model.flat_keys(), evaluator.score_columns())
    runner = Runner(evaluator, log, constraints, evaluator.tqdm)
    stage = {"screen": stage_screen, "search": stage_search, "choose": stage_choose}[args.stage]
    stage(runner, meta, base_flat, args, screening_path)
    print(f"\n{runner.fresh} new evaluations; log {log.path.relative_to(ROOT)} ({len(log.rows)} rows)", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Screen and search the cost parameters")
    parser.add_argument("--block", choices=["bulk", "nonbulk"], required=True)
    parser.add_argument("--stage", choices=["screen", "search", "choose"], required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--params", default=None, help="CSV of cost parameters to start from (the bulk candidate, for --block nonbulk)")
    parser.add_argument("--top", type=int, default=40, help="biggest Comext lanes per class to route")
    parser.add_argument("--anchor-partners", default=None, help="bulk: comma list of partners that must keep their agreement (default: those carrying the top 50%% of bulk tonnes)")
    parser.add_argument("--anchor-top", type=int, default=40, help="bulk: biggest anchor-partner lanes to route")
    parser.add_argument("--range", action="append", default=[], help="narrow a key's search range: key=low,high[,best] (repeatable)")
    parser.add_argument("--sample", type=int, default=0, help="trial run: N reference origins and the 10 biggest Comext lanes per class")
    parser.add_argument("--n-sobol", type=int, default=256, help="Sobol points (a power of 2)")
    parser.add_argument("--refine-seeds", type=int, default=3, help="best points refined by coordinate search")
    parser.add_argument("--refine-rounds", type=int, default=3)
    parser.add_argument("--step", type=float, default=0.2, help="first coordinate step, share of the range")
    parser.add_argument("--noise", type=float, default=1.0, help="choose: tolerance in standard errors of the baseline loss")
    parser.add_argument("--free-speeds", action="store_true", help="let the search move the speeds (frozen by default)")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--comext", default=str(ROOT / "data" / "external" / "comext2.zip"))
    parser.add_argument("--years", type=int, nargs="+", default=list(observed.DEFAULT_YEARS))
    parser.add_argument("--coverage", type=float, default=0.9)
    parser.add_argument("--holdout-fraction", type=float, default=0.3)
    main(parser.parse_args())
