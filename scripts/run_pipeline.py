"""CLI orchestrator for the full pipeline:
country list -> journey -> postprocess.

Usage:
    python scripts/run_pipeline.py --stage all
    python scripts/run_pipeline.py --stage journey  # resumes by default
    python scripts/run_pipeline.py --stage journey --workers 4  # parallel, grouped by origin country
    python scripts/run_pipeline.py --stage postprocess
    python scripts/run_pipeline.py --stage journey --legs roles --workers 2  # role legs, live progress bar
    python scripts/run_pipeline.py --stage postprocess --legs roles
    python scripts/run_pipeline.py --stage points  # needs requirements-raster.txt + data/external rasters
    python scripts/run_pipeline.py --stage journey --product-class bulk_ambient --workers 8   # one product class
    python scripts/run_pipeline.py --stage journey --product-class all --workers 8            # all 6 classes
    python scripts/run_pipeline.py --stage postprocess --product-class all                    # -> transport_distances_by_class.csv
    (--product-class is centroid-legs only for now - not yet supported with --legs roles)
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from transport import airports, config, country_list, country_points, inland_ports, journey, ports, postprocess  # noqa: E402


def run_country_list():
    resolved, report = country_list.build_country_list()
    country_list.write_country_list(resolved)
    country_list.write_reconciliation_report(report)
    print(f"resolved {report['resolved_total']} countries")
    n_missing = len(report["missing_from_countryinfo"]) + len(report["missing_latlng"])
    if n_missing > 10:
        print(f"WARNING: {n_missing} countries skipped - review the reconciliation report")


def run_points(use_cache):
    """Role representative points + within-country distances from the rasters.
    Not part of --stage all: it needs the raster stack (requirements-raster.txt)
    and the ~1.3 GB of inputs in data/external, while its two small output CSVs
    are committed and are all the journey stage needs."""
    import time

    from transport import rasters

    t = time.time()
    countries = country_list.load_countries()
    grids = rasters.build_role_grids([c["alpha_2"] for c in countries], use_cache=use_cache)
    print(f"role grids ready in {time.time() - t:.0f}s")
    points_rows, within_rows = country_points.compute_role_tables(countries, grids)
    country_points.write_tables(points_rows, within_rows)
    fallback = sum(1 for r in points_rows if r["source"] != "raster_medoid")
    print(f"wrote {len(points_rows)} role points ({fallback} centroid fallbacks) and {len(within_rows)} "
          f"within-country rows in {time.time() - t:.0f}s")


def run_journey(resume, use_graph_cache, workers, legs="centroid", product_class=None):
    product_class = product_class or config.DEFAULT_PRODUCT_CLASS
    # Product classes are scoped to the centroid run for now: 3 role legs x
    # 6 classes would be 18 separate journey computations, a combinatorial
    # jump not worth taking before the single-dimension version is proven
    # out - see ROADMAP.md.
    if legs == "roles" and product_class != config.DEFAULT_PRODUCT_CLASS:
        raise ValueError("--product-class is not supported with --legs roles yet - see ROADMAP.md")

    countries = country_list.load_countries()
    ports_list = ports.load_ports(countries=countries)
    airports_list = airports.load_airports()
    inland_port_list = inland_ports.load_inland_ports(existing_ports=ports_list)
    print(f"{len(countries)} countries, {len(ports_list)} ports, {len(inland_port_list)} inland ports, "
          f"{len(airports_list)} airports")
    if legs == "roles":
        role_points = country_points.load_role_points()
        points, pairs, replaced = journey.prepare_role_run(
            countries, role_points, ports_list, airports_list, inland_port_list, use_graph_cache=use_graph_cache
        )
        print(f"{len(points)} role points, {len(pairs)} between-country role journeys "
              f"({len(replaced)} points replaced by their centroid, unreachable from the network: {replaced})")
        journey.compute_all_journeys(
            points, ports_list, airports_list, inland_port_list, resume=resume, use_graph_cache=use_graph_cache,
            workers=workers, pairs=pairs, jsonl_path=config.ROLE_JOURNEYS_PAIRS_JSONL,
        )
        nested = journey.fold_journeys_to_nested(config.ROLE_JOURNEYS_PAIRS_JSONL)
        journey.write_journeys_raw(nested, config.ROLE_JOURNEYS_RAW_JSON)
        return

    # Every class shares the same graph cache now (config.COMBINED_GRAPH_CACHE_PKL
    # holds real km; cost_factors is applied in memory per class) - only the
    # journey checkpoint/raw files still vary per class.
    classes = config.PRODUCT_CLASSES if product_class == "all" else (product_class,)
    for cls in classes:
        cost_factors = config.PRODUCT_CLASSES[cls]
        jsonl_path, raw_path = config.CLASS_JOURNEYS_PAIRS_JSONL[cls], config.CLASS_JOURNEYS_RAW_JSON[cls]
        if len(classes) > 1:
            print(f"--- product class: {cls} ---")
        journey.compute_all_journeys(
            countries, ports_list, airports_list, inland_port_list,
            resume=resume, use_graph_cache=use_graph_cache, workers=workers,
            jsonl_path=jsonl_path, cost_factors=cost_factors,
        )
        nested = journey.fold_journeys_to_nested(jsonl_path)
        journey.write_journeys_raw(nested, raw_path)


def run_postprocess(legs="centroid", product_class=None):
    product_class = product_class or config.DEFAULT_PRODUCT_CLASS
    if legs == "roles" and product_class != config.DEFAULT_PRODUCT_CLASS:
        raise ValueError("--product-class is not supported with --legs roles yet - see ROADMAP.md")

    countries_lookup = postprocess.load_countries_lookup()
    if legs == "roles":
        if not config.ROLE_JOURNEYS_RAW_JSON.exists():
            print(f"{config.ROLE_JOURNEYS_RAW_JSON} not found. Run --stage journey --legs roles first.")
            return
        rows, missing = postprocess.build_role_rows(
            countries_lookup, postprocess.load_journeys_raw(config.ROLE_JOURNEYS_RAW_JSON),
            country_points.load_within_distances(),
        )
        if missing:
            print(f"WARNING: {len(missing)} role journeys missing (e.g. {missing[:3]}) - journey stage may not have finished")
        df = postprocess.write_role_outputs(rows)
        print(f"wrote {len(df)} role rows to {config.OUTPUT_ROLE_CSV}")
        return

    # All 6 product classes are peers - every centroid run (including a
    # single class, not just "all") goes through the same long-format,
    # explicitly-tagged output (config.OUTPUT_CLASS_CSV). There's no
    # separate untagged top-level file for one privileged class.
    classes = config.PRODUCT_CLASSES if product_class == "all" else (product_class,)
    classes_nested = {}
    for cls in classes:
        raw_path = config.CLASS_JOURNEYS_RAW_JSON[cls]
        if not raw_path.exists():
            print(f"WARNING: {raw_path} not found - {cls} rows will be all-undecidable. "
                  f"Run --stage journey --product-class {cls} first.")
            continue
        classes_nested[cls] = postprocess.load_journeys_raw(raw_path)
    rows, missing = postprocess.build_class_rows(countries_lookup, classes_nested)
    if missing:
        print(f"WARNING: {len(missing)} class journeys missing (e.g. {missing[:3]}) - journey stage may not have finished")
    df = postprocess.write_class_outputs(rows)
    print(f"wrote {len(df)} class rows to {config.OUTPUT_CLASS_CSV}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", choices=["country_list", "points", "journey", "postprocess", "all"], default="all")
    parser.add_argument("--no-resume", action="store_true")
    parser.add_argument("--no-graph-cache", action="store_true")
    parser.add_argument(
        "--workers", type=int, default=1,
        help="Parallel worker processes for the journey stage (default 1 = sequential). "
        "See README roadmap item 2 for the origin-grouped dispatch strategy.",
    )
    parser.add_argument(
        "--legs", choices=["centroid", "roles"], default="centroid",
        help="centroid (default): the original country-centroid matrix. roles: cultivation/processing/"
        "consumption points from the rasters (run --stage points first); separate checkpoint and output files.",
    )
    parser.add_argument(
        "--product-class", choices=[*config.PRODUCT_CLASSES, "all"], default=config.DEFAULT_PRODUCT_CLASS,
        help=f"{config.DEFAULT_PRODUCT_CLASS} (default): ordinary urgency, no refrigeration. Any other "
        "urgency_temperature name routes with that class's own generalized-cost bundle (config.PRODUCT_CLASSES), "
        "applied on top of the same shared real-km graph. all: every class in one invocation. Centroid legs only "
        "for now.",
    )
    args = parser.parse_args()

    if args.stage in ("country_list", "all"):
        run_country_list()
    if args.stage == "points":
        run_points(use_cache=not args.no_graph_cache)
    if args.stage in ("journey", "all"):
        run_journey(
            resume=not args.no_resume, use_graph_cache=not args.no_graph_cache, workers=args.workers,
            legs=args.legs, product_class=args.product_class,
        )
    if args.stage in ("postprocess", "all"):
        run_postprocess(legs=args.legs, product_class=args.product_class)
