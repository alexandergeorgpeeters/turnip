"""Land-border connectivity graph, ported from Ecobalyse's
data/common/distances/compute_distances.py (build_road_components /
is_road_connected), adapted to run over our resolved country list instead of
countryinfo's all_countries().
"""

from transport import config


def build_road_components(countries):
    """Return {alpha3_code: component_id} of land-connected country components.

    Built from each country's `borders` (alpha-3 list), plus the curated
    CONNECTIVITY_ADD_EDGES / CONNECTIVITY_CUT_EDGES overrides. Two countries
    are road-connected iff they share a component id; a country with no land
    link (island, or skipped from the resolved list) is absent from the map.
    """
    alpha2_to_alpha3 = {c["alpha_2"]: c["alpha_3"] for c in countries}

    adjacency = {}

    def add_edge(a3_from, a3_to):
        adjacency.setdefault(a3_from, set()).add(a3_to)
        adjacency.setdefault(a3_to, set()).add(a3_from)

    def cut_edge(a3_from, a3_to):
        if a3_from in adjacency:
            adjacency[a3_from].discard(a3_to)
        if a3_to in adjacency:
            adjacency[a3_to].discard(a3_from)

    for country in countries:
        for neighbor_a3 in country["borders"]:
            add_edge(country["alpha_3"], neighbor_a3)

    for code_from, code_to in config.CONNECTIVITY_ADD_EDGES:
        if code_from in alpha2_to_alpha3 and code_to in alpha2_to_alpha3:
            add_edge(alpha2_to_alpha3[code_from], alpha2_to_alpha3[code_to])

    for code_from, code_to in config.CONNECTIVITY_CUT_EDGES:
        if code_from in alpha2_to_alpha3 and code_to in alpha2_to_alpha3:
            cut_edge(alpha2_to_alpha3[code_from], alpha2_to_alpha3[code_to])

    component_of = {}
    next_component_id = 0
    for seed_country in list(adjacency):
        if seed_country in component_of:
            continue
        next_component_id += 1
        countries_to_visit = [seed_country]
        while countries_to_visit:
            country = countries_to_visit.pop()
            if country in component_of:
                continue
            component_of[country] = next_component_id
            countries_to_visit.extend(adjacency.get(country, set()) - component_of.keys())
    return component_of


def attach_component_ids(countries, component_of):
    """Return a new list of country dicts with a `component_id` field added
    (None if the country has no land link in the graph, e.g. an island)."""
    return [
        {**country, "component_id": component_of.get(country["alpha_3"])}
        for country in countries
    ]


def is_road_connected(country_a, country_b):
    """Countries need `component_id` attached (see attach_component_ids)."""
    return (
        country_a["component_id"] is not None
        and country_a["component_id"] == country_b["component_id"]
    )
