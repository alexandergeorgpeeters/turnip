from scgraph.geograph import GeoGraph

from transport import config, rail_graph


def _tiny_geograph():
    """Two nodes ~111km apart (1 degree of latitude), nothing else."""
    nodes = [[0.0, 0.0], [1.0, 0.0]]
    graph = [{1: 111.0}, {0: 111.0}]
    return GeoGraph(graph=graph, nodes=nodes)


class _RaisingGeograph:
    def get_shortest_path(self, **kwargs):
        raise RuntimeError("boom")


def test_connected_points_return_plausible_km():
    geograph = _tiny_geograph()
    km, error = rail_graph.rail_distance_km_coords(0.001, 0.001, 0.999, 0.001, geograph=geograph)
    assert error is None
    assert 100 < km < 120


def test_point_beyond_max_snap_km_returns_none(monkeypatch):
    monkeypatch.setattr(config, "RAIL_MAX_SNAP_KM", 1)  # 1km, far stricter than the real default
    geograph = _tiny_geograph()
    # 5 degrees away from any node (~555km) - way past a 1km snap threshold
    km, error = rail_graph.rail_distance_km_coords(0.0, 5.0, 1.0, 5.0, geograph=geograph)
    assert km is None
    assert error is None  # routine unreachable, not a failure


def test_cut_edge_forces_none_even_when_otherwise_routable(monkeypatch):
    monkeypatch.setattr(config, "RAIL_CUT_EDGES", [("AA", "BB")])
    geograph = _tiny_geograph()
    country_a = {"alpha_2": "AA", "lat": 0.001, "lon": 0.001}
    country_b = {"alpha_2": "BB", "lat": 0.999, "lon": 0.001}
    km, error = rail_graph.rail_distance_km(country_a, country_b, geograph=geograph)
    assert km is None
    assert error is None


def test_cut_edge_is_order_independent(monkeypatch):
    monkeypatch.setattr(config, "RAIL_CUT_EDGES", [("BB", "AA")])
    geograph = _tiny_geograph()
    country_a = {"alpha_2": "AA", "lat": 0.001, "lon": 0.001}
    country_b = {"alpha_2": "BB", "lat": 0.999, "lon": 0.001}
    km, error = rail_graph.rail_distance_km(country_a, country_b, geograph=geograph)
    assert km is None


def test_unrelated_cut_edge_does_not_affect_pair(monkeypatch):
    monkeypatch.setattr(config, "RAIL_CUT_EDGES", [("XX", "YY")])
    geograph = _tiny_geograph()
    country_a = {"alpha_2": "AA", "lat": 0.001, "lon": 0.001}
    country_b = {"alpha_2": "BB", "lat": 0.999, "lon": 0.001}
    km, error = rail_graph.rail_distance_km(country_a, country_b, geograph=geograph)
    assert km is not None
    assert error is None


def test_internal_failure_is_caught_and_reported():
    km, error = rail_graph.rail_distance_km_coords(0, 0, 1, 1, geograph=_RaisingGeograph())
    assert km is None
    assert error == "RuntimeError: boom"
