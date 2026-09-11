from transport import road_graph


def make_country(alpha_2, alpha_3, borders):
    return {"alpha_2": alpha_2, "alpha_3": alpha_3, "name": alpha_2, "borders": borders}


def test_land_connected_countries_share_component():
    countries = [
        make_country("FR", "FRA", ["DEU"]),
        make_country("DE", "DEU", ["FRA"]),
    ]
    component_of = road_graph.build_road_components(countries)
    countries = road_graph.attach_component_ids(countries, component_of)
    fr, de = countries
    assert road_graph.is_road_connected(fr, de)


def test_islands_with_no_borders_are_not_connected():
    countries = [
        make_country("JP", "JPN", []),
        make_country("GB", "GBR", []),
    ]
    component_of = road_graph.build_road_components(countries)
    countries = road_graph.attach_component_ids(countries, component_of)
    jp, gb = countries
    # Both have component_id None - must NOT be treated as "connected" just
    # because None == None; is_road_connected must check membership first.
    assert not road_graph.is_road_connected(jp, gb)


def test_manual_cut_edge_removes_connectivity():
    countries = [
        make_country("PA", "PAN", ["COL"]),
        make_country("CO", "COL", ["PAN"]),
    ]
    component_of = road_graph.build_road_components(countries)
    countries = road_graph.attach_component_ids(countries, component_of)
    pa, co = countries
    # PA-CO (Darien Gap) is a curated cut edge in config.CONNECTIVITY_CUT_EDGES.
    assert not road_graph.is_road_connected(pa, co)


def test_manual_add_edge_creates_connectivity():
    countries = [
        make_country("ES", "ESP", []),
        make_country("MA", "MAR", []),
    ]
    component_of = road_graph.build_road_components(countries)
    countries = road_graph.attach_component_ids(countries, component_of)
    es, ma = countries
    # ES-MA (Gibraltar ferry) is a curated add edge in config.CONNECTIVITY_ADD_EDGES.
    assert road_graph.is_road_connected(es, ma)


def test_transitive_connectivity_across_multiple_borders():
    countries = [
        make_country("A", "AAA", ["BBB"]),
        make_country("B", "BBB", ["AAA", "CCC"]),
        make_country("C", "CCC", ["BBB"]),
    ]
    component_of = road_graph.build_road_components(countries)
    countries = road_graph.attach_component_ids(countries, component_of)
    a, b, c = countries
    assert road_graph.is_road_connected(a, c)
