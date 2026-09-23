from types import SimpleNamespace

import numpy as np
import pytest

from transport import rasters


def _transform(x0, y0, cell):
    return SimpleNamespace(a=cell, c=x0, e=-cell, f=y0)


def test_alignment_of_the_real_built_up_raster_is_exact():
    # EMC-BUILT-S NRES 30ss: 2 padding columns west of -180, top edge 108 rows below lat 90
    assert rasters.tif_alignment(_transform(-180.01666666666668, 89.1, 1 / 120), 6) == (2, 108)


def test_alignment_of_the_real_population_raster_rounds_a_45m_offset():
    # GHS-POP 30ss: 0.95 columns / 108.05 rows off - within a tenth of a cell? no, 0.05 is; 0.95 rounds to 1
    assert rasters.tif_alignment(_transform(-180.00791593130032, 89.0995831776456, 0.00833333330032682), 6) == (1, 108)


def test_alignment_rejects_a_raster_off_the_lattice_or_the_block_rows():
    with pytest.raises(ValueError, match="lattice"):
        rasters.tif_alignment(_transform(-180.0 - 0.5 / 120, 89.1, 1 / 120), 6)  # half a cell off
    with pytest.raises(ValueError, match="multiple"):
        rasters.tif_alignment(_transform(-180.0, 90.0 - 5 / 120, 1 / 120), 6)  # top edge 5 rows down
    with pytest.raises(ValueError, match="cell size"):
        rasters.tif_alignment(_transform(-180.0, 90.0, 1 / 100), 6)


def test_block_sum_preserves_mass_and_zeroes_nodata():
    a = np.arange(36, dtype="float64").reshape(6, 6)
    a[0, 0] = -200  # nodata sentinel
    out = rasters.block_sum(a, 3)
    assert out.shape == (2, 2)
    assert out.sum() == pytest.approx(np.arange(1, 36).sum())
    assert out[0, 0] == pytest.approx(a[0:3, 0:3].clip(0).sum())


def test_crop_name_from_path_strips_the_cropgrids_prefix():
    from pathlib import Path

    assert rasters._crop_name_from_path(Path("CROPGRIDSv1.08_coffee.nc")) == "coffee"
    assert rasters._crop_name_from_path(Path("/some/dir/CROPGRIDSv1.08_sugarbeet.nc")) == "sugarbeet"
