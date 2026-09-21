"""Load World Port Index ports for the unified journey graph (see
network_graph.py). Unlike the earlier (superseded) curated-port-per-country
plan, no per-country selection happens here - every Major/Minor port is a
candidate hub node, and the graph search discovers which one is actually
cheapest for a given route.

Small ports are added SELECTIVELY (SECONDARY_PORT_SIZES): only where no
Major/Minor port is within config.PORT_SECONDARY_MIN_KM, or the port's
country has no Major/Minor port at all. Most Small ports sit next to a bigger
port and add nothing; the ones that matter are e.g. Guatemala's (its 5 real
ports are all Small or smaller, 887 km from the nearest Major/Minor port,
which made its overseas journeys road ~1,400 km to a neighbour's port).
Measured: ~290 of 977 Small ports qualify. Very Small/unrated ports stay
excluded - a higher chance of non-cargo or unreliable entries at that tier.
See ROADMAP.md.

Source: NGA Publication 150, World Port Index, 2019 edition, via a GitHub
mirror (data/external/world_port_index.json) - the official NGA site and
HDX were both script-hostile when this was fetched.
"""

import json

import geopy.distance
import pycountry

from transport import config, geo

PRIMARY_PORT_SIZES = {"Major", "Minor"}
SECONDARY_PORT_SIZES = {"Small"}

# country strings in the source data that don't match a pycountry name
# directly or via search_fuzzy - confirmed against the actual downloaded
# file for every country string with a Major/Minor/Small-rated port (the
# sizes load_ports can include). alpha_2 resolution here is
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
    primary_sizes=PRIMARY_PORT_SIZES,
    secondary_sizes=SECONDARY_PORT_SIZES,
    secondary_min_km=config.PORT_SECONDARY_MIN_KM,
    countries=None,
):
    """Return a list of {port_id, name, alpha_2, lat, lon, port_size}: every
    port whose size is in primary_sizes, plus each port in secondary_sizes
    that is farther than secondary_min_km from every primary port OR whose
    country has no primary port at all (see the module docstring). alpha_2
    is best-effort (None if the source country string can't be reconciled to
    our country list at all) - not used by the graph merge itself (which
    only needs lat/lon), kept for diagnostics/spot-checking.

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
        if rec.get("port_size") not in primary_sizes | secondary_sizes:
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

    primary = [p for p in ports if p["port_size"] in primary_sizes]
    secondary = [p for p in ports if p["port_size"] not in primary_sizes]
    if not secondary:
        return primary
    primary_countries = {p["alpha_2"] for p in primary if p["alpha_2"]}
    dist_to_primary = geo.nearest_km(
        [[p["lat"], p["lon"]] for p in secondary], [[p["lat"], p["lon"]] for p in primary]
    )
    kept = [
        p
        for p, d in zip(secondary, dist_to_primary)
        if d > secondary_min_km or (p["alpha_2"] is not None and p["alpha_2"] not in primary_countries)
    ]
    return primary + kept
