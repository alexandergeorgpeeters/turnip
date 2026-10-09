import math

import numpy as np
import pandas as pd
import pytest

from transport import config, cost_model, optimization as opt

CONSTRAINTS = [("money_per_tkm.sea", "money_per_tkm.road", True), ("transfer_hours.ferry_terminal", "transfer_hours.hub", True)]


def _meta(keys):
    return {k: {"low": lo, "high": hi, "best": b} for k, (lo, hi, b) in keys.items()}


def _flat():
    return config.DEFAULT_COST_PARAMS.to_flat()


def test_registry_has_ranges_for_every_block_and_speed_key():
    _, meta = cost_model.read_params_csv(config.COST_PARAMETERS_CSV)
    for block in opt.BLOCKS:
        opt.Space(opt.screening_keys(block), meta)  # raises on a missing low/high
    assert opt.NUMERAIRE not in sum(opt.BLOCKS.values(), ())
    assert set(sum(opt.BLOCKS.values(), ())) <= set(cost_model.flat_keys())


def test_unit_mapping_round_trips_and_uses_log_for_wide_ranges():
    space = opt.Space(["a", "b"], _meta({"a": (0.002, 0.04, None), "b": (10, 20, None)}))
    assert list(space.log) == [True, False]
    unit = np.array([0.3, 0.8])
    assert np.allclose(space.to_unit(space.from_unit(unit)), unit)
    assert space.from_unit([0.5, 0.5])[0] == pytest.approx(math.sqrt(0.002 * 0.04))  # log midpoint
    assert space.from_unit([0.5, 0.5])[1] == pytest.approx(15)
    assert np.allclose(space.from_unit([-1, 2]), [0.002, 20])  # clipped to the range


def test_space_rejects_a_key_without_a_researched_range():
    with pytest.raises(ValueError, match="no researched"):
        opt.Space(["a"], _meta({"a": (None, None, None)}))


def test_clean_number_keeps_integers_and_four_digits():
    assert opt.clean_number(65.0) == 65 and isinstance(opt.clean_number(65.0), int)
    assert opt.clean_number(0.0123456) == 0.01235


def test_violations_and_feasibility():
    flat = _flat()
    assert opt.is_feasible(flat, CONSTRAINTS)
    bad = {**flat, "money_per_tkm.sea": flat["money_per_tkm.road"]}  # strict: equal is a violation
    assert opt.violations(bad, CONSTRAINTS) == ["money_per_tkm.sea < money_per_tkm.road"]
    assert not opt.is_feasible(bad, CONSTRAINTS)
    assert not opt.is_feasible({**flat, "road_long_haul_speed_factor": 1.5}, CONSTRAINTS)  # CostParams.validate


def test_registry_default_satisfies_its_ordering_constraints():
    constraints = opt.load_constraints(config.PARAMS_DIR / "ordering_constraints.csv")
    assert opt.violations(_flat(), constraints) == []


def test_flat_id_is_stable_and_rounds():
    flat = _flat()
    assert opt.flat_id(flat) == opt.flat_id(dict(reversed(list(flat.items()))))
    assert opt.flat_id(flat) != opt.flat_id({**flat, "road_free_hours": flat["road_free_hours"] + 1})
    assert opt.flat_id(flat) == opt.flat_id({**flat, "road_free_hours": flat["road_free_hours"] + 0.0000000001})


def test_sobol_points_are_reproducible_and_in_the_cube():
    a, b = opt.sobol_points(5, 16, seed=3), opt.sobol_points(5, 16, seed=3)
    assert a.shape == (16, 5) and np.array_equal(a, b)
    assert a.min() >= 0 and a.max() <= 1


def test_clip_feasible_stops_at_the_constraint_and_never_moves_other_keys():
    flat = _flat()
    out = opt.clip_feasible(flat, "money_per_tkm.sea", 0.5, CONSTRAINTS)  # far above road
    assert out is not None
    assert flat["money_per_tkm.sea"] < out["money_per_tkm.sea"] < flat["money_per_tkm.road"]
    assert {k: v for k, v in out.items() if k != "money_per_tkm.sea"} == {k: v for k, v in flat.items() if k != "money_per_tkm.sea"}
    assert opt.clip_feasible(flat, "money_per_tkm.sea", 0.01, CONSTRAINTS)["money_per_tkm.sea"] == 0.01  # feasible: as asked


def test_neighbours_move_one_key_by_the_step_and_respect_the_range():
    space = opt.Space(["road_free_hours", "air_anchor_km"], _meta({"road_free_hours": (9, 12, None), "air_anchor_km": (6000, 10000, None)}))
    flat = {**_flat(), "road_free_hours": 12, "air_anchor_km": 8000}
    out = opt.neighbours(space, flat, 0.25, flat)
    assert len(out) == 3  # road_free_hours is at its top: only the downward move
    assert sorted(o["air_anchor_km"] for o in out if o["air_anchor_km"] != 8000) == [7000, 9000]
    assert all(o["road_free_hours"] <= 12 for o in out)


def test_loss_and_guardrail():
    baseline = {"ref_cal_mode_choice": 0.4, "cx_cal_slow_ambient": 85.0, "cx_cal_mean": 70.0}
    good = {"ref_cal_mode_choice": 0.3, "cx_cal_slow_ambient": 84.5, "feasible": True}
    bad = {"ref_cal_mode_choice": 0.1, "cx_cal_slow_ambient": 80.0, "feasible": True}
    assert opt.effective_loss(good, baseline, "bulk") == 0.3
    assert opt.effective_loss(bad, baseline, "bulk") == math.inf
    assert opt.effective_loss({**good, "feasible": False}, baseline, "bulk") == math.inf
    assert opt.effective_loss({**good, "ref_cal_mode_choice": float("nan")}, baseline, "bulk") == math.inf
    assert opt.effective_loss({"cx_cal_mean_eur": 75.0, "feasible": True}, baseline, "nonbulk") == -75.0


def test_eval_log_resumes_and_rejects_another_header(tmp_path):
    path = tmp_path / "log.csv"
    log = opt.EvalLog(path, ["k1"], ["loss"])
    log.append({"stage": "sobol", "id": "abc", "feasible": True, "k1": 1.5, "loss": 0.2})
    again = opt.EvalLog(path, ["k1"], ["loss"])
    assert "abc" in again and again["abc"]["loss"] == 0.2 and len(again.frame()) == 1
    with pytest.raises(ValueError, match="other columns"):
        opt.EvalLog(path, ["k1", "k2"], ["loss"])


def test_score_columns_by_block():
    assert "ref_cal_mode_choice" in opt.score_columns("bulk", ["slow_ambient"])
    assert not any(c.startswith("ref_") for c in opt.score_columns("nonbulk", ["medium_ambient"]))
    assert "cx_hold_mean" in opt.score_columns("nonbulk", ["medium_ambient"])


def test_screening_table_flags_inert_keys():
    cols = ["ref_cal_mode_choice", "cx_cal_slow_ambient", "cx_cal_mean"]
    base = dict(zip(cols, (0.4, 85.0, 85.0)))
    results = {
        ("a", "low"): {"a": 1, **dict(zip(cols, (0.4, 85.0, 85.0)))},
        ("a", "high"): {"a": 2, **dict(zip(cols, (0.4005, 85.1, 85.1)))},
        ("b", "low"): {"b": 1, **dict(zip(cols, (0.3, 85.0, 85.0)))},
        ("b", "high"): None,
    }
    table = opt.screening_table(base, results, cols)
    inert = table.groupby("key")["inert"].first()
    assert bool(inert["a"]) and not bool(inert["b"])


def _search_frame(space, units, losses, guard=90.0):
    base = _flat()
    rows = []
    for i, (u, v) in enumerate(zip(units, losses)):
        flat = space.flat_from_unit(u, base)
        rows.append({**flat, "id": str(i), "stage": "sobol", "feasible": True, "ref_cal_mode_choice": v,
                     "cx_cal_slow_ambient": guard, "loss_se": 0.0})
    return pd.DataFrame(rows)


def test_choose_takes_the_closest_to_best_among_those_within_noise():
    space = opt.Space(["road_free_hours", "air_anchor_km"], _meta({"road_free_hours": (9, 12, 11), "air_anchor_km": (6000, 10000, 8500)}))
    units = [[0.0, 0.0], space.best_unit(_flat()), [1.0, 1.0], [0.5, 0.5]]
    frame = _search_frame(space, units, [0.30, 0.31, 0.50, 0.90])
    baseline = {"ref_cal_mode_choice": 0.4, "cx_cal_slow_ambient": 90.0, "loss_se": 0.02}
    pick, info = opt.choose(frame, space, _flat(), "bulk", baseline, 1.0)
    assert pick["id"] == "1" and info["n_within"] == 2  # 0.30 and 0.31 are within 0.02; the second is nearer to best
    assert opt.choose(frame, space, _flat(), "bulk", baseline, 0.0)[0]["id"] == "0"


def test_choose_flags_a_value_on_the_bound_and_respects_the_guardrail():
    space = opt.Space(["road_free_hours"], _meta({"road_free_hours": (9, 12, 11)}))
    frame = _search_frame(space, [[0.0], [0.5]], [0.2, 0.3])
    baseline = {"ref_cal_mode_choice": 0.4, "cx_cal_slow_ambient": 90.0, "loss_se": 0.0}
    pick, info = opt.choose(frame, space, _flat(), "bulk", baseline)
    assert pick["id"] == "0" and info["on_bound"] == ["road_free_hours"]
    with pytest.raises(ValueError, match="guardrail"):
        opt.choose(_search_frame(space, [[0.0]], [0.2], guard=50.0), space, _flat(), "bulk", baseline)


def test_choose_reports_flat_directions():
    space = opt.Space(["road_free_hours"], _meta({"road_free_hours": (9, 12, 11)}))
    frame = _search_frame(space, [[0.0], [1.0]], [0.30, 0.30])
    baseline = {"ref_cal_mode_choice": 0.4, "cx_cal_slow_ambient": 90.0, "loss_se": 0.01}
    assert opt.choose(frame, space, _flat(), "bulk", baseline)[1]["flat"] == ["road_free_hours"]


def test_varying_keys_and_candidate_file_round_trip(tmp_path):
    frame = pd.DataFrame({"a": [1, 1], "b": [1, 2]})
    assert opt.varying_keys(frame, ["a", "b"]) == ["b"]
    base = _flat()
    chosen = {**base, "transfer_hours.sea_port": 48.123456, "road_free_hours": 11}
    path = tmp_path / "candidate_x.csv"
    opt.write_candidate(path, chosen, base, "test")
    params, _ = cost_model.read_params_csv(path, base=config.DEFAULT_COST_PARAMS)
    assert params.transfer_hours["sea_port"] == 48.12 and params.road_free_hours == 11
    assert params.speed_kmh == config.DEFAULT_COST_PARAMS.speed_kmh


def test_anchor_partners_are_the_fewest_that_carry_the_share():
    lanes = pd.DataFrame({"partner": ["UA", "UA", "BR", "US", "XX"], "tonnes": [40.0, 20.0, 25.0, 10.0, 5.0]})
    assert opt.anchor_partners(lanes, 0.5) == ["UA"]
    assert opt.anchor_partners(lanes, 0.8) == ["UA", "BR"]
    assert opt.anchor_partners(lanes, 1.0) == ["UA", "BR", "US", "XX"]


def test_bulk_guardrail_also_checks_anchor_agreement_and_the_rail_floor():
    baseline = {"cx_cal_slow_ambient": 85.0, "cx_anchor_slow_ambient": 90.0}
    ok = {"cx_cal_slow_ambient": 85.0, "cx_anchor_slow_ambient": 89.5, "cx_cal_pred_rail_share": 5.0}
    assert opt.guardrail_ok(ok, baseline, "bulk")
    assert not opt.guardrail_ok({**ok, "cx_anchor_slow_ambient": 80.0}, baseline, "bulk")
    assert not opt.guardrail_ok({**ok, "cx_cal_pred_rail_share": 1.0}, baseline, "bulk")
    assert opt.guardrail_ok({**ok, "cx_cal_pred_rail_share": float("nan")}, baseline, "bulk")


def test_bulk_score_columns_include_the_anchor_rail_and_corridor_columns():
    cols = opt.score_columns("bulk", ["slow_ambient"])
    assert {"cx_anchor_slow_ambient", "cx_cal_pred_rail_share", "cx_corr_UA_NL"} <= set(cols)
    assert "cx_corr_UA_NL" not in opt.score_columns("nonbulk", ["medium_refrigerated"])


def test_nonbulk_loses_a_set_that_misses_an_observed_air_lane():
    baseline = {"cx_air_missed": 0}
    assert opt.effective_loss({"cx_cal_mean_eur": 80.0, "cx_air_missed": 0, "feasible": True}, baseline, "nonbulk") == -80.0
    assert opt.effective_loss({"cx_cal_mean_eur": 90.0, "cx_air_missed": 2, "feasible": True}, baseline, "nonbulk") == math.inf
    assert {"cx_cal_mean_eur", "cx_air_missed", "cx_false_air"} <= set(opt.score_columns("nonbulk", ["fast_refrigerated"]))


def test_apply_ranges_narrows_a_range_without_touching_the_registry_and_rejects_bad_ones():
    meta = {"vot_eur_per_tonne_hour.fast": {"low": 5.0, "high": 35.0, "best": 15.0}}
    out = opt.apply_ranges(meta, ["vot_eur_per_tonne_hour.fast=14,20,16"])
    assert out["vot_eur_per_tonne_hour.fast"] == {"low": 14.0, "high": 20.0, "best": 16.0}
    assert meta["vot_eur_per_tonne_hour.fast"]["low"] == 5.0
    with pytest.raises(ValueError):
        opt.apply_ranges(meta, ["vot_eur_per_tonne_hour.fast=20,14"])
    with pytest.raises(ValueError):
        opt.apply_ranges(meta, ["nope=1,2"])
