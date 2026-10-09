import pytest

from transport import config, cost_model

DEFAULTS = config.DEFAULT_COST_PARAMS


def test_default_params_reproduce_every_config_product_class():
    for urgency in config.URGENCIES:
        for temperature in config.TEMPERATURES:
            bundle = cost_model.build_class_bundle(DEFAULTS, urgency, temperature)
            assert bundle == config.PRODUCT_CLASSES[f"{urgency}_{temperature}"]


def test_medium_ambient_road_and_transfer_by_hand():
    bundle = cost_model.build_class_bundle(DEFAULTS, "medium", "ambient")
    p = DEFAULTS
    vot, speed = p.vot_eur_per_tonne_hour["medium"], p.speed_kmh["road"]
    assert bundle["road"] == pytest.approx(p.money_per_tkm["road"] + vot / speed)
    # half of (sea-port hold x VOT) at a sea port
    assert bundle["half_transfer_cost"]["sea_port"] == pytest.approx(p.transfer_hours["sea_port"] * vot / 2)
    assert bundle["road_free_km"] == p.road_free_hours * speed
    # the long-haul factor divides the speed, so the time term grows by 1/factor - 1
    assert bundle["road_long"] == pytest.approx(bundle["road"] + vot / speed * (1 / p.road_long_haul_speed_factor - 1))


def test_air_marginal_rate_keeps_the_anchor_price():
    bundle = cost_model.build_class_bundle(DEFAULTS, "slow", "ambient")
    p = DEFAULTS
    money_at_anchor = (bundle["air"] - p.vot_eur_per_tonne_hour["slow"] / p.speed_kmh["air"]) * p.air_anchor_km + bundle["air_fixed"]
    assert money_at_anchor == pytest.approx(p.money_per_tkm["air"] * p.air_anchor_km)


def test_editing_a_parameter_changes_only_what_it_should():
    slower = DEFAULTS.from_dict({"speed_kmh": {"rail": 15}}, DEFAULTS)
    before = cost_model.build_class_bundle(DEFAULTS, "medium", "ambient")
    after = cost_model.build_class_bundle(slower, "medium", "ambient")
    assert after["rail"] > before["rail"]
    for key in ("road", "sea", "air", "waterway", "ferry", "road_long", "half_transfer_cost"):
        assert after[key] == before[key]


def test_from_dict_merges_nested_values_and_leaves_base_untouched():
    edited = DEFAULTS.from_dict({"transfer_hours": {"hub": 24}, "road_free_hours": 8}, DEFAULTS)
    assert edited.transfer_hours == {**DEFAULTS.transfer_hours, "hub": 24}
    assert edited.road_free_hours == 8
    assert DEFAULTS.transfer_hours["hub"] != 24  # the defaults are not mutated


def test_from_dict_rejects_unknown_names():
    with pytest.raises(ValueError, match="unknown cost parameters"):
        DEFAULTS.from_dict({"speed": {}}, DEFAULTS)
    with pytest.raises(ValueError, match="unknown keys in speed_kmh"):
        DEFAULTS.from_dict({"speed_kmh": {"hovercraft": 90}}, DEFAULTS)


def test_to_dict_round_trips_and_copies_nested_dicts():
    data = DEFAULTS.to_dict()
    assert DEFAULTS.from_dict(data, DEFAULTS) == DEFAULTS
    data["speed_kmh"]["road"] = 1
    assert DEFAULTS.speed_kmh["road"] == 65


@pytest.mark.parametrize("edit, message", [
    ({"speed_kmh": {"road": 0}}, "speeds must be positive"),
    ({"money_per_tkm": {"rail": -0.01}}, "cannot be negative"),
    ({"transfer_hours": {"hub": -1}}, "cannot be negative"),
    ({"road_long_haul_speed_factor": 0}, r"in \(0, 1\]"),
    ({"road_long_haul_speed_factor": 1.5}, r"in \(0, 1\]"),
    ({"air_anchor_km": 0}, "must be positive"),
    ({"air_fixed_eur_per_tonne": 5000}, "would be negative"),
    ({"speed_kmh": {"road": "fast"}}, "must be a number"),
])
def test_from_dict_rejects_numbers_the_router_cannot_use(edit, message):
    with pytest.raises(ValueError, match=message):
        DEFAULTS.from_dict(edit, DEFAULTS)


def test_from_dict_accepts_the_edge_of_the_valid_range():
    DEFAULTS.from_dict({"road_long_haul_speed_factor": 1.0, "road_free_hours": 0, "vot_eur_per_tonne_hour": {"slow": 0}}, DEFAULTS)


def test_class_cost_table_matches_the_bundle_per_1000_km():
    table = cost_model.class_cost_table(DEFAULTS, "medium", "refrigerated")
    bundle = cost_model.build_class_bundle(DEFAULTS, "medium", "refrigerated")
    for mode in cost_model.MODES:
        assert table["modes"][mode]["total"] == pytest.approx(bundle[mode] * 1000)
        assert table["modes"][mode]["money"] + table["modes"][mode]["time"] == pytest.approx(table["modes"][mode]["total"])
    vot = DEFAULTS.vot_eur_per_tonne_hour["medium"]
    assert table["hub_stop"] == {k: pytest.approx(h * vot) for k, h in DEFAULTS.transfer_hours.items()}
    assert table["road_free_km"] == DEFAULTS.road_free_hours * DEFAULTS.speed_kmh["road"]


def test_from_dict_rejects_a_non_object_for_a_nested_parameter():
    with pytest.raises(ValueError, match="must be an object"):
        DEFAULTS.from_dict({"speed_kmh": 5}, DEFAULTS)


def test_flat_keys_round_trip_and_reject_a_missing_or_unknown_key():
    flat = DEFAULTS.to_flat()
    assert list(flat) == cost_model.flat_keys() and len(flat) == 28
    assert flat["speed_kmh.road"] == 65 and flat["road_free_hours"] == DEFAULTS.road_free_hours
    assert cost_model.CostParams.from_flat(flat) == DEFAULTS
    with pytest.raises(ValueError, match="missing.*speed_kmh.sea"):
        cost_model.CostParams.from_flat({k: v for k, v in flat.items() if k != "speed_kmh.sea"})
    with pytest.raises(ValueError, match="unknown.*speed_kmh.boat"):
        cost_model.CostParams.from_flat({**flat, "speed_kmh.boat": 5})


def test_from_flat_over_a_base_changes_only_the_given_keys_and_validates():
    edited = cost_model.CostParams.from_flat({"transfer_hours.sea_port": 24, "air_anchor_km": 9000}, DEFAULTS)
    assert edited.transfer_hours == {**DEFAULTS.transfer_hours, "sea_port": 24} and edited.air_anchor_km == 9000
    assert edited.speed_kmh == DEFAULTS.speed_kmh
    with pytest.raises(ValueError):
        cost_model.CostParams.from_flat({"speed_kmh.boat": 5}, DEFAULTS)
    with pytest.raises(ValueError):
        cost_model.CostParams.from_flat({"speed_kmh.sea": -1}, DEFAULTS)


def _write_params_csv(path, rows, header="key,value,low,high,unit,source,note"):
    path.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    return path


def test_read_params_csv_keeps_ints_and_floats_apart_and_reads_the_range(tmp_path):
    rows = [f"{key},{value!r},,,,," for key, value in DEFAULTS.to_flat().items()]
    rows[0] = 'speed_kmh.road,65,50,80,km/h,"a source, with a comma",a note'
    params, meta = cost_model.read_params_csv(_write_params_csv(tmp_path / "full.csv", rows))
    assert params == DEFAULTS and params.fingerprint() == DEFAULTS.fingerprint()  # 65 stays an int, 0.0 a float
    assert isinstance(params.speed_kmh["road"], int) and isinstance(params.reefer_surcharge["air"], float)
    assert meta["speed_kmh.road"] == {
        "low": 50, "high": 80, "best": None, "confidence": "", "unit": "km/h", "source": "a source, with a comma", "note": "a note",
    }
    assert meta["speed_kmh.sea"]["low"] is None and meta["speed_kmh.sea"]["high"] is None


def test_read_params_csv_reads_best_and_confidence_and_keeps_best_inside_the_range(tmp_path):
    header = "key,value,low,high,best,confidence,unit,source,note"
    rows = [f"{key},{value!r},,,,,,," for key, value in DEFAULTS.to_flat().items()]
    rows[0] = "speed_kmh.road,65,50,80,70,medium,km/h,s,n"
    _params, meta = cost_model.read_params_csv(_write_params_csv(tmp_path / "full.csv", rows, header))
    assert meta["speed_kmh.road"]["best"] == 70 and meta["speed_kmh.road"]["confidence"] == "medium"
    assert meta["speed_kmh.sea"]["best"] is None
    for bad in ("speed_kmh.road,65,50,80,90,medium,km/h,s,n", "speed_kmh.road,65,50,80,40,medium,km/h,s,n"):
        with pytest.raises(ValueError, match="best outside"):
            cost_model.read_params_csv(_write_params_csv(tmp_path / "bad.csv", [bad], header), base=DEFAULTS)


def test_read_params_csv_partial_file_needs_a_base_and_bad_files_are_rejected(tmp_path):
    partial = _write_params_csv(tmp_path / "candidate.csv", ["transfer_hours.sea_port,48.0,"], header="key,value,note")
    params, _meta = cost_model.read_params_csv(partial, base=DEFAULTS)
    assert params.transfer_hours["sea_port"] == 48 and params.fingerprint() != DEFAULTS.fingerprint()
    with pytest.raises(ValueError, match="missing"):
        cost_model.read_params_csv(partial)
    for rows in (
        ["speed_kmh.sea,26,,,,,", "speed_kmh.sea,30,,,,,"],  # duplicate key
        ["speed_kmh.sea,fast,,,,,"],  # not a number
        ["speed_kmh.sea,26,40,20,,,"],  # low > high
        ["speed_kmh.boat,26,,,,,"],  # unknown key
    ):
        with pytest.raises(ValueError):
            cost_model.read_params_csv(_write_params_csv(tmp_path / "bad.csv", rows), base=DEFAULTS)
