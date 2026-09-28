import pytest

from transport import config, cost_model

DEFAULTS = config.DEFAULT_COST_PARAMS


def test_default_params_reproduce_every_config_product_class():
    for urgency in config.URGENCIES:
        for temperature in config.TEMPERATURES:
            bundle = cost_model.build_class_bundle(DEFAULTS, urgency, temperature)
            assert bundle == config.PRODUCT_CLASSES[f"{urgency}_{temperature}"]


def test_normal_ambient_road_and_transfer_by_hand():
    bundle = cost_model.build_class_bundle(DEFAULTS, "normal", "ambient")
    assert bundle["road"] == pytest.approx(0.10 + 2.5 / 65)
    # half of (96 h x 2.5 EUR/t/h) at a sea port
    assert bundle["half_transfer_cost"]["sea_port"] == pytest.approx(96 * 2.5 / 2)
    assert bundle["road_free_km"] == 12 * 65
    assert bundle["road_long"] == pytest.approx(bundle["road"] + 2.5 / 65)  # factor 0.5 doubles the time term


def test_air_marginal_rate_keeps_the_anchor_price():
    bundle = cost_model.build_class_bundle(DEFAULTS, "bulk", "ambient")
    money_at_anchor = (bundle["air"] - 0.5 / 850) * 8500 + bundle["air_fixed"]
    assert money_at_anchor == pytest.approx(0.55 * 8500)


def test_editing_a_parameter_changes_only_what_it_should():
    slower = DEFAULTS.from_dict({"speed_kmh": {"rail": 15}}, DEFAULTS)
    before = cost_model.build_class_bundle(DEFAULTS, "normal", "ambient")
    after = cost_model.build_class_bundle(slower, "normal", "ambient")
    assert after["rail"] > before["rail"]
    for key in ("road", "sea", "air", "waterway", "ferry", "road_long", "half_transfer_cost"):
        assert after[key] == before[key]


def test_from_dict_merges_nested_values_and_leaves_base_untouched():
    edited = DEFAULTS.from_dict({"transfer_hours": {"hub": 24}, "road_free_hours": 8}, DEFAULTS)
    assert edited.transfer_hours == {"sea_port": 96, "hub": 24, "ferry_terminal": 4}
    assert edited.road_free_hours == 8
    assert DEFAULTS.transfer_hours["hub"] == 18  # the defaults are not mutated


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
    DEFAULTS.from_dict({"road_long_haul_speed_factor": 1.0, "road_free_hours": 0, "vot_eur_per_tonne_hour": {"bulk": 0}}, DEFAULTS)


def test_class_cost_table_matches_the_bundle_per_1000_km():
    table = cost_model.class_cost_table(DEFAULTS, "normal", "refrigerated")
    bundle = cost_model.build_class_bundle(DEFAULTS, "normal", "refrigerated")
    for mode in cost_model.MODES:
        assert table["modes"][mode]["total"] == pytest.approx(bundle[mode] * 1000)
        assert table["modes"][mode]["money"] + table["modes"][mode]["time"] == pytest.approx(table["modes"][mode]["total"])
    assert table["hub_stop"] == {
        "sea_port": pytest.approx(96 * 2.5), "hub": pytest.approx(18 * 2.5), "ferry_terminal": pytest.approx(4 * 2.5)
    }
    assert table["road_free_km"] == 780


def test_from_dict_rejects_a_non_object_for_a_nested_parameter():
    with pytest.raises(ValueError, match="must be an object"):
        DEFAULTS.from_dict({"speed_kmh": 5}, DEFAULTS)
