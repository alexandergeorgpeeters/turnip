"""Where the journey stage's downloadable inputs come from (docs/guides/setup.md), and
which of them are still missing. Used by scripts/fetch_data.py and the webapp launcher.

Only what BUILDING the routing graph needs. The role-point rasters (CROPGRIDS, GHS) are
not listed: the committed country_role_points.csv makes them unnecessary to run anything
but the raster regeneration.
"""
from dataclasses import dataclass

from transport import config


@dataclass(frozen=True)
class Source:
    name: str
    url: str
    path: object  # pathlib.Path the download is written to
    size_mb: int  # rough size, shown before downloading
    licence: str
    homepage: str
    also_satisfied_by: tuple = ()  # files that make the download unnecessary (a later cache of it)

    def present(self):
        return self.path.exists() or any(p.exists() for p in self.also_satisfied_by)


def _navigable_geojsons():
    return tuple(config.EXTRACTED_DIR.glob("hydrorivers_navigable*.geojson")) if config.EXTRACTED_DIR.exists() else ()


def journey_inputs():
    return (
        Source(
            "World Port Index", "https://raw.githubusercontent.com/tayljordan/ports/main/ports.json",
            config.WORLD_PORT_INDEX_JSON, 4, "NGA Publication 150 (US government work), MIT-licensed JSON mirror",
            "https://github.com/tayljordan/ports",
        ),
        Source(
            "OurAirports", "https://davidmegginson.github.io/ourairports-data/airports.csv",
            config.OURAIRPORTS_CSV, 13, "public domain", "https://ourairports.com/data/",
        ),
        Source(
            "UN/LOCODE", "https://raw.githubusercontent.com/datasets/un-locode/master/data/code-list.csv",
            config.UNLOCODE_CSV, 8, "PDDL (public domain)", "https://github.com/datasets/un-locode",
        ),
        Source(
            "HydroRIVERS v1.0", "https://data.hydrosheds.org/file/HydroRIVERS/HydroRIVERS_v10_shp.zip",
            config.HYDRORIVERS_ZIP, 545, "HydroSHEDS licence (free use with attribution)", "https://www.hydrosheds.org/products/hydrorivers",
            also_satisfied_by=(config.HYDRORIVERS_SHP, *_navigable_geojsons()),
        ),
    )


def missing_inputs():
    return [s for s in journey_inputs() if not s.present()]
