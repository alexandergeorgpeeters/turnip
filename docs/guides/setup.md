# Setup

> **What this is:** how to install the project and where the input data comes from.
> **Read this when:** you set up a new machine, or a stage complains about a missing input file.

```
python -m venv .venv
.venv/Scripts/activate         # or source .venv/bin/activate on macOS/Linux
pip install -r requirements-lock.txt
pip install -e .
```

`python scripts/fetch_data.py` downloads the four inputs below (skipping what exists; `--check` only reports). The
`journey` stage itself needs four more gitignored files in `data/external/`
(road/rail/sea come pre-built from `scgraph`, fetched and cached automatically -
no manual download for those):

- `world_port_index.json` - NGA Publication 150, World Port Index, 2019 edition, via a GitHub mirror (the official NGA site and HDX were both script-hostile when this was fetched)
- `ourairports_airports.csv` - [OurAirports](https://ourairports.com/data/) full airport list, via the [davidmegginson/ourairports-data](https://github.com/davidmegginson/ourairports-data) mirror
- `HydroRIVERS_v10_shp.zip` (~1.3 GB) - [HydroRIVERS v1.0](https://www.hydrosheds.org/products/hydrorivers) global river network (WWF/HydroSHEDS), extracted on first use into `data/external/extracted/`
- `data/raw/navigable_rivers.csv` (committed, not downloaded) - the 34 Golden Inland Waterways of Wang et al. 2020 (Supplementary Table 4) for the waterway mode, see [decision 0020](../decisions/0020-golden-inland-waterways.md); the paper and its supplement are kept as `data/external/Golden Inland Waterways.pdf` and `... SM.pdf`
- `data/raw/ferry_routes.csv` (committed, not downloaded) - the curated Ro-Ro ferry links (terminals with coordinates, sailing km, tier) for the ferry mode, see [decision 0021](../decisions/0021-ro-ro-ferry-mode.md)
- `un-locode-code-list.csv` - [UN/LOCODE](https://unece.org/trade/cefact/UNLOCODE-Download) (UNECE), via the maintained [datasets/un-locode](https://github.com/datasets/un-locode) CSV mirror, PDDL/public domain - drives inland (river/canal) port connectivity for the waterway mode (`inland_ports.py`)

The role-specific legs need nothing more to *run* (they read the committed
`country_role_points.csv` / `within_country_distances.csv`). To *regenerate*
those two files, install the raster stack (`pip install -r
requirements-raster.txt`: rasterio, geopandas, netCDF4) and put these in
`data/external/` (all gitignored; ~1.4 GB, the zips are extracted on first use
into `data/external/extracted/`):

- `CROPGRIDSv1.08_NC_maps.zip` - [CROPGRIDS](https://doi.org/10.6084/m9.figshare.22491997) (Tang et al. 2024, CC BY 4.0)
- `GHS_POP_E2020_GLOBE_R2023A_4326_30ss_V1_0.zip` - [GHS-POP R2023A](https://human-settlement.emergency.copernicus.eu/) (30 arcsec, WGS84)
- `EMC_BUILT_S_NRES_E2022_GLOBE_R2025A_4326_30ss_V1_0.zip` - non-residential built-up surface, same GHSL download page (30 arcsec, WGS84)
- `boundaries/ne_10m_admin_0_map_units.zip` - [Natural Earth](https://www.naturalearthdata.com/) 1:10m admin-0 map units (public domain)

GHSL data: European Commission, Joint Research Centre - reuse authorised
with source acknowledgement.
