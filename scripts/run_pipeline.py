"""CLI orchestrator for the full pipeline:
country list -> journey -> postprocess.

Usage:
    python scripts/run_pipeline.py --stage all
    python scripts/run_pipeline.py --stage journey  # resumes by default
    python scripts/run_pipeline.py --stage journey --workers 4  # parallel, grouped by origin country
    python scripts/run_pipeline.py --stage postprocess
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from transport import airports, config, country_list, journey, ports, postprocess  # noqa: E402


def run_country_list():
    resolved, report = country_list.build_country_list()
    country_list.write_country_list(resolved)
    country_list.write_reconciliation_report(report)
    print(f"resolved {report['resolved_total']} countries")
    n_missing = len(report["missing_from_countryinfo"]) + len(report["missing_latlng"])
    if n_missing > 10:
        print(f"WARNING: {n_missing} countries skipped - review the reconciliation report")


def run_journey(resume, use_graph_cache, workers):
    countries = country_list.load_countries()
    ports_list = ports.load_ports(countries=countries)
    airports_list = airports.load_airports()
    print(f"{len(countries)} countries, {len(ports_list)} ports, {len(airports_list)} airports")
    journey.compute_all_journeys(
        countries, ports_list, airports_list, resume=resume, use_graph_cache=use_graph_cache, workers=workers
    )
    nested = journey.fold_journeys_to_nested()
    journey.write_journeys_raw(nested)


def run_postprocess():
    countries_lookup = postprocess.load_countries_lookup()
    journeys_nested = postprocess.load_journeys_raw() if config.JOURNEYS_RAW_JSON.exists() else None
    rows, missing_journey_pairs = postprocess.build_expanded_rows(countries_lookup, journeys_nested)
    if journeys_nested is None:
        print("WARNING: journeys_raw.json not found - journey_* columns will be empty. Run --stage journey first.")
    elif missing_journey_pairs:
        print(f"WARNING: {len(missing_journey_pairs)} journey pairs missing - journey stage may not have finished")
    df = postprocess.write_outputs(rows)
    print(f"wrote {len(df)} wide rows")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", choices=["country_list", "journey", "postprocess", "all"], default="all")
    parser.add_argument("--no-resume", action="store_true")
    parser.add_argument("--no-graph-cache", action="store_true")
    parser.add_argument(
        "--workers", type=int, default=1,
        help="Parallel worker processes for the journey stage (default 1 = sequential). "
        "See README roadmap item 2 for the origin-grouped dispatch strategy.",
    )
    args = parser.parse_args()

    if args.stage in ("country_list", "all"):
        run_country_list()
    if args.stage in ("journey", "all"):
        run_journey(resume=not args.no_resume, use_graph_cache=not args.no_graph_cache, workers=args.workers)
    if args.stage in ("postprocess", "all"):
        run_postprocess()
