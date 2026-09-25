"""Build webapp/static/data/countries.json: the country outlines the webapp draws and
clicks on (Natural Earth 1:10m map units, public domain), one simplified feature per
country in data/raw/country_list.csv, with properties {"iso2", "name"}.

The output is committed, so a fresh clone does not need this script or the
boundaries zip; run it only to regenerate the outlines.

Usage: python scripts/build_webapp_geo.py [--tolerance 0.04]
Needs geopandas (requirements-raster.txt) and data/external/boundaries/ne_10m_admin_0_map_units.zip.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import geopandas as gpd  # noqa: E402
import shapely  # noqa: E402
from shapely.geometry import mapping  # noqa: E402

from transport import config, country_list  # noqa: E402

OUTPUT = config.REPO_ROOT / "webapp" / "static" / "data" / "countries.json"
CODE_COLUMNS = ("SU_A3", "GU_A3", "ISO_A3", "ADM0_A3")  # most specific unit code first
# Natural Earth codes for units that are part of a listed country under another code
ALIASES = {"PSX": "PSE", "SOL": "SOM", "CYN": "CYP", "CNM": "CYP", "ESB": "CYP"}


def assign_countries(units, alpha_3_to_2):
    """iso2 per map unit: the first of CODE_COLUMNS that is a country in the list."""
    def pick(row):
        for column in CODE_COLUMNS:
            code = ALIASES.get(row[column], row[column])
            if code in alpha_3_to_2:
                return alpha_3_to_2[code]
        return None

    return units.apply(pick, axis=1)


def main(tolerance):
    countries = country_list.load_countries()
    alpha_3_to_2 = {c["alpha_3"]: c["alpha_2"] for c in countries}
    names = {c["alpha_2"]: c["name"] for c in countries}
    units = gpd.read_file(f"zip://{config.COUNTRY_BOUNDARIES_ZIP}")
    units["iso2"] = assign_countries(units, alpha_3_to_2)
    unmatched = units[units["iso2"].isna()]
    print(f"{len(unmatched)} of {len(units)} map units belong to no listed country (dropped): "
          f"{', '.join(sorted(unmatched['NAME'].astype(str)))[:400]}")
    dissolved = units.dropna(subset=["iso2"]).dissolve(by="iso2").reset_index()

    features = []
    for _, row in dissolved.iterrows():
        geometry = shapely.set_precision(row.geometry.simplify(tolerance, preserve_topology=True), 0.01)
        if geometry.is_empty:
            geometry = row.geometry  # never lose a tiny country to the simplification
        features.append({"type": "Feature", "properties": {"iso2": row["iso2"], "name": names[row["iso2"]]}, "geometry": mapping(geometry)})
    without_outline = sorted(set(names) - {f["properties"]["iso2"] for f in features})
    print(f"{len(features)} country outlines; no outline for {len(without_outline)}: {without_outline}")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps({"type": "FeatureCollection", "features": features}, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {OUTPUT} ({OUTPUT.stat().st_size / 1e6:.2f} MB)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build the webapp's country outlines")
    parser.add_argument("--tolerance", type=float, default=0.04, help="simplification in degrees (~4 km)")
    main(parser.parse_args().tolerance)
