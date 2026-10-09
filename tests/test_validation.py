import pandas as pd
import pytest

from transport import config, cost_model, validation


def test_arrival_mode_is_air_for_a_flight_sea_when_there_is_a_sea_leg_else_the_longest_land_mode():
    assert validation.arrival_mode({"road": 300, "sea": 9000, "road2": 1}) == "sea"
    assert validation.arrival_mode({"road": 300, "air": 8000}) == "air"
    assert validation.arrival_mode({"road": 9000, "sea": 100, "air": 200}) == "sea"  # a short flight is not the journey
    assert validation.arrival_mode({"road": 300, "rail": 1200, "waterway": 200}) == "rail"
    assert validation.arrival_mode({"road": 300}) == "road"
    assert validation.arrival_mode({"road": None, "rail": float("nan"), "waterway": 5}) == "waterway"  # missing km count as none


def test_km_by_mode_from_segments_sums_repeated_modes():
    segments = [{"mode": "road", "km": 10.0}, {"mode": "sea", "km": 500.0}, {"mode": "road", "km": 5.0}]
    assert validation.km_by_mode_from_segments(segments) == {"road": 15.0, "sea": 500.0}


def _lanes():
    # 100 kt UA->NL (70% rail), 900 kt BR->ES (all sea), 10 kt GB->IE (road)
    return pd.DataFrame([
        {"partner": "UA", "reporter": "NL", "product_class": "slow_ambient", "tonnes": 100.0, "dominant_mode": "rail",
         "dominant_share": 0.7, "tonnes_sea": 30.0, "tonnes_rail": 70.0, "tonnes_road": 0.0, "tonnes_air": 0.0, "tonnes_waterway": 0.0, "split": "calibration"},
        {"partner": "BR", "reporter": "ES", "product_class": "slow_ambient", "tonnes": 900.0, "dominant_mode": "sea",
         "dominant_share": 1.0, "tonnes_sea": 900.0, "tonnes_rail": 0.0, "tonnes_road": 0.0, "tonnes_air": 0.0, "tonnes_waterway": 0.0, "split": "holdout"},
        {"partner": "GB", "reporter": "IE", "product_class": "medium_refrigerated", "tonnes": 10.0, "dominant_mode": "road",
         "dominant_share": 1.0, "tonnes_sea": 0.0, "tonnes_rail": 0.0, "tonnes_road": 10.0, "tonnes_air": 0.0, "tonnes_waterway": 0.0, "split": "calibration"},
    ])


def _predictions(ua="sea", br="sea", gb="sea"):
    return pd.DataFrame({
        "partner": ["UA", "BR", "GB"], "reporter": ["NL", "ES", "IE"],
        "product_class": ["slow_ambient", "slow_ambient", "medium_refrigerated"],
        "predicted_mode": [ua, br, gb], "total_km": [1.0, 2.0, 3.0], "cost_eur_per_tonne": [1.0, 2.0, 3.0],
    })


def test_score_lanes_weights_agreement_by_tonnes_and_reports_predicted_and_observed_shares():
    score = validation.score_lanes(_lanes(), _predictions())
    bulk = score.loc["slow_ambient"]
    assert bulk["lanes"] == 2 and bulk["mt"] == pytest.approx(1000 / 1e6)
    assert bulk["agree_tonnes_%"] == pytest.approx(90.0)   # BR right (900 t), UA wrong (100 t)
    assert bulk["agree_lanes_%"] == pytest.approx(50.0)
    assert bulk["pred_sea_%"] == pytest.approx(100.0)
    assert bulk["obs_sea_%"] == pytest.approx(93.0) and bulk["obs_rail_%"] == pytest.approx(7.0)  # the real split, not the dominant mode
    assert score.loc["medium_refrigerated", "agree_tonnes_%"] == 0.0
    assert score.loc["ALL", "lanes"] == 3 and score.loc["ALL", "covered_%"] == pytest.approx(100.0)


def test_score_lanes_says_how_much_of_the_tonnage_had_a_prediction():
    partial = _predictions().iloc[:2]  # the GB->IE lane could not be routed
    score = validation.score_lanes(_lanes(), partial)
    assert score.loc["ALL", "lanes"] == 2
    assert score.loc["ALL", "covered_%"] == pytest.approx(100.0 * 1000 / 1010)
    assert "medium_refrigerated" not in score.index


def test_score_lanes_can_be_scored_per_split():
    holdout = validation.score_lanes(_lanes()[lambda d: d["split"] == "holdout"], _predictions())
    assert holdout.loc["ALL", "agree_tonnes_%"] == 100.0


def test_score_lanes_weights_by_eur_and_counts_air_hits_and_false_air():
    lanes = pd.DataFrame([
        {"partner": "KE", "reporter": "NL", "product_class": "f", "tonnes": 10.0, "eur": 900.0, "dominant_mode": "air", "dominant_share": 0.9,
         "tonnes_air": 9.0, "tonnes_sea": 1.0, "tonnes_rail": 0.0, "tonnes_road": 0.0, "tonnes_waterway": 0.0},
        {"partner": "ES", "reporter": "FR", "product_class": "f", "tonnes": 90.0, "eur": 100.0, "dominant_mode": "road", "dominant_share": 1.0,
         "tonnes_air": 0.0, "tonnes_sea": 0.0, "tonnes_rail": 0.0, "tonnes_road": 90.0, "tonnes_waterway": 0.0},
        {"partner": "MA", "reporter": "ES", "product_class": "f", "tonnes": 50.0, "eur": 100.0, "dominant_mode": "road", "dominant_share": 1.0,
         "tonnes_air": 0.0, "tonnes_sea": 0.0, "tonnes_rail": 0.0, "tonnes_road": 50.0, "tonnes_waterway": 0.0},
    ])
    pred = pd.DataFrame({"partner": ["KE", "ES", "MA"], "reporter": ["NL", "FR", "ES"], "product_class": ["f"] * 3,
                         "predicted_mode": ["air", "road", "air"], "total_km": [1.0] * 3, "cost_eur_per_tonne": [1.0] * 3})
    row = validation.score_lanes(lanes, pred).loc["f"]
    assert row["agree_eur_%"] == pytest.approx(100.0 * 1000 / 1100)
    assert (row["air_observed"], row["air_hits"], row["false_air"]) == (1, 1, 1)
    assert pd.isna(validation.score_lanes(_lanes(), _predictions()).loc["ALL", "agree_eur_%"])


def test_biggest_disagreements_lists_the_wrong_lanes_by_tonnes():
    table = validation.biggest_disagreements(_lanes(), _predictions(), n=5)
    assert list(table["partner"]) == ["UA", "GB"] and list(table["predicted_mode"]) == ["sea", "sea"]
    assert list(table["dominant_mode"]) == ["rail", "road"]


def _journeys():
    base = {"journey_road_km": 0.0, "journey_rail_km": 0.0, "journey_sea_km": 0.0, "journey_air_km": 0.0,
            "journey_waterway_km": 0.0, "journey_transfer_km": 0.0, "journey_undecidable_reason": None}
    return pd.DataFrame([
        {**base, "origin_iso2": "UA", "destination_iso2": "NL", "product_class": "slow_ambient", "journey_mode_sequence": "road,rail,road",
         "journey_road_km": 100.0, "journey_rail_km": 2000.0, "journey_total_km": 2100.0, "journey_total_cost_eur_per_tonne": 200.0},
        {**base, "origin_iso2": "BR", "destination_iso2": "ES", "product_class": "slow_ambient", "journey_mode_sequence": "road,sea,road",
         "journey_road_km": 50.0, "journey_sea_km": 9000.0, "journey_total_km": 9050.0, "journey_total_cost_eur_per_tonne": 300.0},
        {**base, "origin_iso2": "GB", "destination_iso2": "IE", "product_class": "medium_refrigerated", "journey_mode_sequence": None,
         "journey_undecidable_reason": "no_path"},
    ])


def test_predictions_from_csv_derives_the_arrival_mode_and_skips_undecided_journeys():
    predictions = validation.predictions_from_csv(_lanes(), _journeys()).set_index("partner")
    assert predictions.loc["UA", "predicted_mode"] == "rail" and predictions.loc["BR", "predicted_mode"] == "sea"
    assert "GB" not in predictions.index
    assert predictions.loc["BR", "total_km"] == 9050 and predictions.loc["BR", "cost_eur_per_tonne"] == 300


def test_check_corridors_reports_each_failed_expectation_with_the_models_route():
    corridors = pd.DataFrame([
        {"origin": "UA", "destination": "NL", "product_class": "slow_ambient", "must_use": "sea", "must_not_use": "rail",
         "max_road_km": "", "max_rail_km": "1000", "note": ""},
        {"origin": "BR", "destination": "ES", "product_class": "slow_ambient", "must_use": "sea", "must_not_use": "air;rail",
         "max_road_km": "100", "max_rail_km": "", "note": ""},
        {"origin": "GB", "destination": "IE", "product_class": "medium_refrigerated", "must_use": "road", "must_not_use": "",
         "max_road_km": "", "max_rail_km": "", "note": ""},
        {"origin": "XX", "destination": "YY", "product_class": "slow_ambient", "must_use": "sea", "must_not_use": "",
         "max_road_km": "", "max_rail_km": "", "note": ""},
    ])
    result = validation.check_corridors(corridors, _journeys())
    assert list(result["status"]) == ["FAIL", "pass", "no_journey", "no_journey"]
    detail = result.loc[0, "detail"]
    assert "does not use sea" in detail and "uses rail" in detail and "rail 2,000 km > 1,000" in detail and "road,rail,road" in detail


def test_parse_edits_replaces_numbers_and_rejects_bad_ones():
    base = config.DEFAULT_COST_PARAMS
    edited = validation.parse_edits(["transfer_hours.sea_port=24", "road_free_hours=8"], base)
    assert edited.transfer_hours["sea_port"] == 24 and edited.transfer_hours["hub"] == base.transfer_hours["hub"]
    assert edited.road_free_hours == 8
    assert validation.parse_edits(None, base) is base
    with pytest.raises(ValueError):
        validation.parse_edits(["speed_kmh.sea=-5"], base)
    with pytest.raises(ValueError):
        validation.parse_edits(["speed_kmh.boat=5"], base)


def test_params_fingerprint_changes_with_any_number():
    base = config.DEFAULT_COST_PARAMS
    assert validation.params_fingerprint(base) == validation.params_fingerprint(cost_model.CostParams(**base.to_dict()))
    assert validation.params_fingerprint(base) != validation.params_fingerprint(validation.parse_edits(["speed_kmh.sea=30"], base))


def test_append_history_creates_the_file_and_widens_it_when_a_run_has_new_columns(tmp_path):
    path = tmp_path / "history.csv"
    validation.append_history({"label": "first", "all:ALL": 78.5}, path=path)
    validation.append_history({"label": "second", "all:ALL": 80.1, "holdout:ALL": 77.0}, path=path)
    rows = pd.read_csv(path, keep_default_na=False)
    assert list(rows["label"]) == ["first", "second"]
    assert "holdout:ALL" in rows.columns and rows.loc[0, "holdout:ALL"] == "" and float(rows.loc[1, "holdout:ALL"]) == 77.0
    assert rows.columns[0] == "time"


def test_git_state_is_a_string_even_outside_a_repository(tmp_path):
    assert validation.git_state(tmp_path) == ""


def test_the_committed_corridor_file_is_well_formed():
    corridors = validation.load_corridors()
    assert {"origin", "destination", "product_class", "must_use", "must_not_use", "max_road_km", "max_rail_km", "note"} <= set(corridors.columns)
    assert set(corridors["product_class"]) <= set(config.PRODUCT_CLASSES)
    modes = {"road", "rail", "sea", "air", "waterway", "ferry"}
    for column in ("must_use", "must_not_use"):
        for text in corridors[column]:
            assert set(t for t in text.split(";") if t) <= modes
