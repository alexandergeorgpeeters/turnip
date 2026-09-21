import importlib.util
from pathlib import Path

import numpy as np
import pytest

_SPEC = importlib.util.spec_from_file_location(
    "plot_role_points_figure", Path(__file__).parents[1] / "scripts" / "plot_role_points_figure.py"
)
fig = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(fig)  # matplotlib is imported lazily inside main(), so this needs no plotting stack


def test_cell_area_shrinks_with_latitude_and_matches_the_equatorial_value():
    assert fig.cell_area_km2(0.0) == pytest.approx((111.195 * 0.05) ** 2)
    assert fig.cell_area_km2(60.0) == pytest.approx(fig.cell_area_km2(0.0) / 2, rel=1e-3)


def test_intensity_units():
    area = 30.0  # km2
    # 1 km2 = 100 ha, so ha per km2 reads directly as % of land: 300 ha in 30 km2 = 10 %
    assert fig.to_intensity("cultivation", 300.0, area) == pytest.approx(10.0)
    # multi-cropping can exceed 100 % of the land, which is clipped
    assert fig.to_intensity("cultivation", 30 * 250.0, area) == 100.0
    # 3e5 m2 of non-residential buildings in 30 km2 = 1e4 m2/km2 = 1 % of land
    assert fig.to_intensity("processing", 3e5, area) == pytest.approx(1.0)
    assert fig.to_intensity("consumption", 3000.0, area) == pytest.approx(100.0)  # people per km2


def test_log_limits_ignore_zeros_nan_and_extreme_cells():
    values = np.concatenate([np.full(50, np.nan), np.zeros(50), np.linspace(1, 100, 1000), [1e6]])
    lo, hi = fig.log_limits(values)
    assert 1 < lo < 10 and 90 < hi < 1e3  # the 1e6 outlier does not set the top of the scale
    assert fig.log_limits([5.0, 5.0, 5.0])[1] > fig.log_limits([5.0, 5.0, 5.0])[0]  # degenerate range widened
    with pytest.raises(ValueError):
        fig.log_limits([0.0, np.nan])


def test_nice_log_ticks_stay_inside_the_range_and_are_few():
    ticks = fig.nice_log_ticks(0.02, 400)
    assert 2 <= len(ticks) <= 4 and all(0.02 <= t <= 400 for t in ticks)
    assert fig.nice_log_ticks(2.0, 2.5) == [2.0, 2.5]  # no 1-3-10 value inside: fall back to the ends


def test_derived_ramps_are_light_to_dark_and_keep_the_blue_lightness_steps():
    blue = fig.derive_ramp("#2a78d6")
    assert blue == fig.BLUE_RAMP
    reference = fig.ramp_lightness(blue)
    assert reference == sorted(reference, reverse=True)
    for hue in ("#eb6834", "#1baf7a"):
        ramp = fig.derive_ramp(hue)
        light = fig.ramp_lightness(ramp)
        assert len(ramp) == len(blue) and light == sorted(light, reverse=True)
        assert np.allclose(light, reference, atol=0.02)  # same lightness steps as the blue ramp
        assert all(len(c) == 7 and c.startswith("#") for c in ramp)


def test_role_shifts_are_the_centroid_to_point_distance():
    countries = {"AA": {"lat": 0.0, "lon": 0.0}}
    points = {("AA", role): {"lat": 0.0, "lon": 1.0} for role in ("cultivation", "processing", "consumption")}
    shifts = fig.role_shifts_km(countries, points, ["AA"])
    assert shifts[("AA", "cultivation")] == pytest.approx(111.19, abs=0.1)


def test_role_letters_are_unique_and_cover_every_panel_role():
    roles = [role for role, *_ in fig.ROLE_PANELS]
    assert sorted(fig.ROLE_LETTER) == sorted(roles)
    assert len(set(fig.ROLE_LETTER.values())) == len(roles)  # "consumption" must not reuse cultivation's "C"


def test_presets_only_reference_known_views():
    for name, preset in fig.PRESETS.items():
        assert all(code in fig.VIEW_LIBRARY for code in preset["codes"]), name
        assert len(preset["codes"]) == 3
