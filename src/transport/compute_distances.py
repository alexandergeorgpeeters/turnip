"""Compute road/sea/air/rail distances between every pair of countries in
data/raw/country_list.csv, checkpointing to data/raw/distances_pairs.jsonl
(resumable) and folding the result into data/raw/distances_raw.json.

Method:
- air  = geodesic distance * AIR_CIRCUITY_FACTOR (ported from Ecobalyse)
- road = geodesic distance * ROAD_CIRCUITY_FACTOR, if road-connected, else
  null (ported from Ecobalyse)
- sea  = searoute python package (per-pair try/except; null + logged on
  failure) (ported from Ecobalyse)
- rail = scgraph's world_railways geograph, real network-routed (per-pair
  try/except; null + logged on failure) - new, not part of Ecobalyse's
  method (see rail_graph.py)
"""

import csv
import json
from concurrent.futures import ProcessPoolExecutor

import geopy.distance
import searoute
from tqdm import tqdm

from transport import config, rail_graph, road_graph


def load_countries(path=config.COUNTRY_LIST_CSV):
    with open(path, newline="", encoding="utf-8") as f:
        countries = [
            {
                "alpha_2": row["alpha_2"],
                "alpha_3": row["alpha_3"],
                "name": row["name"],
                "lat": float(row["lat"]),
                "lon": float(row["lon"]),
                "borders": row["borders"].split(";") if row["borders"] else [],
            }
            for row in csv.DictReader(f)
        ]
    countries.sort(key=lambda c: c["alpha_2"])
    return countries


def prepare_countries(countries):
    """Attach component_id (road-connectivity) to each country dict."""
    component_of = road_graph.build_road_components(countries)
    return road_graph.attach_component_ids(countries, component_of)


def compute_pair(country_a, country_b):
    """Pure function: two prepared country dicts -> one result dict.
    Stateless by design so it can be handed to ProcessPoolExecutor.map."""
    geodesic_km = geopy.distance.distance(
        (country_a["lat"], country_a["lon"]), (country_b["lat"], country_b["lon"])
    ).km

    connected = road_graph.is_road_connected(country_a, country_b)
    road_km = round(config.ROAD_CIRCUITY_FACTOR * geodesic_km) if connected else None
    air_km = round(config.AIR_CIRCUITY_FACTOR * geodesic_km)

    sea_km = None
    sea_error = None
    try:
        route = searoute.searoute(
            [country_a["lon"], country_a["lat"]],
            [country_b["lon"], country_b["lat"]],
            units="km",
        )
        sea_km = round(route.properties["length"])
    except Exception as e:  # noqa: BLE001 - deliberately broad, logged per-pair
        sea_error = f"{type(e).__name__}: {e}"

    rail_km, rail_error = rail_graph.rail_distance_km(country_a, country_b)

    return {
        "from": country_a["alpha_2"],
        "to": country_b["alpha_2"],
        "road": road_km,
        "sea": sea_km,
        "air": air_km,
        "rail": rail_km,
        "sea_error": sea_error,
        "rail_error": rail_error,
    }


def _load_existing_keys(path):
    keys = set()
    if path.exists():
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    rec = json.loads(line)
                    keys.add((rec["from"], rec["to"]))
    return keys


def compute_all(countries, resume=True, workers=1):
    """Compute all unordered pairs, appending each result to
    distances_pairs.jsonl as it's produced (resumable checkpoint)."""
    jsonl_path = config.DISTANCES_PAIRS_JSONL
    jsonl_path.parent.mkdir(parents=True, exist_ok=True)

    existing_keys = _load_existing_keys(jsonl_path) if resume else set()

    pairs = [
        (a, b)
        for i, a in enumerate(countries)
        for b in countries[i + 1 :]
        if (a["alpha_2"], b["alpha_2"]) not in existing_keys
    ]
    print(f"{len(existing_keys)} pairs already computed, {len(pairs)} remaining")

    failed_sea = []
    failed_rail = []
    error_keys = ("sea_error", "rail_error")
    with open(jsonl_path, "a", encoding="utf-8") as out:
        if workers <= 1:
            results = (compute_pair(a, b) for a, b in pairs)
        else:
            executor = ProcessPoolExecutor(max_workers=workers)
            results = executor.map(compute_pair, [a for a, b in pairs], [b for a, b in pairs])

        for result in tqdm(results, total=len(pairs)):
            if result["sea_error"]:
                failed_sea.append(result)
            if result["rail_error"]:
                failed_rail.append(result)
            out.write(json.dumps({k: v for k, v in result.items() if k not in error_keys}) + "\n")
            out.flush()

        if workers > 1:
            executor.shutdown()

    if failed_sea:
        with open(config.FAILED_SEA_PAIRS_LOG, "a", encoding="utf-8") as log:
            for result in failed_sea:
                log.write(f"{result['from']}-{result['to']}: {result['sea_error']}\n")
    if failed_rail:
        with open(config.FAILED_RAIL_PAIRS_LOG, "a", encoding="utf-8") as log:
            for result in failed_rail:
                log.write(f"{result['from']}-{result['to']}: {result['rail_error']}\n")
    print(f"{len(failed_sea)} sea-distance failures this run (see {config.FAILED_SEA_PAIRS_LOG})")
    print(f"{len(failed_rail)} rail-distance failures this run (see {config.FAILED_RAIL_PAIRS_LOG})")


def fold_to_nested(jsonl_path=config.DISTANCES_PAIRS_JSONL):
    """{from: {to: {road, sea, air, rail}}}. road/sea/air shape matches
    Ecobalyse's distances_raw.json; rail is an addition not present there."""
    nested = {}
    with open(jsonl_path, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            rec = json.loads(line)
            nested.setdefault(rec["from"], {})[rec["to"]] = {
                "road": rec["road"],
                "sea": rec["sea"],
                "air": rec["air"],
                "rail": rec["rail"],
            }
    return nested


def write_distances_raw(nested, path=config.DISTANCES_RAW_JSON):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(nested, f)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--no-resume", action="store_true")
    args = parser.parse_args()

    countries = prepare_countries(load_countries())
    print(f"{len(countries)} countries, {len(countries) * (len(countries) - 1) // 2} pairs")
    compute_all(countries, resume=not args.no_resume, workers=args.workers)

    nested = fold_to_nested()
    write_distances_raw(nested)
    print(f"wrote {config.DISTANCES_RAW_JSON}")
