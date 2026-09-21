from transport import config, network_graph


def _airport(lat, lon, role=None):
    a = {"lat": lat, "lon": lon}
    if role:
        a["role"] = role
    return a


def _edges(geograph):
    return sum(len(d) for d in geograph.graph_object.unreduced_graph)


def test_hubs_form_a_complete_graph_and_spokes_link_only_to_nearest_hubs():
    airports = [
        _airport(0.0, 0.0, "hub"),
        _airport(0.0, 10.0, "hub"),
        _airport(0.0, 20.0, "hub"),
        _airport(0.0, 30.0, "hub"),
        _airport(0.5, 1.0, "spoke"),  # nearest hubs: 0, 1, 2
    ]
    graph = network_graph.build_air_geograph(airports, spoke_links=3).graph_object.unreduced_graph

    for hub in range(4):  # complete among hubs (+ possibly a spoke link)
        assert {j for j in graph[hub] if j < 4} == set(range(4)) - {hub}
    assert set(graph[4]) == {0, 1, 2}  # spoke: exactly its 3 nearest hubs, not hub 3
    assert 4 in graph[0] and 4 in graph[1] and 4 in graph[2] and 4 not in graph[3]  # symmetric
    assert graph[4][0] == graph[0][4]


def test_no_spoke_to_spoke_edges():
    airports = [_airport(0, 0, "hub"), _airport(0, 5, "hub"), _airport(1, 1, "spoke"), _airport(1, 2, "spoke")]
    graph = network_graph.build_air_geograph(airports, spoke_links=2).graph_object.unreduced_graph
    assert 3 not in graph[2] and 2 not in graph[3]


def test_edge_count_grows_linearly_with_spokes_not_quadratically():
    hubs = [_airport(0.0, float(i), "hub") for i in range(20)]
    spokes = [_airport(1.0, float(i) + 0.5, "spoke") for i in range(200)]
    edges = _edges(network_graph.build_air_geograph(hubs + spokes, spoke_links=3))
    # hubs complete: 20*19 directed; each spoke: 3 out + 3 in
    assert edges == 20 * 19 + 200 * 3 * 2


def test_airports_without_a_role_default_to_hubs_and_weights_use_air_circuity():
    graph = network_graph.build_air_geograph([_airport(0.0, 0.0), _airport(0.0, 1.0)]).graph_object.unreduced_graph
    expected = 111.19 * config.AIR_CIRCUITY_FACTOR  # 1 degree of longitude at the equator, km
    assert abs(graph[0][1] - expected) < 0.5
    assert graph[0][1] == graph[1][0]
