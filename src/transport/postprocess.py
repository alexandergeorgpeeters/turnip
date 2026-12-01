"""Stage 2: add self-distances, expand journeys_raw.json into the full
(both-directions + self-rows) wide deliverable.
"""

import csv
import json
from pathlib import Path

import pandas as pd

from transport import config, country_points

ID_COLUMNS = [
    "origin_iso2",
    "origin_iso3",
    "origin_name",
    "destination_iso2",
    "destination_iso3",
    "destination_name",
]

WIDE_COLUMNS = ID_COLUMNS + [
    "journey_mode_sequence",
    "journey_road_km",
    "journey_rail_km",
    "journey_sea_km",
    "journey_air_km",
    "journey_waterway_km",
    "journey_ferry_km",
    "journey_transfer_km",
    "journey_total_km",
    "journey_total_cost_eur_per_tonne",
    "journey_undecidable_reason",
]

JOURNEY_UNDECIDABLE_FIELDS = {
    "mode_sequence": None,
    "road_km": None,
    "rail_km": None,
    "sea_km": None,
    "air_km": None,
    "waterway_km": None,
    "ferry_km": None,
    "transfer_km": None,
    "total_km": None,
    "total_cost_eur_per_tonne": None,
}


def load_countries_lookup(path=config.COUNTRY_LIST_CSV):
    with open(path, newline="", encoding="utf-8") as f:
        return {
            row["alpha_2"]: {
                "alpha_3": row["alpha_3"],
                "name": row["name"],
                "area_km2": float(row["area_km2"]) if row["area_km2"] else None,
            }
            for row in csv.DictReader(f)
        }


def load_journeys_raw(path=config.JOURNEYS_RAW_JSON):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def get_journey(nested, origin, destination):
    """journeys_raw.json stores one direction per unordered pair - journey
    totals are direction-independent (the combined graph is undirected),
    but mode_sequence lists modes in traversal order, so the reverse
    direction needs it literally reversed (e.g. "road,sea,rail" ->
    "rail,sea,road")."""
    if origin in nested and destination in nested[origin]:
        return nested[origin][destination]
    if destination in nested and origin in nested[destination]:
        record = dict(nested[destination][origin])
        if record.get("mode_sequence"):
            record["mode_sequence"] = ",".join(reversed(record["mode_sequence"].split(",")))
        return record
    return None


def compute_self_distance(area_km2):
    """Intra-country domestic-transport distance, modeling the country as a
    circular disk of its real land area (see config.SELF_DISTANCE_DISK_COEFFICIENT
    for the derivation). Applied identically to road/air/rail; sea stays None
    (no domestic sea leg modeled). Falls back to config.SELF_DISTANCE_FALLBACK
    if area is unavailable."""
    if area_km2 is None:
        return config.SELF_DISTANCE_FALLBACK
    mean_km = round(config.SELF_DISTANCE_DISK_COEFFICIENT * area_km2**0.5)
    return {"road": mean_km, "sea": None, "air": mean_km, "rail": mean_km}


def compute_self_cost(self_km, cost_factors):
    """EUR/tonne for an intra-country domestic leg of self_km real km, under
    one product class's cost_factors. Not covered by
    docs/explanation/generalized-cost.md (it only specifies inter-country,
    hub-crossing routes) - this project's own extrapolation: the road per-km
    generalized cost (money + time-value-of-money), with no transfer fee
    (there's no hub crossing for a same-country leg), with the same road
    rest-time rule as routed legs: the first road_free_km at the short-haul
    rate, the remainder at the long-haul rate. None if self_km is None
    (config.SELF_DISTANCE_FALLBACK's sea entry)."""
    if self_km is None:
        return None
    long_rate = cost_factors.get("road_long", cost_factors["road"])
    free_km = min(self_km, cost_factors.get("road_free_km", self_km))
    return round(free_km * cost_factors["road"] + (self_km - free_km) * long_rate, 2)


def build_expanded_rows(countries_lookup, journeys_nested=None, cost_factors=None):
    cost_factors = cost_factors or config.PRODUCT_CLASSES[config.DEFAULT_PRODUCT_CLASS]
    codes = sorted(countries_lookup.keys())
    rows = []
    missing_journey_pairs = []

    for origin in codes:
        for destination in codes:
            if origin == destination:
                d = compute_self_distance(countries_lookup[origin]["area_km2"])
                # Self-journeys reuse the self-distance figure directly (no
                # port/airport routing applies intra-country) rather than
                # running the graph search for a same-country pair.
                j = {
                    "mode_sequence": "road" if d["road"] is not None else None,
                    "road_km": d["road"],
                    "rail_km": 0.0,
                    "sea_km": 0.0,
                    "air_km": 0.0,
                    "waterway_km": 0.0,
                    "ferry_km": 0.0,
                    "transfer_km": 0.0,
                    "total_km": d["road"],
                    "total_cost_eur_per_tonne": compute_self_cost(d["road"], cost_factors),
                }
            elif journeys_nested is not None:
                j = get_journey(journeys_nested, origin, destination)
                if j is None:
                    missing_journey_pairs.append((origin, destination))
                    j = JOURNEY_UNDECIDABLE_FIELDS
            else:
                j = JOURNEY_UNDECIDABLE_FIELDS

            rows.append(
                {
                    "origin_iso2": origin,
                    "origin_iso3": countries_lookup[origin]["alpha_3"],
                    "origin_name": countries_lookup[origin]["name"],
                    "destination_iso2": destination,
                    "destination_iso3": countries_lookup[destination]["alpha_3"],
                    "destination_name": countries_lookup[destination]["name"],
                    "journey_mode_sequence": j["mode_sequence"],
                    "journey_road_km": j["road_km"],
                    "journey_rail_km": j["rail_km"],
                    "journey_sea_km": j["sea_km"],
                    "journey_air_km": j["air_km"],
                    "journey_waterway_km": j["waterway_km"],
                    "journey_ferry_km": j.get("ferry_km", 0.0),
                    "journey_transfer_km": j["transfer_km"],
                    "journey_total_km": j["total_km"],
                    "journey_total_cost_eur_per_tonne": j.get("total_cost_eur_per_tonne"),
                    "journey_undecidable_reason": j.get("undecidable_reason"),
                }
            )
    return rows, missing_journey_pairs


# --- role-specific (cultivation / processing / consumption) legs ---

ROLE_ID_COLUMNS = ["origin_iso2", "origin_iso3", "origin_role", "destination_iso2", "destination_iso3", "destination_role"]
ROLE_WIDE_COLUMNS = ROLE_ID_COLUMNS + ["product_class"] + WIDE_COLUMNS[len(ID_COLUMNS):] + ["distance_source"]

# Ordered role pairs in the output: the computed legs (P->P included) plus P->C
# (fertilizer: processed, then used as an input to cultivation), which is C->P
# read backwards.
ROLE_OUTPUT_LEGS = tuple(config.ROLE_LEGS) + (("processing", "cultivation"),)


def soft_cap_km(km, cap=None, sharpness=None):
    """Smooth minimum of km and cap: km / (1 + (km / cap) ** p) ** (1 / p).
    The identity for km well below cap, monotone, always below both km and cap
    and tending to cap for large km; p -> infinity is the hard cap
    (config.WITHIN_COUNTRY_CAP_KM / _SHARPNESS, decision 0026)."""
    cap = config.WITHIN_COUNTRY_CAP_KM if cap is None else cap
    p = config.WITHIN_COUNTRY_CAP_SHARPNESS if sharpness is None else sharpness
    return km / (1.0 + (km / cap) ** p) ** (1.0 / p)


def within_country_journey(alpha_2, role_a, role_b, within, area_km2, cost_factors=None):
    """(journey dict, distance_source) for a leg whose ends are in the SAME
    country: the raster-weighted mean great-circle distance x
    config.ROAD_CIRCUITY, or the old disk formula when the country had too few
    weighted cells for one of the two roles (see country_points); either one
    then soft-capped (soft_cap_km) before it is rounded and priced. Shaped like
    the self-distance rows of the centroid output (all road)."""
    cost_factors = cost_factors or config.PRODUCT_CLASSES[config.DEFAULT_PRODUCT_CLASS]
    entry = within.get(country_points.within_key(alpha_2, role_a, role_b))
    if entry and entry["mean_gc_km"] is not None:
        km, source = round(soft_cap_km(entry["mean_gc_km"] * config.ROAD_CIRCUITY)), "within_raster"
    else:
        km, source = round(soft_cap_km(compute_self_distance(area_km2)["road"])), "within_disk_fallback"
    return (
        {"mode_sequence": "road", "road_km": km, "rail_km": 0.0, "sea_km": 0.0, "air_km": 0.0,
         "waterway_km": 0.0, "ferry_km": 0.0, "transfer_km": 0.0, "total_km": km,
         "total_cost_eur_per_tonne": compute_self_cost(km, cost_factors)},
        source,
    )


def build_role_rows(countries_lookup, journeys_nested, within, product_class=None):
    """Long-format rows, one per (origin country, destination country, ordered
    role pair in ROLE_OUTPUT_LEGS) for ONE product class: between-country legs
    come from the role journeys ("XX|role" keys - get_journey already looks a
    pair up in either direction and reverses mode_sequence, which is exactly
    the P->C transposition), same-country legs from the within-country table,
    priced with that class's cost factors. product_class=None is the default
    class."""
    product_class = product_class or config.DEFAULT_PRODUCT_CLASS
    cost_factors = config.PRODUCT_CLASSES[product_class]
    codes = sorted(countries_lookup)
    rows, missing = [], []
    for role_from, role_to in ROLE_OUTPUT_LEGS:
        for origin in codes:
            for destination in codes:
                if origin == destination:
                    j, source = within_country_journey(
                        origin, role_from, role_to, within, countries_lookup[origin]["area_km2"], cost_factors
                    )
                else:
                    j = get_journey(journeys_nested, f"{origin}|{role_from}", f"{destination}|{role_to}")
                    source = "network"
                    if j is None:
                        missing.append((origin, role_from, destination, role_to, product_class))
                        j = JOURNEY_UNDECIDABLE_FIELDS
                rows.append(
                    {
                        "origin_iso2": origin,
                        "origin_iso3": countries_lookup[origin]["alpha_3"],
                        "origin_role": role_from,
                        "destination_iso2": destination,
                        "destination_iso3": countries_lookup[destination]["alpha_3"],
                        "destination_role": role_to,
                        "product_class": product_class,
                        "journey_mode_sequence": j["mode_sequence"],
                        "journey_road_km": j["road_km"],
                        "journey_rail_km": j["rail_km"],
                        "journey_sea_km": j["sea_km"],
                        "journey_air_km": j["air_km"],
                        "journey_waterway_km": j["waterway_km"],
                        "journey_ferry_km": j.get("ferry_km", 0.0),
                        "journey_transfer_km": j["transfer_km"],
                        "journey_total_km": j["total_km"],
                        "journey_total_cost_eur_per_tonne": j.get("total_cost_eur_per_tonne"),
                        "journey_undecidable_reason": j.get("undecidable_reason"),
                        "distance_source": source,
                    }
                )
    return rows, missing


def write_role_outputs(rows, append=False):
    """append=True adds one class's rows to an existing file (no header): the
    1.45 M-row all-class file is written class by class instead of held whole."""
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(rows, columns=ROLE_WIDE_COLUMNS)
    df.to_csv(config.OUTPUT_ROLE_CSV, index=False, mode="a" if append else "w", header=not append)
    return df


# --- per-crop role legs (--legs roles --cultivation by-crop) ---

# Same columns as the classic role output, plus which crop the cultivation end
# is, and whether that crop's cultivation point was a real raster medoid or a
# centroid fallback (most crops occupy too few cells in most countries).
ROLE_CROP_WIDE_COLUMNS = (
    ROLE_ID_COLUMNS + ["crop"] + WIDE_COLUMNS[len(ID_COLUMNS):] + ["distance_source", "cultivation_point_source"]
)


def _reverse_mode_sequence(mode_sequence):
    return ",".join(reversed(mode_sequence.split(","))) if mode_sequence else mode_sequence


def _read_shard(path):
    """{from: {to: journey record}} of ONE per-origin-country checkpoint
    shard (~85k records at most) - the only journey data ever held in memory
    at a time by write_role_crop_outputs. Later records win, as in
    journey.fold_journeys_to_nested."""
    nested = {}
    if path.exists():
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    rec = json.loads(line)
                    nested.setdefault(rec["from"], {})[rec["to"]] = rec
    return nested


def _role_crop_row(countries_lookup, origin, origin_role, destination, destination_role, crop, j, source, point_source,
                   mode_sequence):
    return {
        "origin_iso2": origin,
        "origin_iso3": countries_lookup[origin]["alpha_3"],
        "origin_role": origin_role,
        "destination_iso2": destination,
        "destination_iso3": countries_lookup[destination]["alpha_3"],
        "destination_role": destination_role,
        "crop": crop,
        "journey_mode_sequence": mode_sequence,
        "journey_road_km": j["road_km"],
        "journey_rail_km": j["rail_km"],
        "journey_sea_km": j["sea_km"],
        "journey_air_km": j["air_km"],
        "journey_waterway_km": j["waterway_km"],
        "journey_ferry_km": j.get("ferry_km", 0.0),
        "journey_transfer_km": j["transfer_km"],
        "journey_total_km": j["total_km"],
        "journey_total_cost_eur_per_tonne": j.get("total_cost_eur_per_tonne"),
        "journey_undecidable_reason": j.get("undecidable_reason"),
        "distance_source": source,
        "cultivation_point_source": point_source,
    }


_NOT_COMPUTED = {**JOURNEY_UNDECIDABLE_FIELDS, "undecidable_reason": "not_computed"}


def write_role_crop_outputs(countries_lookup, cultivation_by_crop, alias, within_by_crop, shard_dir, out_dir, crops=None):
    """Streams the per-crop role output to one CSV per crop
    (out_dir/<crop>.csv, ~181k rows each: C->P, C->U and P->C for every
    ordered country pair) without ever holding more than ONE origin
    country's checkpoint shard in memory - the full output is ~31M rows.

    Loops origin-country shards (journey.crop_role_shards); for every crop
    point of that country it emits, per destination country: C->P and C->U
    from the shard's journeys (looked up under alias.get(key, key), because a
    crop whose point collapsed onto a coordinate-identical one was only routed
    once - journey.dedupe_points_by_coordinates), P->C as that C->P journey
    reversed, and same-country legs from the within-country-by-crop table
    exactly as within_country_journey does for the classic role output.
    Rows land in origin-country order, deterministic. A journey missing from
    the checkpoint becomes an undecidable row with reason "not_computed"
    (distinct from a routed-but-unreachable "no_path") and is counted.

    Returns {"rows", "crops", "missing", "missing_examples"}."""
    from transport import journey  # lazy: keeps this module free of the scgraph stack until a per-crop write

    codes = sorted(countries_lookup)
    wanted = None if crops is None else set(crops)
    crops_by_country = {}
    for alpha_2, crop in sorted(cultivation_by_crop):
        if alpha_2 in countries_lookup and (wanted is None or crop in wanted):
            crops_by_country.setdefault(alpha_2, []).append(crop)
    all_crops = sorted({crop for cs in crops_by_country.values() for crop in cs})

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    handles, writers = {}, {}
    n_rows, n_missing, missing_examples = 0, 0, []
    try:
        for crop in all_crops:
            handle = open(out_dir / f"{crop}.csv", "w", newline="", encoding="utf-8")
            handles[crop] = handle
            writers[crop] = csv.DictWriter(handle, fieldnames=ROLE_CROP_WIDE_COLUMNS)
            writers[crop].writeheader()

        for origin in codes:
            origin_crops = crops_by_country.get(origin)
            if not origin_crops:
                continue
            shard = _read_shard(Path(shard_dir) / f"{origin}.jsonl")
            for crop in origin_crops:
                key = journey.role_point_key(origin, "cultivation", crop)
                journeys = shard.get(alias.get(key, key), {})
                point_source = cultivation_by_crop[(origin, crop)]["source"]
                writer = writers[crop]
                for destination in codes:
                    for role_b in ("processing", "consumption"):
                        if origin == destination:
                            entry = within_by_crop.get((origin, crop, role_b))
                            j, source = within_country_journey(
                                origin, "cultivation", role_b,
                                {(origin, "cultivation", role_b): entry} if entry else {},
                                countries_lookup[origin]["area_km2"],
                            )
                        else:
                            j = journeys.get(journey.role_point_key(destination, role_b))
                            source = "network"
                            if j is None:
                                n_missing += 1
                                if len(missing_examples) < 20:
                                    missing_examples.append((origin, crop, destination, role_b))
                                j = _NOT_COMPUTED
                        writer.writerow(_role_crop_row(
                            countries_lookup, origin, "cultivation", destination, role_b, crop, j, source, point_source,
                            j["mode_sequence"],
                        ))
                        n_rows += 1
                        if role_b == "processing":  # P->C: this same journey, read backwards
                            writer.writerow(_role_crop_row(
                                countries_lookup, destination, "processing", origin, "cultivation", crop, j, source,
                                point_source, _reverse_mode_sequence(j["mode_sequence"]),
                            ))
                            n_rows += 1
    finally:
        for handle in handles.values():
            handle.close()
    return {"rows": n_rows, "crops": len(all_crops), "missing": n_missing, "missing_examples": missing_examples}


# --- product classes (bulk / fresh / refrigerated - see config.PRODUCT_CLASSES) ---

CLASS_ID_COLUMNS = ID_COLUMNS + ["product_class"]
CLASS_WIDE_COLUMNS = CLASS_ID_COLUMNS + WIDE_COLUMNS[len(ID_COLUMNS):]


def build_class_rows(countries_lookup, classes_nested):
    """Long-format rows, one per (origin, destination, product_class) for
    each of config.PRODUCT_CLASSES's 6 classes (urgency x temperature - all
    peers, no privileged "default" class left out). `classes_nested` is
    {product_class: journeys_nested} - one nested dict per class, the same
    shape load_journeys_raw() already produces. Product class doesn't change
    which POINTS get routed (still plain country codes) - only the graph/cost
    factors used to route them - so there's no composite point key here, just
    an extra dimension column.

    Same-country rows reuse compute_self_distance for the km figure (mode-
    agnostic - this pipeline doesn't model a product-class difference in
    domestic, short-haul DISTANCE) but compute_self_cost with that class's
    own cost_factors for the EUR figure, so fresh/refrigerated domestic legs
    correctly cost more per km than bulk/ambient ones even over the same
    distance."""
    codes = sorted(countries_lookup)
    rows, missing = [], []
    for cls in config.PRODUCT_CLASSES:
        cost_factors = config.PRODUCT_CLASSES[cls]
        journeys_nested = classes_nested.get(cls, {})
        for origin in codes:
            for destination in codes:
                if origin == destination:
                    d = compute_self_distance(countries_lookup[origin]["area_km2"])
                    j = {
                        "mode_sequence": "road" if d["road"] is not None else None,
                        "road_km": d["road"], "rail_km": 0.0, "sea_km": 0.0, "air_km": 0.0,
                        "waterway_km": 0.0, "ferry_km": 0.0, "transfer_km": 0.0, "total_km": d["road"],
                        "total_cost_eur_per_tonne": compute_self_cost(d["road"], cost_factors),
                    }
                else:
                    j = get_journey(journeys_nested, origin, destination)
                    if j is None:
                        missing.append((origin, destination, cls))
                        j = JOURNEY_UNDECIDABLE_FIELDS
                rows.append(
                    {
                        "origin_iso2": origin,
                        "origin_iso3": countries_lookup[origin]["alpha_3"],
                        "origin_name": countries_lookup[origin]["name"],
                        "destination_iso2": destination,
                        "destination_iso3": countries_lookup[destination]["alpha_3"],
                        "destination_name": countries_lookup[destination]["name"],
                        "product_class": cls,
                        "journey_mode_sequence": j["mode_sequence"],
                        "journey_road_km": j["road_km"],
                        "journey_rail_km": j["rail_km"],
                        "journey_sea_km": j["sea_km"],
                        "journey_air_km": j["air_km"],
                        "journey_waterway_km": j["waterway_km"],
                        "journey_ferry_km": j.get("ferry_km", 0.0),
                        "journey_transfer_km": j["transfer_km"],
                        "journey_total_km": j["total_km"],
                        "journey_total_cost_eur_per_tonne": j.get("total_cost_eur_per_tonne"),
                        "journey_undecidable_reason": j.get("undecidable_reason"),
                    }
                )
    return rows, missing


def write_class_outputs(rows):
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(rows, columns=CLASS_WIDE_COLUMNS)
    df.to_csv(config.OUTPUT_CLASS_CSV, index=False)
    return df


def write_outputs(rows):
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(rows, columns=WIDE_COLUMNS)
    df.to_csv(config.OUTPUT_WIDE_CSV, index=False)
    return df


if __name__ == "__main__":
    countries_lookup = load_countries_lookup()
    journeys_nested = load_journeys_raw() if config.JOURNEYS_RAW_JSON.exists() else None
    if journeys_nested is None:
        print(f"WARNING: {config.JOURNEYS_RAW_JSON} not found - journey_* columns will be empty. "
              "Run the journey stage first if you want them populated.")

    rows, missing_journey_pairs = build_expanded_rows(countries_lookup, journeys_nested)
    if journeys_nested is not None and missing_journey_pairs:
        print(
            f"WARNING: {len(missing_journey_pairs)} pairs missing from journeys_raw.json "
            f"(e.g. {missing_journey_pairs[:5]}) - journey stage may not have finished."
        )
    elif journeys_nested is not None:
        print(f"completeness check passed: all {len(countries_lookup)}^2 pairs present")

    df = write_outputs(rows)
    print(f"wrote {config.OUTPUT_WIDE_CSV} ({len(df)} rows)")
