"""Stage 2: add self-distances, expand journeys_raw.json into the full
(both-directions + self-rows) wide deliverable.
"""

import csv
import json

import pandas as pd

from transport import config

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
    "journey_transfer_km",
    "journey_total_km",
    "journey_undecidable_reason",
]

JOURNEY_UNDECIDABLE_FIELDS = {
    "mode_sequence": None,
    "road_km": None,
    "rail_km": None,
    "sea_km": None,
    "air_km": None,
    "transfer_km": None,
    "total_km": None,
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


def build_expanded_rows(countries_lookup, journeys_nested=None):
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
                    "transfer_km": 0.0,
                    "total_km": d["road"],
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
                    "journey_transfer_km": j["transfer_km"],
                    "journey_total_km": j["total_km"],
                    "journey_undecidable_reason": j.get("undecidable_reason"),
                }
            )
    return rows, missing_journey_pairs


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
