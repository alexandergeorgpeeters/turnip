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


def test_role_rows_cover_all_legs_transpose_p_to_c_and_use_within_country_table():
    lookup = {
        "AA": {"alpha_3": "AAA", "name": "A", "area_km2": 10000.0},
        "BB": {"alpha_3": "BBB", "name": "B", "area_km2": 10000.0},
    }
    ok = {"mode_sequence": "road,sea", "road_km": 10.0, "rail_km": 0.0, "sea_km": 90.0, "air_km": 0.0, "waterway_km": 0.0, "transfer_km": 0.0, "total_km": 100.0, "undecidable_reason": None}
    nested = {"AA|cultivation": {"BB|processing": ok, "BB|consumption": ok}, "AA|processing": {"BB|consumption": ok},
              "BB|cultivation": {"AA|processing": ok, "AA|consumption": ok}, "BB|processing": {"AA|consumption": ok}}
    within = {("AA", "cultivation", "processing"): {"mean_gc_km": 100.0, "source": "raster"},
              ("AA", "processing", "consumption"): {"mean_gc_km": None, "source": "disk_fallback"}}

    rows, missing = postprocess.build_role_rows(lookup, nested, within)

    assert missing == [("AA", "cultivation", "BB", "processing")] or missing == []
    assert len(rows) == 4 * 2 * 2  # 4 ordered role pairs x 2 x 2 countries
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


def test_role_rows_report_missing_network_journeys():
    lookup = {
        "AA": {"alpha_3": "AAA", "name": "A", "area_km2": 100.0},
        "BB": {"alpha_3": "BBB", "name": "B", "area_km2": 100.0},
    }
    rows, missing = postprocess.build_role_rows(lookup, {}, {})
    assert ("AA", "cultivation", "BB", "processing") in missing
    assert all(r["journey_total_km"] is None for r in rows if r["distance_source"] == "network")
