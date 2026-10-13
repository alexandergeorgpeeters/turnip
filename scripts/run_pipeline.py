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
    python scripts/run_pipeline.py --stage journey --product-class slow_ambient --workers 8   # one product class
    python scripts/run_pipeline.py --stage journey --product-class all --workers 8            # all 6 classes
    python scripts/run_pipeline.py --stage postprocess --product-class all                    # -> transport_distances_by_class.csv
    python scripts/run_pipeline.py --stage journey --legs roles --product-class all --workers 4   # role legs x 6 classes
    python scripts/run_pipeline.py --stage journey --legs all --product-class all --workers 4     # centroid + role legs, all classes (the v1 run)
    python scripts/run_pipeline.py --stage postprocess --legs all --product-class all             # -> by_class.csv and by_role.csv
    python scripts/run_pipeline.py --stage journey --product-class all --params data/params/candidate_a.csv   # an alternative cost parameter set

--params applies a CSV of cost parameters (only the keys it changes) over the registry
data/params/cost_parameters.csv for this run and its workers. It writes the SAME checkpoint and
output files as a default run: a checkpoint remembers the cost numbers it was built with, and
resuming it with other numbers stops with an error instead of mixing the two.

Per-crop cultivation (one cultivation point per country AND crop instead of one all-crops point; needs
`python scripts/compute_cultivation_by_crop.py` first, a big one-off computation):
    python scripts/run_pipeline.py --stage journey --legs roles --cultivation by-crop --crops coffee --workers 4   # smoke test, one crop
    python scripts/run_pipeline.py --stage journey --legs roles --cultivation by-crop --workers 8                  # all crops - hours
    python scripts/run_pipeline.py --stage postprocess --legs roles --cultivation by-crop                          # -> data/output/transport_distances_by_role_crop/<crop>.csv
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))


def _export_params_argument(argv):
    """--params must reach transport.config before it is imported (it builds PRODUCT_CLASSES at
    import, here and again in every spawned worker), so it is read from argv and handed over as
    an environment variable, which the workers inherit."""
    for i, arg in enumerate(argv):
        if arg == "--params" and i + 1 < len(argv):
            os.environ["TRANSPORT_COST_PARAMS"] = str(Path(argv[i + 1]).resolve())
        elif arg.startswith("--params="):
            os.environ["TRANSPORT_COST_PARAMS"] = str(Path(arg.split("=", 1)[1]).resolve())


_export_params_argument(sys.argv[1:])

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


def _parse_crops(crops):
    """"coffee,cocoa" -> ["coffee", "cocoa"]; None stays None (every crop)."""
    return [c.strip() for c in crops.split(",") if c.strip()] if crops else None


def _check_by_crop_args(legs, cultivation, crops):
    if cultivation == "by-crop" and legs != "roles":
        raise ValueError("--cultivation by-crop only applies to --legs roles")
    if crops and cultivation != "by-crop":
        raise ValueError("--crops only applies to --cultivation by-crop")


def run_journey_by_crop(countries, ports_list, airports_list, inland_port_list, resume, use_graph_cache, workers, crops):
    """Per-crop role legs: cultivation points per (country, crop) from
    data/raw/cultivation_points_by_crop.csv (scripts/compute_cultivation_by_crop.py).
    Sharded by origin country - see journey.compute_all_journeys' sharded
    mode for why (~21M pairs can't be one list / one checkpoint)."""
    if not config.CULTIVATION_POINTS_BY_CROP_CSV.exists():
        raise FileNotFoundError(
            f"{config.CULTIVATION_POINTS_BY_CROP_CSV} not found - run scripts/compute_cultivation_by_crop.py first"
        )
    role_points = country_points.load_role_points()
    cultivation_by_crop = country_points.load_cultivation_by_crop_points()
    origins, destinations, alias, replaced = journey.prepare_role_crop_run(
        countries, role_points, cultivation_by_crop, ports_list, airports_list, inland_port_list,
        use_graph_cache=use_graph_cache, crops=crops,
    )
    shard_dir = config.CROP_ROLE_JOURNEYS_DIR
    journey.write_point_aliases(shard_dir, alias, replaced)
    shards, total_pairs = journey.crop_role_shards(origins, destinations, shard_dir)
    print(f"{len(origins)} distinct cultivation origins ({len(alias)} crop points collapsed onto a coordinate-identical "
          f"one), {len(destinations)} destinations, {len(shards)} shards, {total_pairs} between-country journeys "
          f"({len(replaced)} points replaced by their centroid, unreachable from the network)")
    journey.compute_all_journeys(
        origins + destinations, ports_list, airports_list, inland_port_list, resume=resume,
        use_graph_cache=use_graph_cache, workers=workers, shards=shards,
        shard_path_for=lambda record: journey.crop_shard_path(shard_dir, record), total_pairs=total_pairs,
    )


def run_postprocess_by_crop(crops):
    """One CSV per crop in config.OUTPUT_ROLE_CROP_DIR, streamed shard by shard."""
    if not config.CULTIVATION_POINTS_BY_CROP_CSV.exists() or not config.CROP_ROLE_JOURNEYS_DIR.exists():
        print("no per-crop journeys found. Run --stage journey --legs roles --cultivation by-crop first.")
        return
    alias, _replaced = journey.load_point_aliases(config.CROP_ROLE_JOURNEYS_DIR)
    within_by_crop = (
        country_points.load_within_by_crop() if config.WITHIN_COUNTRY_BY_CROP_CSV.exists() else {}
    )
    if not within_by_crop:
        print("WARNING: no within-country-by-crop table - same-country legs fall back to the disk formula")
    summary = postprocess.write_role_crop_outputs(
        postprocess.load_countries_lookup(), country_points.load_cultivation_by_crop_points(), alias, within_by_crop,
        config.CROP_ROLE_JOURNEYS_DIR, config.OUTPUT_ROLE_CROP_DIR, crops,
    )
    if summary["missing"]:
        print(f"WARNING: {summary['missing']} journeys missing from the checkpoint (e.g. {summary['missing_examples'][:3]}) "
              f"- journey stage may not have finished; those rows have undecidable_reason 'not_computed'")
    print(f"wrote {summary['rows']} rows for {summary['crops']} crops to {config.OUTPUT_ROLE_CROP_DIR}")


def run_journey(resume, use_graph_cache, workers, legs="centroid", product_class=None, cultivation="all-crops", crops=None):
    product_class = product_class or config.DEFAULT_PRODUCT_CLASS
    _check_by_crop_args(legs, cultivation, crops)
    if legs == "all":
        # centroid matrix, then the role legs, each for the requested class(es)
        for part in ("centroid", "roles"):
            print(f"=== legs: {part} ===", flush=True)
            run_journey(resume, use_graph_cache, workers, part, product_class, cultivation, crops)
        return

    countries = country_list.load_countries()
    ports_list = ports.load_ports(countries=countries)
    airports_list = airports.load_airports()
    inland_port_list = inland_ports.load_inland_ports(existing_ports=ports_list)
    print(f"{len(countries)} countries, {len(ports_list)} ports, {len(inland_port_list)} inland ports, "
          f"{len(airports_list)} airports")
    if legs == "roles" and cultivation == "by-crop":
        run_journey_by_crop(countries, ports_list, airports_list, inland_port_list, resume, use_graph_cache, workers,
                            _parse_crops(crops))
        return
    if legs == "roles":
        role_points = country_points.load_role_points()
        points, pairs, replaced = journey.prepare_role_run(
            countries, role_points, ports_list, airports_list, inland_port_list, use_graph_cache=use_graph_cache
        )
        print(f"{len(points)} role points, {len(pairs)} between-country role journeys "
              f"({len(replaced)} points replaced by their centroid, unreachable from the network: {replaced})")
        # Points and pairs do not depend on the class (only the cost bundle does),
        # so they are prepared once and routed under each class's own factors.
        classes = config.PRODUCT_CLASSES if product_class == "all" else (product_class,)
        for cls in classes:
            jsonl_path, raw_path = config.CLASS_ROLE_JOURNEYS_PAIRS_JSONL[cls], config.CLASS_ROLE_JOURNEYS_RAW_JSON[cls]
            if len(classes) > 1:
                print(f"--- role legs, product class: {cls} ---", flush=True)
            journey.compute_all_journeys(
                points, ports_list, airports_list, inland_port_list, resume=resume, use_graph_cache=use_graph_cache,
                workers=workers, pairs=pairs, jsonl_path=jsonl_path, cost_factors=config.PRODUCT_CLASSES[cls],
            )
            nested = journey.fold_journeys_to_nested(jsonl_path)
            journey.write_journeys_raw(nested, raw_path)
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


def run_postprocess(legs="centroid", product_class=None, cultivation="all-crops", crops=None):
    product_class = product_class or config.DEFAULT_PRODUCT_CLASS
    _check_by_crop_args(legs, cultivation, crops)
    if legs == "all":
        for part in ("centroid", "roles"):
            run_postprocess(part, product_class, cultivation, crops)
        return

    if legs == "roles" and cultivation == "by-crop":
        run_postprocess_by_crop(_parse_crops(crops))
        return

    countries_lookup = postprocess.load_countries_lookup()
    if legs == "roles":
        # One class at a time, appended to one CSV: the all-class file has
        # ~1.45 M rows and is never held whole in memory.
        classes = config.PRODUCT_CLASSES if product_class == "all" else (product_class,)
        within = country_points.load_within_distances()
        total, first = 0, True
        for cls in classes:
            raw_path = config.CLASS_ROLE_JOURNEYS_RAW_JSON[cls]
            if not raw_path.exists():
                print(f"WARNING: {raw_path} not found - {cls} role rows skipped. "
                      f"Run --stage journey --legs roles --product-class {cls} first.")
                continue
            rows, missing = postprocess.build_role_rows(
                countries_lookup, postprocess.load_journeys_raw(raw_path), within, cls
            )
            if missing:
                print(f"WARNING: {len(missing)} {cls} role journeys missing (e.g. {missing[:3]}) "
                      f"- journey stage may not have finished")
            total += len(postprocess.write_role_outputs(rows, append=not first))
            first = False
        if first:
            print("no role journeys found. Run --stage journey --legs roles first.")
            return
        print(f"wrote {total} role rows to {config.OUTPUT_ROLE_CSV}")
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
        "--legs", choices=["centroid", "roles", "all"], default="centroid",
        help="centroid (default): the original country-centroid matrix. roles: cultivation/processing/"
        "consumption points from the rasters (run --stage points first); separate checkpoint and output files. "
        "all: centroid, then roles (the v1 release run: pair with --product-class all).",
    )
    parser.add_argument(
        "--product-class", choices=[*config.PRODUCT_CLASSES, "all"], default=config.DEFAULT_PRODUCT_CLASS,
        help=f"{config.DEFAULT_PRODUCT_CLASS} (default): ordinary urgency, no refrigeration. Any other "
        "urgency_temperature name routes with that class's own generalized-cost bundle (config.PRODUCT_CLASSES), "
        "applied on top of the same shared real-km graph. all: every class in one invocation. Not with "
        "--cultivation by-crop (that run uses the CROP_PRODUCT_CLASSES mapping).",
    )
    parser.add_argument(
        "--cultivation", choices=["all-crops", "by-crop"], default="all-crops",
        help="Only with --legs roles. all-crops (default): one cultivation point per country from the summed crop "
        "layer. by-crop: one point per country AND crop (data/raw/cultivation_points_by_crop.csv, from "
        "scripts/compute_cultivation_by_crop.py); sharded checkpoints in data/raw/journeys_role_crop/ and one output "
        "CSV per crop in data/output/transport_distances_by_role_crop/. Hours of compute at full size.",
    )
    parser.add_argument(
        "--crops", default=None,
        help="Only with --cultivation by-crop: comma-separated crop names (CROPGRIDS file names, e.g. coffee,cocoa) "
        "to restrict the run to - the way to smoke-test before committing to all ~173.",
    )
    parser.add_argument(
        "--params", default=None,
        help="CSV of cost parameters (key,value; only the keys it changes) applied over "
        "data/params/cost_parameters.csv for this run, e.g. data/params/candidate_a.csv.",
    )
    args = parser.parse_args()
    print(f"cost parameters: {config.COST_PARAMS_FILE or config.COST_PARAMETERS_CSV} "
          f"(fingerprint {config.DEFAULT_COST_PARAMS.fingerprint()})", flush=True)

    if args.stage in ("country_list", "all"):
        run_country_list()
    if args.stage == "points":
        run_points(use_cache=not args.no_graph_cache)
    if args.stage in ("journey", "all"):
        run_journey(
            resume=not args.no_resume, use_graph_cache=not args.no_graph_cache, workers=args.workers,
            legs=args.legs, product_class=args.product_class, cultivation=args.cultivation, crops=args.crops,
        )
    if args.stage in ("postprocess", "all"):
        run_postprocess(legs=args.legs, product_class=args.product_class, cultivation=args.cultivation, crops=args.crops)
