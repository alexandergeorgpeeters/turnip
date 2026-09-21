"""Spike A for the raster-based role points: do the three raster inputs load
onto the common 0.05 deg grid correctly, and which countries end up with no
usable weight?

Checks (each is a way the raster stack can silently go wrong):
  - global totals vs known values (world population ~7.8 B people, cropland
    harvested area ~1.4-1.6 B ha), before AND after resampling - the resampling
    must not lose mass
  - grid orientation: a known city cell must be north-up (row 0 = north) and
    carry population; a flipped CROPGRIDS grid would still "load" fine
  - country attribution: share of each role's mass falling in NO country, and
    rasterized area vs the country_list area for a spread of countries
  - per role, countries with < 5 weighted cells (these fall back to the
    centroid in the points stage)

Usage: python scripts/spike_raster_inspect.py   (needs requirements-raster.txt;
first run builds + caches data/external/extracted/role_grids_0p05.npz, ~1-2 min)
"""

import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from transport import country_list, rasters  # noqa: E402

MIN_CELLS = 5
AREA_CHECK = ["US", "RU", "CN", "BR", "AU", "CA", "IN", "ID", "FR", "GB", "NL", "NO", "IT", "JP", "CL", "EG", "GF", "RE", "MT", "SG", "HK", "PR", "PS"]


def main():
    t0 = time.time()
    countries = country_list.load_countries()
    codes = [c["alpha_2"] for c in countries]
    by_code = {c["alpha_2"]: c for c in countries}
    grids = rasters.build_role_grids(codes, use_cache=False)
    print(f"grids ready in {time.time() - t0:.0f}s\n")

    lat, lon = rasters.cell_centres()
    country = grids["country"]

    print("orientation check (Paris 48.85N 2.35E, Sao Paulo -23.55 -46.63):")
    for name, la, lo in (("Paris", 48.85, 2.35), ("Sao Paulo", -23.55, -46.63)):
        i, j = int(np.argmin(abs(lat - la))), int(np.argmin(abs(lon - lo)))
        who = codes[country[i, j] - 1] if country[i, j] else "-"
        print(f"  {name}: cell ({i},{j}) country {who}, pop {grids['consumption'][i, j]:,.0f}, "
              f"nonres {grids['processing'][i, j]:,.0f} m2, crop {grids['cultivation'][i, j]:,.0f} ha")

    print("\nglobal totals on the 0.05 deg grid, and share of mass outside every country:")
    for role, unit, expected in (
        ("consumption", "people", "~7.84e9"),
        ("processing", "m2", "~4.3e10 (source file total)"),
        ("cultivation", "ha", "~1.45e9 (CROPGRIDS harvarea)"),
    ):
        w = grids[role].astype("float64")
        total = w.sum()
        orphan = w[country == 0].sum()
        print(f"  {role:12s} total {total:.4g} {unit} (expect {expected}); in no country: {orphan / total:.3%}")

    print("\nrasterized cell area vs country_list area_km2 (cell area = 0.05 deg^2 * cos(lat)):")
    cell_km2 = (111.195 * 0.05) ** 2 * np.cos(np.radians(lat))[:, None] * np.ones((1, rasters.N_LON))
    for code in AREA_CHECK:
        if code not in by_code:
            continue
        got = cell_km2[country == codes.index(code) + 1].sum()
        want = by_code[code]["area_km2"]
        ratio = f"x{got / want:.2f}" if want else "n/a"
        print(f"  {code}: {got:>12,.0f} km2 rasterized vs {want or float('nan'):>12,.0f} listed  {ratio}")

    print(f"\ncountries with < {MIN_CELLS} weighted cells per role (centroid fallback in the points stage):")
    for role in rasters.ROLES:
        counts = np.bincount(country[grids[role] > 0], minlength=len(codes) + 1)[1:]
        weak = [c for c, n in zip(codes, counts) if n < MIN_CELLS]
        print(f"  {role:12s} {len(weak):3d}: {' '.join(weak)}")
    print(f"\ntotal {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
