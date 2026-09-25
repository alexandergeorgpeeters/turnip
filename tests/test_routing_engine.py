import numpy as np
import pytest
from scgraph.geograph import GeoGraph

from transport import config, journey, routing_engine


def _every_edge_kind():
    """road 0-2, rail 3-4, connectors 5 (sea_port) and 6 (hub), air 7-9, plus one
    connector<->connector edge: one edge of every kind scale_combined_graph prices."""
    nodes = [[0.0, i * 0.5] for i in range(10)]
    graph = [
        {1: 50.0},                      # 0 road
        {0: 50.0, 2: 70.0, 5: 4.0},     # 1 road; approach to connector 5
        {1: 70.0},                      # 2 road
        {4: 120.0},                     # 3 rail
        {3: 120.0, 5: 6.0},             # 4 rail; approach to connector 5
        {1: 4.0, 4: 6.0, 6: 0.0},       # 5 connector (sea_port): approach x2, transfer edge to 6
        {5: 0.0, 8: 9.0},               # 6 connector (hub): approach to air 8
        {8: 600.0},                     # 7 air
        {7: 600.0, 9: 900.0, 6: 9.0},   # 8 air
        {8: 900.0},                     # 9 air
    ]
    ranges = [
        journey.ModeRange(0, 3, "road"), journey.ModeRange(3, 5, "rail"),
        journey.ModeRange(5, 7, "connector"), journey.ModeRange(7, 10, "air"),
    ]
    hub_types = [journey.HubTypeRange(5, 6, "sea_port"), journey.HubTypeRange(6, 7, "hub")]
    return GeoGraph(graph=graph, nodes=nodes), ranges, hub_types


@pytest.mark.parametrize("class_name", sorted(config.PRODUCT_CLASSES))
def test_fast_weights_equal_the_scgraph_scaled_weights_edge_by_edge(class_name):
    combined_km, ranges, hub_types = _every_edge_kind()
    bundle = config.PRODUCT_CLASSES[class_name]
    fast = routing_engine.FastGraph(combined_km, ranges, hub_types)
    weights = fast.weights(bundle)
    scaled = journey.scale_combined_graph(combined_km, ranges, bundle, hub_types).graph_object.graph
    for u in range(fast.n):
        row = slice(fast.indptr[u], fast.indptr[u + 1])
        assert {int(v): w for v, w in zip(fast.indices[row], weights[row])} == pytest.approx(scaled[u])


def test_only_air_to_air_edges_are_flights():
    combined_km, ranges, hub_types = _every_edge_kind()
    fast = routing_engine.FastGraph(combined_km, ranges, hub_types)
    src = np.repeat(np.arange(fast.n), np.diff(fast.indptr))
    flights = sorted({(int(u), int(v)) for u, v in zip(src[fast.is_flight], fast.indices[fast.is_flight])})
    assert flights == [(7, 8), (8, 7), (8, 9), (9, 8)]  # not (8, 6): the approach edge into a connector


def test_path_edges_report_real_km_and_transfer_edges():
    combined_km, ranges, hub_types = _every_edge_kind()
    fast = routing_engine.FastGraph(combined_km, ranges, hub_types)
    priced = routing_engine.PricedGraph(fast, config.PRODUCT_CLASSES["normal_ambient"])
    path, _cost = priced.path_and_cost(0, 9)
    assert path == [0, 1, 5, 6, 8, 9]
    assert priced.edges(path) == [("road", 50.0), ("road", 4.0), ("transfer", 0.0), ("air", 9.0), ("air", 900.0)]


def test_unreachable_destination_is_none_and_disconnected_pair_is_undecidable():
    combined_km, ranges, hub_types = _every_edge_kind()
    combined_km.graph_object.graph[8] = {7: 600.0, 9: 900.0}  # cut the air network off from connector 6
    combined_km.graph_object.graph[6] = {5: 0.0}
    fast = routing_engine.FastGraph(combined_km, ranges, hub_types)
    priced = routing_engine.PricedGraph(fast, config.PRODUCT_CLASSES["normal_ambient"])
    assert priced.path_and_cost(0, 9) is None
    run = routing_engine.journey_fn(priced, journey.compute_components(combined_km.graph_object.graph))
    assert run(0, 9)["undecidable_reason"] == "no_path"


def test_tree_memory_evicts_the_oldest_origin():
    combined_km, ranges, hub_types = _every_edge_kind()
    fast = routing_engine.FastGraph(combined_km, ranges, hub_types)
    priced = routing_engine.PricedGraph(fast, config.PRODUCT_CLASSES["normal_ambient"], tree_memory=2)
    for origin in (0, 1, 2):
        priced.tree(origin)
    assert list(priced._trees) == [1, 2]
