"""Load OurAirports airports for the unified journey graph's synthetic air
network (see network_graph.py).

Air is hub-and-spoke. Large airports are the HUBS (role "hub"): a complete
graph over ~1,173 of them (~1.37M edges). Medium airports are added
SELECTIVELY as SPOKES (role "spoke"): only where no large airport is within
config.AIRPORT_SECONDARY_MIN_KM, or the airport's country has no large
airport at all (18 countries, mostly small islands/territories, have a
medium airport but no large one). Measured: ~851 of 4,107 medium airports
qualify. network_graph.build_air_geograph links each spoke to its nearest
hubs only - a complete graph over all ~5,280 airports would be ~27.9M edges
and made a single per-origin shortest-path tree take ~67s instead of ~3s.

Source: ourairports.com/data/, public domain, via the GitHub mirror
davidmegginson/ourairports-data (data/external/ourairports_airports.csv).
"""

import csv

from transport import config, geo

HUB_TYPES = {"large_airport"}
SPOKE_TYPES = {"medium_airport"}


def load_airports(
    path=config.OURAIRPORTS_CSV,
    hub_types=HUB_TYPES,
    spoke_types=SPOKE_TYPES,
    spoke_min_km=config.AIRPORT_SECONDARY_MIN_KM,
):
    """Return a list of {ident, name, alpha_2, lat, lon, role}, hubs first.
    role is "hub" (type in hub_types) or "spoke" (type in spoke_types and
    selected per the module docstring). alpha_2 is the source's iso_country
    verbatim (already ISO 3166-1 alpha-2, no reconciliation needed - unlike
    World Port Index's free-text country names); a handful of airports use
    codes not in our country list (e.g. XK/Kosovo, no assigned ISO code) -
    kept as-is, not dropped, since the graph merge only needs lat/lon."""
    hubs, candidates = [], []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["type"] not in hub_types | spoke_types:
                continue
            if not row["latitude_deg"] or not row["longitude_deg"]:
                continue
            airport = {
                "ident": row["ident"],
                "name": row["name"],
                "alpha_2": row["iso_country"] or None,
                "lat": float(row["latitude_deg"]),
                "lon": float(row["longitude_deg"]),
            }
            if row["type"] in hub_types:
                hubs.append({**airport, "role": "hub"})
            else:
                candidates.append({**airport, "role": "spoke"})

    if not candidates:
        return hubs
    hub_countries = {a["alpha_2"] for a in hubs if a["alpha_2"]}
    dist_to_hub = geo.nearest_km(
        [[a["lat"], a["lon"]] for a in candidates], [[a["lat"], a["lon"]] for a in hubs]
    )
    kept = [
        a
        for a, d in zip(candidates, dist_to_hub)
        if d > spoke_min_km or (a["alpha_2"] is not None and a["alpha_2"] not in hub_countries)
    ]
    return hubs + kept
