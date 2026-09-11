from transport import config, postprocess


def test_self_distance_scales_with_area():
    area_km2 = 551695.0  # France
    lookup = {"FR": {"alpha_3": "FRA", "name": "France", "area_km2": area_km2}}
    nested = {}
    rows, missing, missing_journeys = postprocess.build_expanded_rows(lookup, nested)
    assert missing == []
    assert missing_journeys == []
    assert len(rows) == 1
    row = rows[0]
    expected_km = round(config.SELF_DISTANCE_DISK_COEFFICIENT * area_km2**0.5)
    assert row["origin_iso2"] == row["destination_iso2"] == "FR"
    assert row["road_km"] == expected_km
    assert row["air_km"] == expected_km
    assert row["rail_km"] == expected_km
    assert row["sea_km"] is None
    # self-journeys reuse the self-distance figure directly (road-only)
    assert row["journey_mode_sequence"] == "road"
    assert row["journey_road_km"] == expected_km
    assert row["journey_rail_km"] == 0.0
    assert row["journey_sea_km"] == 0.0
    assert row["journey_total_km"] == expected_km
    assert row["journey_undecidable_reason"] is None


def test_self_distance_falls_back_when_area_missing():
    lookup = {"VA": {"alpha_3": "VAT", "name": "Vatican City", "area_km2": None}}
    nested = {}
    rows, missing, _ = postprocess.build_expanded_rows(lookup, nested)
    assert missing == []
    row = rows[0]
    assert row["road_km"] == config.SELF_DISTANCE_FALLBACK["road"]
    assert row["sea_km"] == config.SELF_DISTANCE_FALLBACK["sea"]
    assert row["air_km"] == config.SELF_DISTANCE_FALLBACK["air"]
    assert row["rail_km"] == config.SELF_DISTANCE_FALLBACK["rail"]
    assert row["journey_road_km"] == config.SELF_DISTANCE_FALLBACK["road"]


def test_bidirectional_lookup_from_one_stored_direction():
    lookup = {
        "BE": {"alpha_3": "BEL", "name": "Belgium", "area_km2": 30528.0},
        "FR": {"alpha_3": "FRA", "name": "France", "area_km2": 551695.0},
    }
    # Only BE->FR stored, matching distances_raw.json's one-direction convention.
    nested = {"BE": {"FR": {"road": 300, "sea": None, "air": 315, "rail": 280}}}
    rows, missing, _ = postprocess.build_expanded_rows(lookup, nested)
    assert missing == []

    by_pair = {(r["origin_iso2"], r["destination_iso2"]): r for r in rows}
    assert by_pair[("BE", "FR")]["road_km"] == 300
    assert by_pair[("FR", "BE")]["road_km"] == 300  # looked up via the reverse direction
    assert by_pair[("BE", "FR")]["road_connected"] is True
    assert by_pair[("BE", "FR")]["rail_km"] == 280
    assert by_pair[("FR", "BE")]["rail_km"] == 280  # looked up via the reverse direction
    assert by_pair[("BE", "FR")]["rail_connected"] is True


def test_missing_pair_is_reported_not_silently_dropped():
    lookup = {
        "BE": {"alpha_3": "BEL", "name": "Belgium", "area_km2": 30528.0},
        "FR": {"alpha_3": "FRA", "name": "France", "area_km2": 551695.0},
    }
    nested = {}  # BE-FR pair never computed
    rows, missing, _ = postprocess.build_expanded_rows(lookup, nested)
    assert ("BE", "FR") in missing
    by_pair = {(r["origin_iso2"], r["destination_iso2"]): r for r in rows}
    assert by_pair[("BE", "FR")]["road_km"] is None
    assert by_pair[("BE", "FR")]["road_connected"] is False
    assert by_pair[("BE", "FR")]["rail_km"] is None
    assert by_pair[("BE", "FR")]["rail_connected"] is False


def test_journey_bidirectional_lookup_reverses_mode_sequence():
    lookup = {
        "BE": {"alpha_3": "BEL", "name": "Belgium", "area_km2": 30528.0},
        "FR": {"alpha_3": "FRA", "name": "France", "area_km2": 551695.0},
    }
    nested = {"BE": {"FR": {"road": 300, "sea": None, "air": 315, "rail": 280}}}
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
    rows, _, missing_journeys = postprocess.build_expanded_rows(lookup, nested, journeys_nested)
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
    nested = {"BE": {"FR": {"road": 300, "sea": None, "air": 315, "rail": 280}}}
    journeys_nested = {}  # journey stage never ran for this pair
    rows, _, missing_journeys = postprocess.build_expanded_rows(lookup, nested, journeys_nested)
    assert ("BE", "FR") in missing_journeys
    by_pair = {(r["origin_iso2"], r["destination_iso2"]): r for r in rows}
    # raw road_km is unaffected by journey undecidability - independently reportable
    assert by_pair[("BE", "FR")]["road_km"] == 300
    assert by_pair[("BE", "FR")]["journey_total_km"] is None


def test_long_format_output_includes_rail_mode(tmp_path, monkeypatch):
    # write_outputs writes to the configured output paths as a side effect -
    # redirect those to a scratch dir so this test can't clobber the real
    # pipeline's data/output/*.csv.
    monkeypatch.setattr(config, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(config, "OUTPUT_WIDE_CSV", tmp_path / "wide.csv")
    monkeypatch.setattr(config, "OUTPUT_LONG_CSV", tmp_path / "long.csv")

    lookup = {
        "BE": {"alpha_3": "BEL", "name": "Belgium", "area_km2": 30528.0},
        "FR": {"alpha_3": "FRA", "name": "France", "area_km2": 551695.0},
    }
    nested = {"BE": {"FR": {"road": 300, "sea": None, "air": 315, "rail": 280}}}
    rows, _, _ = postprocess.build_expanded_rows(lookup, nested)
    _, long_df = postprocess.write_outputs(rows)
    assert set(long_df["mode"].unique()) == {"road", "sea", "air", "rail"}
