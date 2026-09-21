"""Load OurAirports airports for the unified journey graph's synthetic air
network (see network_graph.py). Filtered to large_airport/medium_airport -
air is modeled as a complete graph (every airport pair directly connected),
whose edge count grows quadratically with node count, so this keeps it
tractable while still covering every country that has a genuinely
significant airport.

medium_airport is included alongside large_airport since 18 countries
(mostly small islands/territories) have a medium_airport but no
large_airport at all - a smaller gap than ports (see ports.py), but the
same fix. See ROADMAP.md.

Source: ourairports.com/data/, public domain, via the GitHub mirror
davidmegginson/ourairports-data (data/external/ourairports_airports.csv).
"""

import csv

from transport import config

ALLOWED_TYPES = {"large_airport", "medium_airport"}


def load_airports(path=config.OURAIRPORTS_CSV, allowed_types=ALLOWED_TYPES):
    """Return a list of {ident, name, alpha_2, lat, lon} for every airport
    whose type is in allowed_types. alpha_2 is the source's iso_country
    verbatim (already ISO 3166-1 alpha-2, no reconciliation needed - unlike
    World Port Index's free-text country names); a handful of airports use
    codes not in our country list (e.g. XK/Kosovo, no assigned ISO code) -
    kept as-is, not dropped, since the graph merge only needs lat/lon."""
    ports = []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["type"] not in allowed_types:
                continue
            if not row["latitude_deg"] or not row["longitude_deg"]:
                continue
            ports.append(
                {
                    "ident": row["ident"],
                    "name": row["name"],
                    "alpha_2": row["iso_country"] or None,
                    "lat": float(row["latitude_deg"]),
                    "lon": float(row["longitude_deg"]),
                }
            )
    return ports
