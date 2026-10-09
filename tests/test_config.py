import pytest

from transport import config, cost_model, journey


def test_every_product_class_has_all_six_modes_and_transfer_fee():
    for name, factors in config.PRODUCT_CLASSES.items():
        assert set(factors) >= {"road", "rail", "sea", "air", "waterway", "ferry", "half_transfer_cost"}, name
        assert set(factors["half_transfer_cost"]) == {"sea_port", "hub", "ferry_terminal"}, name


def test_default_product_class_resolves_correctly():
    assert config.DEFAULT_PRODUCT_CLASS in config.PRODUCT_CLASSES
    assert journey.COST_FACTORS == config.PRODUCT_CLASSES[config.DEFAULT_PRODUCT_CLASS]


def test_reefer_surcharge_changes_mode_ratios():
    """A uniform multiply of every factor by the same constant would make
    Dijkstra pick IDENTICAL routes under ambient vs refrigerated (weights w*k
    rank the same as weights w), which would mean temperature didn't need its
    own graph at all. Sea's reefer surcharge (+75%) is much larger than
    road/rail/waterway's (+30%), so the road-normalized ratios genuinely
    differ between ambient and refrigerated - confirming temperature can
    actually flip which route wins, not just its price."""
    ambient = config.PRODUCT_CLASSES["slow_ambient"]
    refrigerated = config.PRODUCT_CLASSES["slow_refrigerated"]
    modes = ("road", "rail", "sea", "air", "waterway", "ferry")
    ambient_ratios = {mode: ambient[mode] / ambient["road"] for mode in modes}
    refrigerated_ratios = {mode: refrigerated[mode] / refrigerated["road"] for mode in modes}
    assert ambient_ratios != refrigerated_ratios


def test_fresh_has_highest_vot_bulk_lowest():
    assert config.URGENCY_VOT_EUR_PER_TONNE_HOUR["slow"] < config.URGENCY_VOT_EUR_PER_TONNE_HOUR["medium"]
    assert config.URGENCY_VOT_EUR_PER_TONNE_HOUR["medium"] < config.URGENCY_VOT_EUR_PER_TONNE_HOUR["fast"]


def test_air_has_zero_reefer_surcharge():
    assert config.MODE_REEFER_SURCHARGE["air"] == 0.0
    ambient = config.PRODUCT_CLASSES["slow_ambient"]["air"]
    refrigerated = config.PRODUCT_CLASSES["slow_refrigerated"]["air"]
    assert ambient == refrigerated


def test_transfer_time_ratio_is_hub_type_driven_not_urgency_driven():
    """sea_port/hub should be exactly the ratio of the two registry holds (doc sec 2.5)
    regardless of which urgency class is asked, since transfer_time only depends on hub_type."""
    for cls in config.PRODUCT_CLASSES.values():
        fee = cls["half_transfer_cost"]
        if fee["hub"] == 0:
            continue
        assert fee["sea_port"] / fee["hub"] == pytest.approx(config.TRANSFER_TIME_HOURS["sea_port"] / config.TRANSFER_TIME_HOURS["hub"])


def test_no_per_class_graph_cache_paths_exist():
    """Every product class shares config.COMBINED_GRAPH_CACHE_PKL's real-km
    graph now (journey.scale_combined_graph applies cost factors in memory
    on top of it) - there is deliberately no PRODUCT_CLASS_CACHE_PATHS-style
    structure anymore. See the implementation plan for why a per-class graph
    cache was dropped in favour of one shared real-km cache."""
    assert not hasattr(config, "PRODUCT_CLASS_CACHE_PATHS")


def test_road_rest_time_rule_derives_from_speed_and_urgency():
    """Road edges are priced at the long-haul rate (speed x ROAD_LONG_HAUL_SPEED_FACTOR
    beyond ROAD_FREE_HOURS); only the time-value term differs from the short-haul
    rate, never the money term."""
    for name, f in config.PRODUCT_CLASSES.items():
        vot = config.URGENCY_VOT_EUR_PER_TONNE_HOUR[f["urgency"]]
        assert f["road_free_km"] == config.ROAD_FREE_HOURS * config.MODE_SPEED_KMH["road"], name
        assert f["road_rebate_per_km"] == pytest.approx(vot / config.MODE_SPEED_KMH["road"] * (1 / config.ROAD_LONG_HAUL_SPEED_FACTOR - 1)), name
        assert f["road_long"] - f["road"] == pytest.approx(f["road_rebate_per_km"]), name
    normal, bulk, fresh = (config.PRODUCT_CLASSES[c] for c in ("medium_ambient", "slow_ambient", "fast_ambient"))
    assert bulk["road_rebate_per_km"] < normal["road_rebate_per_km"] < fresh["road_rebate_per_km"]
    money = config.MODE_MONEY_PER_TKM["road"]
    assert normal["road_long"] - normal["road_rebate_per_km"] - config.URGENCY_VOT_EUR_PER_TONNE_HOUR["medium"] / 65 == pytest.approx(money)


def test_air_flight_leg_cost_reproduces_the_long_haul_anchor_and_falls_per_km_with_distance():
    """leg_cost = air_fixed + marginal_rate * km, anchored so a flight of AIR_ANCHOR_KM
    still costs exactly MODE_MONEY_PER_TKM["air"] * AIR_ANCHOR_KM (money term)."""
    anchor = config.AIR_ANCHOR_KM
    for name, f in config.PRODUCT_CLASSES.items():
        vot = config.URGENCY_VOT_EUR_PER_TONNE_HOUR[f["urgency"]]
        marginal_money = f["air"] - vot / config.MODE_SPEED_KMH["air"]
        assert f["air_fixed"] == config.AIR_FIXED_COST_EUR_PER_TONNE, name
        assert f["air_fixed"] + marginal_money * anchor == pytest.approx(config.MODE_MONEY_PER_TKM["air"] * anchor), name

    f = config.PRODUCT_CLASSES["medium_ambient"]
    marginal = f["air"] - config.URGENCY_VOT_EUR_PER_TONNE_HOUR["medium"] / 850

    def per_km(km):
        return (f["air_fixed"] + marginal * km) / km

    assert per_km(278) > per_km(1000) > per_km(5000) > per_km(anchor)
    assert per_km(278) > 3 * per_km(anchor)  # a 278 km hop is several times dearer per tonne-km than a long flight


def test_ferry_terminal_hold_is_hours_not_the_port_hold():
    """The point of the ferry mode (decision 0021): a Ro-Ro terminal costs hours, a seaport days."""
    assert config.TRANSFER_TIME_HOURS["ferry_terminal"] < config.TRANSFER_TIME_HOURS["hub"] < config.TRANSFER_TIME_HOURS["sea_port"]
    for mode_dict in (config.MODE_SPEED_KMH, config.MODE_MONEY_PER_TKM, config.MODE_REEFER_SURCHARGE):
        assert "ferry" in mode_dict


def test_ferry_sits_between_sea_and_road_on_money_and_speed():
    assert config.MODE_MONEY_PER_TKM["sea"] < config.MODE_MONEY_PER_TKM["ferry"] < config.MODE_MONEY_PER_TKM["road"]
    assert config.MODE_SPEED_KMH["sea"] < config.MODE_SPEED_KMH["ferry"] < config.MODE_SPEED_KMH["road"]


def test_the_registry_holds_every_parameter_and_its_values_have_not_changed():
    """The cost numbers live in data/params/cost_parameters.csv. The fingerprint is the one in
    data/validation/history.csv: a change of any value shows here, and is then deliberate
    (update the fingerprint with it)."""
    assert config.COST_PARAMS_FILE is None  # no TRANSPORT_COST_PARAMS override in the test run
    assert list(config.DEFAULT_COST_PARAMS.to_flat()) == cost_model.flat_keys()
    assert set(config.COST_PARAM_META) == set(cost_model.flat_keys())
    assert config.DEFAULT_COST_PARAMS.fingerprint() == "2cb72ba7c5"
    for key, meta in config.COST_PARAM_META.items():
        assert meta["unit"] and meta["source"], key
        assert meta["low"] is None or meta["high"] is None or meta["low"] <= meta["high"], key


def _pre_rename_fingerprint(params):
    """The fingerprint the parameter set had before the urgencies were renamed bulk/normal/fresh ->
    slow/medium/fast (decision 0025): the same hash with the old value-of-time keys."""
    import hashlib, json
    d = params.to_dict()
    old = {"slow": "bulk", "medium": "normal", "fast": "fresh"}
    d["vot_eur_per_tonne_hour"] = {old[k]: v for k, v in d["vot_eur_per_tonne_hour"].items()}
    return hashlib.sha1(json.dumps(d, sort_keys=True).encode()).hexdigest()[:10]


def test_the_candidate_files_reproduce_their_history_fingerprints():
    """Candidates A and B list only the keys they change; their history fingerprints were taken on the
    registry before the cycle-2 adoption, kept as data/params/legacy/cost_parameters_pre_cycle2.csv."""
    legacy, _ = cost_model.read_params_csv(config.PARAMS_DIR / "legacy" / "cost_parameters_pre_cycle2.csv")
    for name, fingerprint in (("candidate_a.csv", "73e9a54ea1"), ("candidate_b.csv", "c0480972c0")):
        assert _pre_rename_fingerprint(cost_model.read_params_csv(config.PARAMS_DIR / name, base=legacy)[0]) == fingerprint


def test_registry_ranges_best_values_and_ordering_constraints_are_consistent():
    """phase 2: every key has a researched range, a best estimate inside it and a confidence; the
    defaults stay valid with any one key at either end of its range; the ordering constraints name
    real keys and hold for the best values."""
    import csv

    flat = config.DEFAULT_COST_PARAMS.to_flat()
    for key, meta in config.COST_PARAM_META.items():
        assert meta["low"] is not None and meta["high"] is not None and meta["best"] is not None, key
        assert meta["low"] <= meta["best"] <= meta["high"], key
        assert meta["confidence"] in {"high", "medium", "low"}, key
        for end in (meta["low"], meta["high"]):
            cost_model.CostParams.from_flat({key: end}, config.DEFAULT_COST_PARAMS)  # validates
    best = {key: meta["best"] for key, meta in config.COST_PARAM_META.items()}
    with open(config.PARAMS_DIR / "ordering_constraints.csv", newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            assert row["lesser"] in flat and row["greater"] in flat, row
            assert best[row["lesser"]] < best[row["greater"]], row
