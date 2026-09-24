import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

_SCRIPTS = Path(__file__).parents[1] / "scripts"
sys.path.insert(0, str(_SCRIPTS))  # the figure script imports plot_role_points_figure from its own folder
_SPEC = importlib.util.spec_from_file_location("plot_product_journey_figure", _SCRIPTS / "plot_product_journey_figure.py")
fig = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(fig)  # matplotlib is imported lazily inside main()

from transport import config  # noqa: E402

_SPEC_CMP = importlib.util.spec_from_file_location(
    "plot_product_class_comparison_figure", _SCRIPTS / "plot_product_class_comparison_figure.py"
)
cmp_fig = importlib.util.module_from_spec(_SPEC_CMP)
_SPEC_CMP.loader.exec_module(cmp_fig)


def test_fit_extent_contains_the_bounds_and_matches_the_aspect():
    bounds = (0.0, 0.0, 100.0, 40.0)
    xmin, xmax, ymin, ymax = fig.fit_extent(bounds, aspect=2.0, pad=0.1)
    assert xmin < 0 and xmax > 100 and ymin < 0 and ymax > 40
    assert (xmax - xmin) / (ymax - ymin) == pytest.approx(2.0)
    assert (xmin + xmax) / 2 == pytest.approx(50.0) and (ymin + ymax) / 2 == pytest.approx(20.0)  # centred


def test_fit_extent_widens_or_heightens_as_needed_and_survives_a_single_point():
    tall = fig.fit_extent((0.0, 0.0, 10.0, 100.0), aspect=2.0, pad=0.0)
    assert (tall[1] - tall[0]) / (tall[3] - tall[2]) == pytest.approx(2.0) and tall[3] - tall[2] == pytest.approx(100.0)
    dot = fig.fit_extent((5.0, 5.0, 5.0, 5.0), aspect=1.5)
    assert dot[1] > dot[0] and dot[3] > dot[2]


def test_mode_segments_merge_contiguous_edges_and_drop_transfers():
    coords = [[0, 0], [0, 1], [0, 2], [0, 3], [0, 4], [0, 5]]
    edges = [("road", 10.0), ("road", 5.0), ("transfer", 0.1), ("sea", 100.0), ("sea", 50.0)]
    segments = fig.mode_segments(edges, coords)
    assert [s["mode"] for s in segments] == ["road", "sea"]
    assert segments[0]["km"] == 15.0 and segments[1]["km"] == 150.0
    # the transfer edge extends the road polyline to its far node; the sea run starts at the next node
    assert segments[0]["coords"] == [[0, 0], [0, 1], [0, 2], [0, 3]]
    assert segments[1]["coords"] == [[0, 3], [0, 4], [0, 5]]


def test_mode_segments_keep_repeated_modes_apart_and_ignore_a_leading_transfer():
    coords = [[0, i] for i in range(5)]
    segments = fig.mode_segments([("transfer", 0.0), ("road", 1.0), ("sea", 2.0), ("road", 3.0)], coords)
    assert [s["mode"] for s in segments] == ["road", "sea", "road"]


def test_nearest_port_names_only_within_the_tolerance():
    port_list = [
        {"name": "RIO DE JANEIRO", "lat": -22.9, "lon": -43.17},
        {"name": "LA SPEZIA", "lat": 44.1, "lon": 9.83},
    ]
    assert fig.nearest_port(port_list, -22.9, -43.17) == "Rio de Janeiro"
    assert fig.nearest_port(port_list, 44.11, 9.84) == "La Spezia"
    assert fig.nearest_port(port_list, 30.0, 0.0) is None
    assert fig.nearest_port([], 0.0, 0.0) is None


def test_pretty_port_name_and_coordinate_format():
    assert fig.pretty_port_name("PORT OF SPAIN") == "Port of Spain"
    assert fig.fmt_latlon(-20.62, -45.07) == "20.6\u00b0S 45.1\u00b0W"
    assert fig.fmt_latlon(44.7, 11.04) == "44.7\u00b0N 11.0\u00b0E"


def test_polyline_midpoint_is_at_half_the_arc_length():
    xy = np.array([[0.0, 0.0], [10.0, 0.0], [10.0, 30.0]])  # total length 40 -> the middle is 20 along
    point, direction = fig.polyline_midpoint(xy)
    assert point == pytest.approx([10.0, 10.0]) and direction == pytest.approx([0.0, 1.0])


def test_seam_boxes_leave_a_gap_at_the_far_meridian_of_the_projection():
    (east, west) = fig.seam_boxes(160.0)  # far meridian of a lon_0=160 map: -20
    assert east[0] == pytest.approx(-19.9) and east[2] == 180.0
    assert west[0] == -180.0 and west[2] == pytest.approx(-20.1)
    east, west = fig.seam_boxes(-32.0)  # seam at 148: still two boxes that leave a gap there
    assert east[0] == pytest.approx(148.1) and west[2] == pytest.approx(147.9)


def _leg(modes_coords, start, end):
    return {
        "segments": [{"mode": m, "km": 1.0, "coords": c} for m, c in modes_coords],
        "approach_start": [start, modes_coords[0][1][0]],
        "approach_end": [modes_coords[-1][1][-1], end],
    }


def test_stop_geometry_picks_the_road_next_to_each_stop_and_dedupes_the_shared_port():
    leg1 = _leg([("road", [[0, 0], [0, 1]]), ("sea", [[0, 1], [5, 5]]), ("rail", [[5, 5], [5, 6]])], (0, -0.1), (5, 6.1))
    leg2 = _leg([("rail", [[5, 6], [5, 5]]), ("sea", [[5, 5], [9, 9]]), ("road", [[9, 9], [9, 10]])], (5, 6.1), (9, 10.1))
    legs = [leg1, leg2]

    first = fig.stop_geometry(legs, 0)
    assert [s["mode"] for s in first["segments"]] == ["road"] and first["ports"] == [[0, 1]]

    middle = fig.stop_geometry(legs, 1)
    assert [s["mode"] for s in middle["segments"]] == ["rail", "rail"]  # arrival by rail, departure by rail
    assert middle["ports"] == [[5, 5]]  # both legs use the same port node: listed once
    assert len(middle["approaches"]) == 2

    last = fig.stop_geometry(legs, 2)
    assert [s["mode"] for s in last["segments"]] == ["road"] and last["ports"] == [[9, 9]]


def test_stop_geometry_without_a_mode_change_has_no_port():
    leg = _leg([("road", [[0, 0], [0, 1]])], (0, 0), (0, 1))
    assert fig.stop_geometry([leg, leg], 0)["ports"] == []


def test_every_preset_has_windows_for_its_countries_and_valid_layout():
    for name, preset in fig.JOURNEYS.items():
        assert len(preset["stops"]) == 3 and preset["layout"] in ("right", "bottom"), name
        for code, _ in preset["stops"]:
            assert code in fig.COUNTRY_WINDOWS, (name, code)


def test_every_preset_crop_has_a_valid_product_class():
    for name, preset in fig.JOURNEYS.items():
        assert preset["crop"] in config.CROP_PRODUCT_CLASSES, name
        assert config.CROP_PRODUCT_CLASSES[preset["crop"]] in config.PRODUCT_CLASSES, name


def test_class_grid_puts_each_of_the_six_classes_in_its_own_cell():
    cells = {c: cmp_fig.class_grid_position(c) for c in config.PRODUCT_CLASSES}
    assert len(set(cells.values())) == 6
    assert set(cells.values()) == {(r, c) for r in range(2) for c in range(3)}
    assert cells["bulk_ambient"] == (0, 0) and cells["fresh_refrigerated"] == (1, 2)


def test_class_label_and_mode_breakdown():
    assert cmp_fig.class_label("fresh_refrigerated") == "Fresh · refrigerated"
    result = {"road_km": 810.6, "rail_km": 1195.9, "sea_km": 8384.8, "air_km": 0.0, "waterway_km": None}
    assert cmp_fig.mode_breakdown(result) == "sea 8,385 · rail 1,196 · road 811 km"


def test_every_comparison_pair_has_stop_labels_for_both_countries():
    for name, preset in cmp_fig.PAIRS.items():
        codes = {preset["from"][0], preset["to"][0]}
        assert set(preset["stop_labels"]) == codes, name
