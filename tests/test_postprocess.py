import csv
import json

import pandas as pd

from transport import config, postprocess


def test_self_distance_scales_with_area():
    area_km2 = 551695.0  # France
    lookup = {"FR": {"alpha_3": "FRA", "name": "France", "area_km2": area_km2}}
    rows, missing_journeys = postprocess.build_expanded_rows(lookup)
    assert missing_journeys == []
    assert len(rows) == 1
    row = rows[0]
    expected_km = round(config.SELF_DISTANCE_DISK_COEFFICIENT * area_km2**0.5)
    assert row["origin_iso2"] == row["destination_iso2"] == "FR"
    # self-journeys reuse the self-distance figure directly (road-only)
    assert row["journey_mode_sequence"] == "road"
    assert row["journey_road_km"] == expected_km
    assert row["journey_rail_km"] == 0.0
    assert row["journey_sea_km"] == 0.0
    assert row["journey_total_km"] == expected_km
    assert row["journey_undecidable_reason"] is None


def test_self_distance_falls_back_when_area_missing():
    lookup = {"VA": {"alpha_3": "VAT", "name": "Vatican City", "area_km2": None}}
    rows, _ = postprocess.build_expanded_rows(lookup)
    row = rows[0]
    assert row["journey_road_km"] == config.SELF_DISTANCE_FALLBACK["road"]


def test_journey_bidirectional_lookup_reverses_mode_sequence():
    lookup = {
        "BE": {"alpha_3": "BEL", "name": "Belgium", "area_km2": 30528.0},
        "FR": {"alpha_3": "FRA", "name": "France", "area_km2": 551695.0},
    }
    journeys_nested = {
        "BE": {
            "FR": {
                "mode_sequence": "road,sea,rail",
                "road_km": 10.0,
                "rail_km": 20.0,
                "sea_km": 300.0,
                "air_km": 0.0,
                "waterway_km": 0.0,
                "transfer_km": 0.0,
                "total_km": 330.0,
                "undecidable_reason": None,
            }
        }
    }
    rows, missing_journeys = postprocess.build_expanded_rows(lookup, journeys_nested)
    assert missing_journeys == []
    by_pair = {(r["origin_iso2"], r["destination_iso2"]): r for r in rows}
    assert by_pair[("BE", "FR")]["journey_mode_sequence"] == "road,sea,rail"
    assert by_pair[("FR", "BE")]["journey_mode_sequence"] == "rail,sea,road"
    assert by_pair[("BE", "FR")]["journey_total_km"] == 330.0
    assert by_pair[("FR", "BE")]["journey_total_km"] == 330.0


def test_missing_journey_pair_is_reported_not_silently_dropped():
    lookup = {
        "BE": {"alpha_3": "BEL", "name": "Belgium", "area_km2": 30528.0},
        "FR": {"alpha_3": "FRA", "name": "France", "area_km2": 551695.0},
    }
    journeys_nested = {}  # journey stage never ran for this pair
    rows, missing_journeys = postprocess.build_expanded_rows(lookup, journeys_nested)
    assert ("BE", "FR") in missing_journeys
    by_pair = {(r["origin_iso2"], r["destination_iso2"]): r for r in rows}
    assert by_pair[("BE", "FR")]["journey_total_km"] is None


def test_compute_self_cost_scales_with_road_cost_factor_and_handles_none():
    bulk = config.PRODUCT_CLASSES["slow_ambient"]
    fresh = config.PRODUCT_CLASSES["fast_refrigerated"]
    assert postprocess.compute_self_cost(100.0, bulk) == round(100.0 * bulk["road"], 2)
    # fast_refrigerated's road cost (high VOT + reefer surcharge) is pricier per km than slow_ambient's
    assert postprocess.compute_self_cost(100.0, fresh) > postprocess.compute_self_cost(100.0, bulk)
    assert postprocess.compute_self_cost(None, bulk) is None


def test_compute_self_cost_applies_the_road_rest_time_rule_beyond_the_free_distance():
    normal = config.PRODUCT_CLASSES["medium_ambient"]
    free = normal["road_free_km"]
    assert postprocess.compute_self_cost(free - 100, normal) == round((free - 100) * normal["road"], 2)
    assert postprocess.compute_self_cost(free + 500, normal) == round(free * normal["road"] + 500 * normal["road_long"], 2)


def test_role_rows_cover_all_legs_transpose_p_to_c_and_use_within_country_table():
    lookup = {
        "AA": {"alpha_3": "AAA", "name": "A", "area_km2": 10000.0},
        "BB": {"alpha_3": "BBB", "name": "B", "area_km2": 10000.0},
    }
    ok = {"mode_sequence": "road,sea", "road_km": 10.0, "rail_km": 0.0, "sea_km": 90.0, "air_km": 0.0, "waterway_km": 0.0, "transfer_km": 0.0, "total_km": 100.0, "undecidable_reason": None}
    nested = {"AA|cultivation": {"BB|processing": ok, "BB|consumption": ok},
              "AA|processing": {"BB|consumption": ok, "BB|processing": ok},  # P->P stored once, AA -> BB
              "BB|cultivation": {"AA|processing": ok, "AA|consumption": ok}, "BB|processing": {"AA|consumption": ok}}
    within = {("AA", "cultivation", "processing"): {"mean_gc_km": 100.0, "source": "raster"},
              ("AA", "processing", "consumption"): {"mean_gc_km": None, "source": "disk_fallback"},
              ("AA", "processing", "processing"): {"mean_gc_km": 40.0, "source": "raster"}}

    rows, missing = postprocess.build_role_rows(lookup, nested, within)

    assert missing == []
    assert len(rows) == 5 * 2 * 2  # 5 ordered role pairs x 2 x 2 countries
    assert {r["product_class"] for r in rows} == {config.DEFAULT_PRODUCT_CLASS}
    by = {(r["origin_iso2"], r["origin_role"], r["destination_iso2"], r["destination_role"]): r for r in rows}

    # P->C is C->P read backwards: AA processing -> BB cultivation == BB cultivation -> AA processing, reversed
    p_to_c = by[("AA", "processing", "BB", "cultivation")]
    assert p_to_c["journey_total_km"] == 100.0 and p_to_c["journey_mode_sequence"] == "sea,road"
    assert p_to_c["distance_source"] == "network"

    # within-country: raster mean x ROAD_CIRCUITY; fallback uses the disk formula
    w = by[("AA", "cultivation", "AA", "processing")]
    assert w["journey_total_km"] == round(100.0 * config.ROAD_CIRCUITY) and w["distance_source"] == "within_raster"
    fb = by[("AA", "processing", "AA", "consumption")]
    assert fb["distance_source"] == "within_disk_fallback"
    assert fb["journey_total_km"] == postprocess.compute_self_distance(10000.0)["road"]

    # P->P: within the country from the table, between countries read either way
    assert by[("AA", "processing", "AA", "processing")]["journey_total_km"] == round(40.0 * config.ROAD_CIRCUITY)
    assert by[("BB", "processing", "AA", "processing")]["journey_mode_sequence"] == "sea,road"
    assert by[("AA", "processing", "BB", "processing")]["journey_mode_sequence"] == "road,sea"


def test_soft_cap_km_is_identity_below_and_tends_to_the_cap():
    assert abs(postprocess.soft_cap_km(100.0, cap=500, sharpness=4) - 100.0) < 0.2
    xs = [50.0, 200.0, 400.0, 500.0, 800.0, 2000.0, 20000.0]
    ys = [postprocess.soft_cap_km(x, cap=500, sharpness=4) for x in xs]
    assert all(b > a for a, b in zip(ys, ys[1:]))  # monotone
    assert all(y < min(x, 500.0) for x, y in zip(xs, ys))  # below both the input and the cap
    assert 499.0 < ys[-1] < 500.0
    # the numbers quoted in decision 0026 and the roadmap
    assert round(postprocess.soft_cap_km(395, cap=500, sharpness=4)) == 364
    assert round(postprocess.soft_cap_km(2042, cap=500, sharpness=4)) == 500


def test_within_country_rows_are_capped_for_raster_and_disk_fallback():
    big = 16_000_000.0  # disk formula gives ~2,000 km
    lookup = {"AA": {"alpha_3": "AAA", "name": "A", "area_km2": big}}
    within = {("AA", "cultivation", "processing"): {"mean_gc_km": 1600.0, "source": "raster"}}
    rows, _ = postprocess.build_role_rows(lookup, {}, within, "slow_ambient")
    by = {(r["origin_role"], r["destination_role"]): r for r in rows}
    cap = config.WITHIN_COUNTRY_CAP_KM
    raster = by[("cultivation", "processing")]
    assert raster["distance_source"] == "within_raster"
    assert raster["journey_road_km"] == round(postprocess.soft_cap_km(1600.0 * config.ROAD_CIRCUITY)) <= cap
    disk = by[("processing", "consumption")]
    assert disk["distance_source"] == "within_disk_fallback"
    assert postprocess.compute_self_distance(big)["road"] > 1500
    assert disk["journey_road_km"] <= cap
    # priced on the capped km
    factors = config.PRODUCT_CLASSES["slow_ambient"]
    assert raster["journey_total_cost_eur_per_tonne"] == postprocess.compute_self_cost(raster["journey_road_km"], factors)


def test_role_rows_report_missing_network_journeys():
    lookup = {
        "AA": {"alpha_3": "AAA", "name": "A", "area_km2": 100.0},
        "BB": {"alpha_3": "BBB", "name": "B", "area_km2": 100.0},
    }
    rows, missing = postprocess.build_role_rows(lookup, {}, {})
    assert ("AA", "cultivation", "BB", "processing", config.DEFAULT_PRODUCT_CLASS) in missing
    assert all(r["journey_total_km"] is None for r in rows if r["distance_source"] == "network")


def test_role_rows_price_same_country_legs_with_the_requested_class():
    lookup = {"AA": {"alpha_3": "AAA", "name": "A", "area_km2": 100000.0}}
    within = {("AA", "cultivation", "processing"): {"mean_gc_km": 400.0, "source": "raster"}}
    cost = {}
    for cls in ("slow_ambient", "fast_refrigerated"):
        rows, _ = postprocess.build_role_rows(lookup, {}, within, cls)
        row = next(r for r in rows if r["origin_role"] == "cultivation" and r["destination_role"] == "processing")
        assert row["product_class"] == cls
        cost[cls] = row["journey_total_cost_eur_per_tonne"]
    assert cost["fast_refrigerated"] > cost["slow_ambient"]


def test_write_role_outputs_appends_without_repeating_the_header(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(config, "OUTPUT_ROLE_CSV", tmp_path / "roles.csv")
    lookup = {"AA": {"alpha_3": "AAA", "name": "A", "area_km2": 100.0}}
    for i, cls in enumerate(("slow_ambient", "fast_ambient")):
        rows, _ = postprocess.build_role_rows(lookup, {}, {}, cls)
        postprocess.write_role_outputs(rows, append=i > 0)
    df = pd.read_csv(tmp_path / "roles.csv")
    assert list(df["product_class"].unique()) == ["slow_ambient", "fast_ambient"]
    assert len(df) == 2 * 5  # 5 ordered role pairs, one same-country row each


def test_class_rows_cover_every_product_class_and_country_pair():
    lookup = {
        "AA": {"alpha_3": "AAA", "name": "A", "area_km2": 10000.0},
        "BB": {"alpha_3": "BBB", "name": "B", "area_km2": 10000.0},
    }
    ok = {"mode_sequence": "sea", "road_km": 0.0, "rail_km": 0.0, "sea_km": 500.0, "air_km": 0.0,
          "waterway_km": 0.0, "transfer_km": 0.0, "total_km": 500.0,
          "total_cost_eur_per_tonne": 2.0, "undecidable_reason": None}
    # only "slow_ambient" has a real journey; every other class is missing on purpose
    classes_nested = {"slow_ambient": {"AA": {"BB": ok}}}

    rows, missing = postprocess.build_class_rows(lookup, classes_nested)

    # 2x2 country combos (incl. self) x 6 product classes
    assert len(rows) == 4 * len(config.PRODUCT_CLASSES)
    assert {r["product_class"] for r in rows} == set(config.PRODUCT_CLASSES)

    by = {(r["origin_iso2"], r["destination_iso2"], r["product_class"]): r for r in rows}
    assert by[("AA", "BB", "slow_ambient")]["journey_total_km"] == 500.0
    assert by[("AA", "BB", "slow_ambient")]["journey_mode_sequence"] == "sea"
    assert by[("AA", "BB", "slow_ambient")]["journey_total_cost_eur_per_tonne"] == 2.0
    # missing for every class besides slow_ambient (no journey computed for those in this fixture)
    assert by[("AA", "BB", "fast_refrigerated")]["journey_total_km"] is None
    assert ("AA", "BB", "fast_refrigerated") in [(o, d, c) for o, d, c in missing]

    # same-country rows use the mode-agnostic self-distance for km, identically per class,
    # but a class-specific self-cost (money+VOT differs per class even at the same km)
    self_rows = {r["product_class"]: r for r in rows if r["origin_iso2"] == r["destination_iso2"] == "AA"}
    assert len(self_rows) == len(config.PRODUCT_CLASSES)
    expected_km = postprocess.compute_self_distance(10000.0)["road"]
    assert all(r["journey_road_km"] == expected_km for r in self_rows.values())
    assert self_rows["slow_ambient"]["journey_total_cost_eur_per_tonne"] != self_rows["fast_refrigerated"]["journey_total_cost_eur_per_tonne"]


def _journey(mode_sequence, total_km, **modes):
    base = {"road_km": 0.0, "rail_km": 0.0, "sea_km": 0.0, "air_km": 0.0, "waterway_km": 0.0, "transfer_km": 0.0}
    return {"mode_sequence": mode_sequence, **{**base, **modes}, "total_km": total_km,
            "total_cost_eur_per_tonne": total_km / 10, "undecidable_reason": None}


def _write_shard(path, records):
    path.write_text("".join(json.dumps(r) + chr(10) for r in records), encoding="utf-8")


def _crop_output_fixture(tmp_path):
    lookup = {
        "AA": {"alpha_3": "AAA", "name": "A", "area_km2": 10000.0},
        "BB": {"alpha_3": "BBB", "name": "B", "area_km2": 10000.0},
    }
    by_crop = {
        ("AA", "coffee"): {"lat": 0.0, "lon": 0.0, "source": "raster_medoid"},
        ("AA", "wheat"): {"lat": 0.0, "lon": 0.0, "source": "centroid_fallback"},
        ("BB", "coffee"): {"lat": 0.0, "lon": 3.0, "source": "raster_medoid"},
    }
    alias = {"AA|cultivation|wheat": "AA|cultivation|coffee"}  # wheat was routed as coffee's coordinate
    within = {("AA", "coffee", "processing"): {"mean_gc_km": 100.0, "source": "raster"}}
    shards = tmp_path / "shards"
    shards.mkdir()
    _write_shard(shards / "AA.jsonl", [
        {"from": "AA|cultivation|coffee", "to": "BB|processing", **_journey("road,sea", 100.0, road_km=10.0, sea_km=90.0)},
        {"from": "AA|cultivation|coffee", "to": "BB|consumption", **_journey("road", 5.0, road_km=5.0)},
    ])
    # BB coffee -> AA consumption is deliberately absent from the checkpoint
    _write_shard(shards / "BB.jsonl", [
        {"from": "BB|cultivation|coffee", "to": "AA|processing", **_journey("sea,road", 80.0, sea_km=70.0, road_km=10.0)},
    ])
    return lookup, by_crop, alias, within, shards


def _read_crop_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_role_crop_outputs_write_one_csv_per_crop_with_all_three_legs(tmp_path):
    lookup, by_crop, alias, within, shards = _crop_output_fixture(tmp_path)
    out_dir = tmp_path / "out"

    summary = postprocess.write_role_crop_outputs(lookup, by_crop, alias, within, shards, out_dir)

    assert sorted(p.name for p in out_dir.glob("*.csv")) == ["coffee.csv", "wheat.csv"]
    coffee, wheat = _read_crop_csv(out_dir / "coffee.csv"), _read_crop_csv(out_dir / "wheat.csv")
    # per (origin country, crop): C->P and C->U to both countries + P->C from both = 6 rows
    assert len(coffee) == 2 * 6 and len(wheat) == 1 * 6
    assert summary["rows"] == 18 and summary["crops"] == 2
    assert list(coffee[0]) == postprocess.ROLE_CROP_WIDE_COLUMNS

    def row(rows, o, o_role, d, d_role):
        return next(r for r in rows if (r["origin_iso2"], r["origin_role"], r["destination_iso2"], r["destination_role"]) == (o, o_role, d, d_role))

    c_to_p = row(coffee, "AA", "cultivation", "BB", "processing")
    assert c_to_p["journey_mode_sequence"] == "road,sea" and c_to_p["distance_source"] == "network"
    assert c_to_p["crop"] == "coffee" and c_to_p["cultivation_point_source"] == "raster_medoid"
    # P->C is the same journey read backwards
    p_to_c = row(coffee, "BB", "processing", "AA", "cultivation")
    assert p_to_c["journey_mode_sequence"] == "sea,road" and p_to_c["journey_total_km"] == c_to_p["journey_total_km"]


def test_role_crop_outputs_reuse_the_canonical_journey_for_an_aliased_crop(tmp_path):
    lookup, by_crop, alias, within, shards = _crop_output_fixture(tmp_path)
    out_dir = tmp_path / "out"
    postprocess.write_role_crop_outputs(lookup, by_crop, alias, within, shards, out_dir)
    coffee, wheat = _read_crop_csv(out_dir / "coffee.csv"), _read_crop_csv(out_dir / "wheat.csv")

    key = lambda r: (r["origin_iso2"], r["origin_role"], r["destination_iso2"], r["destination_role"])  # noqa: E731
    coffee_aa = {key(r): r for r in coffee if r["origin_iso2"] == "AA" or r["destination_iso2"] == "AA"}
    between = [r for r in wheat if r["origin_iso2"] != r["destination_iso2"]]
    assert len(between) == 3  # AA wheat -> BB: C->P and C->U, plus the P->C mirror
    for r in wheat:
        assert r["crop"] == "wheat" and r["cultivation_point_source"] == "centroid_fallback"
    for r in between:  # network journeys are shared with the canonical (coffee) point ...
        assert r["journey_total_km"] == coffee_aa[key(r)]["journey_total_km"]
        assert r["journey_mode_sequence"] == coffee_aa[key(r)]["journey_mode_sequence"]
    # ... but same-country legs are per crop: wheat has no within-country entry, so it takes the disk formula
    wheat_same = next(r for r in wheat if r["origin_iso2"] == r["destination_iso2"] and r["destination_role"] == "processing"
                      and r["origin_role"] == "cultivation")
    assert wheat_same["distance_source"] == "within_disk_fallback"


def test_role_crop_outputs_same_country_missing_and_filter(tmp_path):
    lookup, by_crop, alias, within, shards = _crop_output_fixture(tmp_path)
    out_dir = tmp_path / "out"
    summary = postprocess.write_role_crop_outputs(lookup, by_crop, alias, within, shards, out_dir)

    coffee = _read_crop_csv(out_dir / "coffee.csv")
    same = {r["destination_role"]: r for r in coffee
            if r["origin_iso2"] == r["destination_iso2"] == "AA" and r["origin_role"] == "cultivation"}
    assert same["processing"]["distance_source"] == "within_raster"
    assert float(same["processing"]["journey_total_km"]) == round(100.0 * config.ROAD_CIRCUITY)
    assert same["consumption"]["distance_source"] == "within_disk_fallback"  # no within-by-crop entry for it
    assert float(same["consumption"]["journey_total_km"]) == postprocess.compute_self_distance(10000.0)["road"]

    # BB coffee -> AA consumption never made it into the checkpoint: reported, and marked distinctly from "no_path"
    assert summary["missing"] == 1 and summary["missing_examples"] == [("BB", "coffee", "AA", "consumption")]
    missing_row = next(r for r in coffee if (r["origin_iso2"], r["origin_role"], r["destination_iso2"], r["destination_role"])
                       == ("BB", "cultivation", "AA", "consumption"))
    assert missing_row["journey_undecidable_reason"] == "not_computed" and missing_row["journey_total_km"] == ""

    only_wheat = postprocess.write_role_crop_outputs(lookup, by_crop, alias, within, shards, tmp_path / "out2", crops=["wheat"])
    assert [p.name for p in (tmp_path / "out2").glob("*.csv")] == ["wheat.csv"] and only_wheat["crops"] == 1


def test_ferry_km_flows_into_the_wide_rows_and_defaults_to_zero_for_older_checkpoints():
    """journey_ferry_km is a wide column; a checkpoint row written before the ferry mode has no
    ferry_km key and reads as 0 km, not a crash and not None."""
    assert "journey_ferry_km" in postprocess.WIDE_COLUMNS
    lookup = {
        "BE": {"alpha_3": "BEL", "name": "Belgium", "area_km2": 30528.0},
        "GB": {"alpha_3": "GBR", "name": "United Kingdom", "area_km2": 243610.0},
    }
    base = {"mode_sequence": "road,ferry,road", "road_km": 100.0, "rail_km": 0.0, "sea_km": 0.0, "air_km": 0.0,
            "waterway_km": 0.0, "transfer_km": 0.0, "total_km": 142.0, "undecidable_reason": None}
    with_ferry = {"BE": {"GB": {**base, "ferry_km": 42.0}}}
    old_checkpoint = {"BE": {"GB": dict(base)}}

    rows, _ = postprocess.build_expanded_rows(lookup, with_ferry)
    old_rows, _ = postprocess.build_expanded_rows(lookup, old_checkpoint)

    assert {r["journey_ferry_km"] for r in rows if r["origin_iso2"] != r["destination_iso2"]} == {42.0}
    assert {r["journey_ferry_km"] for r in old_rows if r["origin_iso2"] != r["destination_iso2"]} == {0.0}
    assert all(r["journey_ferry_km"] == 0.0 for r in rows if r["origin_iso2"] == r["destination_iso2"])  # self rows
