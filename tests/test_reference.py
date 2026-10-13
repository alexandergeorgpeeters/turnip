import pandas as pd
import pytest

from transport import reference


def _ref_rows():
    cols = ["origin", "destination", "truck_km", "train_km", "inland_ship_km", "sea_km", "source", "row_kind", "exclude"]
    return pd.DataFrame([
        ["AR", "AR", 400, 80, 10, 0, "PEFCR", "domestic", ""],
        ["NL", "NL", 100, 0, 20, 0, "PEFCR", "domestic", ""],
        ["AR", "NL", 0, 0, 0, 10000, "FeedPrint", "sea_only", ""],
        ["HU", "BE", 670, 614, 118, 0, "PEFCR", "land_mix", ""],
        ["NE", "NL", 0, 0, 0, 7000, "FeedPrint", "sea_only", "copy_of_NG"],
    ], columns=cols)


def test_row_kind():
    assert reference.row_kind(400, 80, 10, 0, domestic=True) == "domestic"
    assert reference.row_kind(0, 0, 0, 0, domestic=False) == "zero"
    assert reference.row_kind(0, 0, 0, 900, domestic=False) == "sea_only"
    assert reference.row_kind(50, 0, 0, 784, domestic=False) == "sea_mix"
    assert reference.row_kind(2632, 0, 0, 0, domestic=False) == "land_single"
    assert reference.row_kind(670, 614, 118, 0, domestic=False) == "land_mix"


def test_fix_code_maps_workbook_codes_to_iso():
    assert [reference.fix_code(c) for c in ("UK", "UR", "PA", "NL")] == ["GB", "UY", "PY", "NL"]


def test_sea_only_row_is_completed_with_both_domestic_rows_and_excluded_rows_are_dropped():
    lanes = reference.comparable_journeys(_ref_rows()).set_index(["origin", "destination"])
    assert ("NE", "NL") not in lanes.index
    row = lanes.loc[("AR", "NL")]
    assert (row["ref_truck"], row["ref_train"], row["ref_inland_ship"], row["ref_sea"]) == (500, 80, 30, 10000)
    assert row["raw_sea_km"] == 10000
    assert lanes.loc[("HU", "BE"), "ref_truck"] == 670  # other kinds as they are


def _lanes(truck=0, train=0, ship=0, sea=0, kind="sea_mix"):
    return pd.DataFrame([{"origin": "A", "destination": "B", "source": "PEFCR", "row_kind": kind, "raw_sea_km": sea,
                          "ref_truck": truck, "ref_train": train, "ref_inland_ship": ship, "ref_sea": sea}])


def _pred(truck=0, train=0, ship=0, sea=0, air=0):
    return pd.DataFrame([{"origin": "A", "destination": "B", "model_truck": truck, "model_train": train,
                          "model_inland_ship": ship, "model_sea": sea, "model_air": air}])


def test_identical_journey_has_no_error():
    s = reference.score_lanes(_lanes(truck=100, sea=900), _pred(truck=100, sea=900))
    assert s["error"].iloc[0] == 0 and s["bucket"].iloc[0] == "geometry"


def test_wrong_main_mode_is_all_mode_choice_and_error_two():
    s = reference.score_lanes(_lanes(sea=1000), _pred(truck=1000))
    assert s["error"].iloc[0] == pytest.approx(2.0) and s["bucket"].iloc[0] == "mode_choice"


def test_same_mode_longer_route_is_geometry():
    s = reference.score_lanes(_lanes(sea=1000), _pred(sea=1300))
    assert s["error"].iloc[0] == pytest.approx(0.3) and s["bucket"].iloc[0] == "geometry"


def test_air_counts_as_error_and_can_be_the_main_mode():
    s = reference.score_lanes(_lanes(sea=1000), _pred(air=1000))
    assert s["model_main"].iloc[0] == "air" and s["error"].iloc[0] == pytest.approx(2.0)


def test_single_mode_floor_of_a_mix():
    s = reference.score_lanes(_lanes(truck=500, train=300, ship=200, kind="land_mix"), _pred(truck=1000))
    assert s["single_mode_floor"].iloc[0] == pytest.approx(1.0)
    assert reference.score_lanes(_lanes(truck=500, kind="land_single"), _pred(truck=500))["single_mode_floor"].iloc[0] == 0


def test_ferry_km_count_as_sea():
    class_breakdown = {"by_mode": {"road": {"km": 10.0}, "ferry": {"km": 90.0}, "sea": {"km": 100.0}}}
    km = reference.km_by_ref_mode(class_breakdown)
    assert km["truck"] == 10 and km["sea"] == 190 and km["air"] == 0


def test_table_means_cells_not_lanes_and_parts_add_up():
    rows = []
    for i in range(12):  # a big cell with error 0
        rows.append({"origin": f"A{i}", "destination": "B", "source": "PEFCR", "row_kind": "sea_mix", "raw_sea_km": 100,
                     "ref_truck": 0, "ref_train": 0, "ref_inland_ship": 0, "ref_sea": 100})
    for i in range(10):  # another big cell, error 2 (mode choice)
        rows.append({"origin": f"C{i}", "destination": "B", "source": "FeedPrint", "row_kind": "land_single", "raw_sea_km": 0,
                     "ref_truck": 100, "ref_train": 0, "ref_inland_ship": 0, "ref_sea": 0})
    lanes = pd.DataFrame(rows)
    preds = pd.DataFrame([
        {"origin": r["origin"], "destination": "B", "model_truck": 0 if r["ref_sea"] else 0, "model_train": 0,
         "model_inland_ship": 0, "model_sea": 100 if r["ref_sea"] else 100, "model_air": 0} for r in rows])
    table = reference.score_table(reference.score_lanes(lanes, preds))
    head = reference.headline(table)
    assert head["error"] == pytest.approx(1.0)  # (0 + 2) / 2 cells, not lane-weighted
    assert head["mode_choice"] + head["geometry"] == pytest.approx(head["error"])
    small = reference.headline(table, min_lanes=11)  # only the 12-lane cell counts
    assert small["error"] == 0


def test_load_reference_explains_where_the_gitignored_file_comes_from(tmp_path):
    with pytest.raises(FileNotFoundError, match="build_reference_distances"):
        reference.load_reference(tmp_path / "missing.csv")
