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
