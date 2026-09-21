"""Load World Port Index ports for the unified journey graph (see
network_graph.py). Unlike the earlier (superseded) curated-port-per-country
plan, no per-country selection happens here - every Major/Minor/Small port
is a candidate hub node, and the graph search discovers which one is
actually cheapest for a given route.

ALLOWED_PORT_SIZES includes "Small" (not just "Major"/"Minor") since
otherwise a real gap exists: only 107 of 246 countries have any Major/Minor
port at all (e.g. Guatemala has zero - its 5 real named ports are all rated
Small/Very Small/unrated), forcing those countries' sea-bound routes to road
overland to a neighboring country's port instead. Including Small brings
port coverage to 190 countries. Very Small/unrated ports are deliberately
still excluded - a higher chance of non-cargo or unreliable entries at that
tier. See ROADMAP.md.

Source: NGA Publication 150, World Port Index, 2019 edition, via a GitHub
mirror (data/external/world_port_index.json) - the official NGA site and
HDX were both script-hostile when this was fetched.
"""

import json

import geopy.distance
import pycountry

from transport import config

ALLOWED_PORT_SIZES = {"Major", "Minor", "Small"}

# country strings in the source data that don't match a pycountry name
# directly or via search_fuzzy - confirmed against the actual downloaded
# file for every country string with a Major/Minor/Small-rated port (the
# set ALLOWED_PORT_SIZES actually includes). alpha_2 resolution here is
# diagnostics-only (load_ports' docstring) - an unresolved name doesn't
# drop the port from the graph, just its alpha_2 field - but worth keeping
# accurate/complete regardless.
COUNTRY_NAME_ALIASES = {
    "Turkey": "TR",  # pycountry's official name is now "Türkiye"
    "Macau": "MO",
    "Democratic Republic of the Congo": "CD",  # pycountry: "Congo, The Democratic Republic of the"
    "U.S. Virgin Islands": "VI",  # pycountry: "Virgin Islands, U.S."
}

# Countries "Netherlands Antilles" (dissolved 2010) ports get reassigned to,
# by nearest centroid - handled generically below, not hardcoded per-port.
NETHERLANDS_ANTILLES_SUCCESSORS = ["AW", "CW", "SX", "BQ"]


def _country_name_to_alpha2(name, our_countries_by_name, our_countries_by_lower_name):
    if name in our_countries_by_name:
        return our_countries_by_name[name]
    if name.lower() in our_countries_by_lower_name:
        return our_countries_by_lower_name[name.lower()]
    if name in COUNTRY_NAME_ALIASES:
        return COUNTRY_NAME_ALIASES[name]
    try:
        result = pycountry.countries.search_fuzzy(name)
        return result[0].alpha_2
    except LookupError:
        return None


def _nearest_country(lat, lon, candidate_alpha2, countries_by_alpha2):
    best_code, best_dist = None, float("inf")
    for code in candidate_alpha2:
        country = countries_by_alpha2.get(code)
        if country is None:
            continue
        dist = geopy.distance.distance((lat, lon), (country["lat"], country["lon"])).km
        if dist < best_dist:
            best_dist, best_code = dist, code
    return best_code


def load_ports(
    path=config.WORLD_PORT_INDEX_JSON,
    allowed_sizes=ALLOWED_PORT_SIZES,
    countries=None,
):
    """Return a list of {port_id, name, alpha_2, lat, lon, port_size} for
    every port whose port_size is in allowed_sizes. alpha_2 is best-effort
    (None if the source country string can't be reconciled to our country
    list at all) - not used by the graph merge itself (which only needs
    lat/lon), kept for diagnostics/spot-checking.

    `countries`: list of prepared country dicts (alpha_2, lat, lon) as
    produced by country_list.load_countries - required to resolve
    "Netherlands Antilles" entries by nearest centroid. Loaded fresh if not
    provided.
    """
    if countries is None:
        from transport import country_list

        countries = country_list.load_countries()
    countries_by_alpha2 = {c["alpha_2"]: c for c in countries}
    our_countries_by_name = {c.get("name", ""): c["alpha_2"] for c in countries if c.get("name")}
    our_countries_by_lower_name = {n.lower(): a2 for n, a2 in our_countries_by_name.items()}

    with open(path, encoding="utf-8") as f:
        data = json.load(f)

    ports = []
    for rec in data["ports"]:
        if rec.get("port_size") not in allowed_sizes:
            continue

        country_name = rec.get("country")
        if country_name == "Netherlands Antilles":
            alpha_2 = _nearest_country(
                rec["latitude"], rec["longitude"], NETHERLANDS_ANTILLES_SUCCESSORS, countries_by_alpha2
            )
        elif country_name == "Unassigned":
            alpha_2 = None
        else:
            alpha_2 = _country_name_to_alpha2(country_name, our_countries_by_name, our_countries_by_lower_name)

        ports.append(
            {
                "port_id": rec.get("wpi_port_id"),
                "name": rec.get("wpi_port_name") or rec.get("point_of_interest"),
                "alpha_2": alpha_2,
                "lat": rec["latitude"],
                "lon": rec["longitude"],
                "port_size": rec["port_size"],
            }
        )
    return ports
