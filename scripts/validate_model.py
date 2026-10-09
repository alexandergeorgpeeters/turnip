"""Score the model's modal choice against observed EU import trade (Eurostat Comext).

For every lane (partner -> declaring EU state, per product class) the observed tonnes by mode
are compared with the mode the model arrives by. Prints agreement per class, predicted vs
observed mode shares, the biggest disagreements and the curated corridor checks, and appends
one row to data/validation/history.csv so a cost-model change shows up as a score change.
Method and caveats: docs/explanation/validation.md.

Predictions come from
  --predictions csv   the committed transport_distances_by_class.csv (centroid legs, seconds; as
                      stale as that file), or
  --predictions live  the real graph through route_service under the default cost parameters plus
                      any --params / --edit (role points, one search per new origin; minutes; needs the cached
                      graph data/raw/combined_graph_cache.pkl).

Usage: python scripts/validate_model.py [--predictions csv|live] [--comext data/external/comext2.zip]
           [--years 2024 2025] [--coverage 0.9] [--classes slow_ambient,medium_refrigerated]
           [--top 40] [--pairs UA-NL,EC-NL] [--params data/params/candidate_a.csv]
           [--edit transfer_hours.sea_port=24] [--label text] [--no-history]
--params is a CSV of cost parameters (only the keys it changes) applied over the registry
data/params/cost_parameters.csv; --edit is applied on top of it.
Without the Comext zip the lane file data/validation/observed_lanes.csv (written by every run that
reads the zip, committed) is used.
"""

import argparse
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from transport import config, observed, validation  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
LANES_CSV = observed.VALIDATION_DIR / "observed_lanes.csv"
REPORT_CSV = observed.VALIDATION_DIR / "last_report.csv"
BY_CLASS_CSV = ROOT / "data" / "output" / "transport_distances_by_class.csv"


def load_lanes(comext, years, coverage, holdout_fraction):
    """The evaluation lanes: from the Comext zip when it exists (and refresh the committed lane
    file), else from that file."""
    if Path(comext).exists():
        raw = observed.read_comext_zip(comext)
        tidy = observed.tidy_observed(raw, observed.load_hs_classes(), observed.load_partner_map(), years)
        lanes = observed.assign_split(observed.select_pairs(observed.pair_shares(tidy), coverage), holdout_fraction)
        lanes.to_csv(LANES_CSV, index=False, float_format="%.3f")
        print(f"read {comext}: {len(lanes)} lanes, {lanes['tonnes'].sum() / 1e6:,.0f} Mt (years {list(years)}, "
              f"top {coverage:.0%} of each class) -> {LANES_CSV.relative_to(ROOT)}", flush=True)
        density = observed.value_density(tidy)
        print("\nEUR per kg by class and mode (observed):\n" + density.round(2).to_string(), flush=True)
        return lanes
    if not LANES_CSV.exists():
        sys.exit(f"neither {comext} nor {LANES_CSV} exists; download the Comext extract first (scripts/make_comext_query.py)")
    lanes = pd.read_csv(LANES_CSV, keep_default_na=False, na_values=[""])
    print(f"read {LANES_CSV.relative_to(ROOT)}: {len(lanes)} lanes (no Comext zip found)", flush=True)
    return lanes


def live_service():
    """The webapp's RouteService on the cached real graph, plus role points and areas."""
    from tqdm import tqdm

    from transport import airports, country_list, country_points, inland_ports, journey, ports, route_service

    countries = country_list.load_countries()
    port_list = ports.load_ports(countries=countries)
    t0 = time.time()
    km_graph = journey.load_or_build_km_graph(
        port_list, airports.load_airports(), inland_ports.load_inland_ports(existing_ports=port_list))
    service = route_service.RouteService(*km_graph)
    print(f"graph ready in {time.time() - t0:.0f} s", flush=True)
    areas = {c["alpha_2"]: c.get("area_km2") for c in countries}
    return service, country_points.load_role_points(), areas, tqdm


def fmt(table):
    return table.to_string(float_format=lambda v: f"{v:,.1f}")


def main(args):
    lanes = load_lanes(args.comext, args.years, args.coverage, args.holdout_fraction)
    if args.classes:
        lanes = lanes[lanes["product_class"].isin(args.classes.split(","))]
    if args.pairs:
        wanted = {tuple(p.split("-")) for p in args.pairs.split(",")}
        lanes = lanes[[(p, r) in wanted for p, r in zip(lanes["partner"], lanes["reporter"])]]
    if args.top:
        lanes = lanes.sort_values("tonnes", ascending=False).groupby("product_class").head(args.top)

    base = config.load_cost_params(args.params) if args.params else config.DEFAULT_COST_PARAMS
    params = validation.parse_edits(args.edit, base)
    journeys = None
    if BY_CLASS_CSV.exists():
        journeys = pd.read_csv(BY_CLASS_CSV, keep_default_na=False, na_values=[""])
    if args.predictions == "csv":
        if journeys is None:
            sys.exit(f"{BY_CLASS_CSV} not found; use --predictions live")
        if args.edit or args.params:
            print("note: --edit and --params have no effect on --predictions csv (the file is precomputed)")
        predictions = validation.predictions_from_csv(lanes, journeys)
    else:
        service, role_points, areas, tqdm = live_service()
        predictions = validation.predict_live(
            service, lanes, params, role_points, areas, progress=lambda it, total: tqdm(it, total=total, desc="lanes"))

    print(f"\npredictions for {len(predictions)} of {len(lanes)} lanes ({args.predictions}, params {validation.params_fingerprint(params)})")
    reports = {}
    for name, subset in (("all", lanes), ("calibration", lanes[lanes["split"] == "calibration"]), ("holdout", lanes[lanes["split"] == "holdout"])):
        reports[name] = validation.score_lanes(subset, predictions)
        print(f"\n== {name}: dominant-mode agreement and mode shares of tonnes (predicted vs observed, %) ==\n{fmt(reports[name])}")
    print("\n== biggest disagreements (kt = observed tonnes on the lane) ==\n"
          + validation.biggest_disagreements(lanes, predictions).to_string(float_format=lambda v: f"{v:,.2f}"))

    corridors_passed = ""
    if journeys is not None and args.predictions == "csv":
        result = validation.check_corridors(validation.load_corridors(), journeys)
        corridors_passed = f"{(result['status'] == 'pass').sum()}/{len(result)}"
        print(f"\n== corridors ({corridors_passed} pass) ==\n"
              + result[["origin", "destination", "product_class", "status", "detail"]].to_string(index=False))

    pd.concat({k: v for k, v in reports.items()}, names=["split"]).to_csv(REPORT_CSV, float_format="%.2f")
    if not args.no_history:
        row = {"label": args.label, "predictions": args.predictions, "git": validation.git_state(),
               "params": validation.params_fingerprint(params), "edits": ";".join(args.edit or []),
               "params_file": Path(args.params).name if args.params else "",
               "years": "-".join(map(str, args.years)), "lanes": len(lanes), "corridors": corridors_passed}
        for split in ("all", "calibration", "holdout"):
            for cls, value in reports[split]["agree_tonnes_%"].items():
                row[f"{split}:{cls}"] = round(value, 1)
        for cls, value in reports["all"]["agree_strict_tonnes_%"].items():  # a ferry route counted as road only
            row[f"strict:{cls}"] = round(value, 1)
        validation.append_history(row)
        print(f"\nappended a row to {validation.HISTORY_CSV.relative_to(ROOT)}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Score the model against observed EU import modal split")
    parser.add_argument("--predictions", choices=["csv", "live"], default="csv")
    parser.add_argument("--comext", default=str(ROOT / "data" / "external" / "comext2.zip"))
    parser.add_argument("--years", type=int, nargs="+", default=list(observed.DEFAULT_YEARS))
    parser.add_argument("--coverage", type=float, default=0.9, help="per class, keep the biggest lanes carrying this share of tonnes")
    parser.add_argument("--holdout-fraction", type=float, default=0.3)
    parser.add_argument("--classes", default=None, help="comma-separated product classes")
    parser.add_argument("--pairs", default=None, help="only these lanes, e.g. UA-NL,EC-NL (partner-declaring state)")
    parser.add_argument("--top", type=int, default=None, help="only the N biggest lanes per class (quick live checks)")
    parser.add_argument("--params", default=None, help="CSV of cost parameters (only the keys it changes) for --predictions live, e.g. data/params/candidate_a.csv")
    parser.add_argument("--edit", action="append", default=None, help="cost parameter edit for --predictions live, e.g. transfer_hours.sea_port=24")
    parser.add_argument("--label", default="")
    parser.add_argument("--no-history", action="store_true")
    main(parser.parse_args())
