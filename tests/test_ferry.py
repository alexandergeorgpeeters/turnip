import pandas as pd
import pytest
from scgraph.geograph import GeoGraph

from transport import config, ferry, journey, routing_engine, validation

HEADER = "id,tier,sea,from_name,from_lat,from_lon,to_name,to_lat,to_lon,km,operators,note"


def _write_routes(tmp_path, rows):
    path = tmp_path / "ferry_routes.csv"
    path.write_text("\n".join([HEADER] + rows) + "\n", encoding="utf-8")
    return path


# --- the CSV loader ---


def test_load_ferry_routes_parses_rows_and_filters_by_tier(tmp_path):
    path = _write_routes(tmp_path, [
        "a-b,1,Test Sea,A,0.0,0.0,B,0.0,1.0,,Op,note",
        "b-c,2,Test Sea,B,0.0,1.0,C,0.0,2.0,150,,",
        "#c-d,1,Test Sea,C,0.0,2.0,D,0.0,3.0,,,commented out",
    ])

    both = ferry.load_ferry_routes(path, tiers=(1, 2))
    only_core = ferry.load_ferry_routes(path, tiers=(1,))

    assert [r["id"] for r in both] == ["a-b", "b-c"]
    assert [r["id"] for r in only_core] == ["a-b"]
    assert both[0]["km"] is None and both[1]["km"] == 150.0  # an empty km cell means "derive it"
    assert both[0]["tier"] == 1 and both[0]["from_lat"] == 0.0 and both[0]["operators"] == "Op"


@pytest.mark.parametrize("row, message", [
    ("a-b,3,S,A,0,0,B,0,1,,,", "tier must be 1 or 2"),
    ("a-b,x,S,A,0,0,B,0,1,,,", "tier must be an integer"),
    ("a-b,1,S,A,0,0,A,0,1,,,", "terminal to itself"),
    ("a-b,1,S,A,95,0,B,0,1,,,", "out of range"),
    ("a-b,1,S,A,0,0,B,0,1,50,,", "below the great circle"),  # 1 deg at the equator is 111 km
])
def test_load_ferry_routes_rejects_a_bad_row(tmp_path, row, message):
    with pytest.raises(ValueError, match=message):
        ferry.load_ferry_routes(_write_routes(tmp_path, [row]), tiers=(1, 2))


def test_load_ferry_routes_rejects_a_duplicate_id_and_a_missing_column(tmp_path):
    dup = _write_routes(tmp_path, ["a-b,1,S,A,0,0,B,0,1,,,", "a-b,2,S,B,0,1,C,0,2,,,"])
    with pytest.raises(ValueError, match="duplicate"):
        ferry.load_ferry_routes(dup, tiers=(1, 2))
    (tmp_path / "bad.csv").write_text("id,tier\nx,1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="lacks columns"):
        ferry.load_ferry_routes(tmp_path / "bad.csv")


def test_the_shipped_routes_csv_is_valid_and_tier_one_is_a_subset():
    everything = ferry.load_ferry_routes(tiers=(1, 2))
    core = ferry.load_ferry_routes(tiers=(1,))
    assert 0 < len(core) < len(everything)
    assert {r["id"] for r in core} < {r["id"] for r in everything}
    terminals, links = ferry.build_network(everything)  # no terminal with two coordinates
    assert len(links) <= len(everything) and len(terminals) > 2


# --- terminals and links ---


def _route(rid, a, b, km=None):
    return {"id": rid, "from_name": a[0], "from_lat": a[1], "from_lon": a[2],
            "to_name": b[0], "to_lat": b[1], "to_lon": b[2], "km": km}


def test_build_network_shares_a_terminal_between_routes_and_derives_km():
    a, b, c = ("A", 0.0, 0.0), ("B", 0.0, 1.0), ("C", 0.0, 2.0)

    terminals, links = ferry.build_network([_route("ab", a, b), _route("bc", b, c, km=300.0)], circuity=1.1)

    assert [t["name"] for t in terminals] == ["A", "B", "C"]  # B is one node for both routes
    great_circle = 111.19
    assert links[0][:2] == (0, 1) and links[0][2] == pytest.approx(great_circle * 1.1, rel=0.01)
    assert links[1] == (1, 2, 300.0)


def test_build_network_keeps_the_shorter_of_two_routes_between_the_same_terminals():
    a, b = ("A", 0.0, 0.0), ("B", 0.0, 1.0)
    _terminals, links = ferry.build_network([_route("x", a, b, km=400.0), _route("y", b, a, km=250.0)])
    assert links == [(0, 1, 250.0)]


def test_build_network_rejects_one_terminal_with_two_coordinates():
    with pytest.raises(ValueError, match="two coordinates"):
        ferry.build_network([_route("x", ("A", 0.0, 0.0), ("B", 0.0, 1.0)), _route("y", ("A", 0.0, 0.5), ("C", 0.0, 2.0))])


def test_fingerprint_follows_the_csv_the_tiers_and_the_constants(tmp_path):
    path = _write_routes(tmp_path, ["a-b,1,S,A,0,0,B,0,1,,,"])
    before = ferry.fingerprint(path, tiers=(1, 2))
    assert before == ferry.fingerprint(path, tiers=(2, 1))  # tier order does not matter
    assert before != ferry.fingerprint(path, tiers=(1,))
    assert before != ferry.fingerprint(path, tiers=(1, 2), circuity=1.2)
    assert before != ferry.fingerprint(path, tiers=(1, 2), max_road_km=10)
    assert before != ferry.fingerprint(path, tiers=(1, 2), min_road_nodes=999)
    assert before != ferry.fingerprint(path, tiers=(1, 2), sea_snap_km=10)
    assert before != ferry.fingerprint(path, tiers=(1, 2), sea_detour=1.5)
    path.write_text(path.read_text(encoding="utf-8") + "b-c,2,S,B,0,1,C,0,2,,,\n", encoding="utf-8")
    assert before != ferry.fingerprint(path, tiers=(1, 2))


# --- the ferry in the combined graph ---

COAST_A, COAST_B = (0.0, 0.0), (0.0, 1.0)  # two road networks 111 km apart across the water


def _two_coasts():
    """Road A = nodes 0-1 (lon 0 .. 0.05), road B = nodes 2-3 (lon 1.0 .. 1.05), and a sea node 4
    that keeps both in ONE component (the real graph joins them through the sea, so the main-network
    filter of add_ferry_network keeps both coasts) at a distance too big to ever be the cheap way over."""
    nodes = [[0.0, 0.0], [0.0, 0.05], [0.0, 1.0], [0.0, 1.05], [0.0, 0.5]]
    graph = [{1: 5.5}, {0: 5.5, 4: 1e6}, {3: 5.5, 4: 1e6}, {2: 5.5}, {1: 1e6, 2: 1e6}]
    ranges = [journey.ModeRange(0, 4, "road"), journey.ModeRange(4, 5, "sea")]
    return GeoGraph(graph=graph, nodes=nodes), ranges


def _ferry_graph(km=110.0, sea_routes=None):
    combined, ranges = _two_coasts()
    terminals = [{"name": "A", "lat": 0.0, "lon": 0.05}, {"name": "B", "lat": 0.0, "lon": 1.0}]
    graph = journey.add_ferry_network(combined, ranges, terminals, [(0, 1, km)], min_road_nodes=2, sea_routes=sea_routes)
    return graph, ranges, journey._compute_hub_type_ranges(ranges, n_port_coords=0)


# a sea path that bows north of the straight chord: terminal A -> two waypoints -> terminal B
_BOWED = {(0, 1): {"waypoints": [[0.5, 0.3], [0.5, 0.7]], "edge_km": [60.0, 40.0, 40.0]}}


_FACTORS = {
    "road": 1.0, "rail": 1.0, "sea": 1.0, "air": 1.0, "waterway": 1.0, "ferry": 2.0,
    # a full ferry_terminal fee of 40 per terminal, against a 2,000 port hold that must never be charged
    "half_transfer_cost": {"sea_port": 1000.0, "hub": 0.0, "ferry_terminal": 20.0},
}


def test_add_ferry_network_appends_a_connector_and_a_ferry_range_typed_as_ferry_terminals():
    graph, ranges, hub_types = _ferry_graph()

    assert [(r.mode, r.end - r.start) for r in ranges[-2:]] == [("connector", 2), ("ferry", 2)]
    assert len(graph.nodes) == 5 + 4
    assert [(h.hub_type, h.end - h.start) for h in hub_types] == [("ferry_terminal", 2)]
    conn_a, conn_b, ferry_a, ferry_b = 5, 6, 7, 8
    g = graph.graph_object.graph
    assert g[ferry_a][ferry_b] == g[ferry_b][ferry_a] == 110.0  # the sailing, both ways
    assert set(g[conn_a]) == {ferry_a, 1} and set(g[conn_b]) == {ferry_b, 2}  # terminal A on road node 1, B on road node 2


def test_a_crossing_pays_one_ferry_terminal_fee_per_terminal_and_never_the_port_hold():
    graph, ranges, hub_types = _ferry_graph(km=110.0)
    scaled = journey.scale_combined_graph(graph, ranges, _FACTORS, hub_types)
    component_of = journey.compute_components(scaled.graph_object.graph)

    result = journey.journey_for_pair(scaled, ranges, component_of, 0.0, 0.0, 0.0, 1.05, _FACTORS, hub_types)

    assert result["undecidable_reason"] is None
    assert result["mode_sequence"] == "road,ferry,road"
    assert result["ferry_km"] == pytest.approx(110.0, abs=0.2)
    real_km_cost = result["road_km"] * 1.0 + result["ferry_km"] * 2.0
    assert result["total_cost_eur_per_tonne"] - real_km_cost == pytest.approx(2 * 40.0, abs=0.5)  # two terminals, 40 each


def test_a_ferry_ends_a_road_run_so_the_free_rest_hours_restart_after_it():
    edges = [("road", 700.0), ("ferry", 300.0), ("road", 700.0)]
    assert journey.road_runs(edges) == [700.0, 700.0]


def test_terminal_far_from_any_road_is_dropped_with_its_links_and_a_warning():
    combined, ranges = _two_coasts()
    terminals = [{"name": "A", "lat": 0.0, "lon": 0.05}, {"name": "Sea", "lat": 0.0, "lon": 0.5}]  # 55 km from a road node

    with pytest.warns(UserWarning, match="Sea"):
        graph = journey.add_ferry_network(combined, ranges, terminals, [(0, 1, 60.0)], max_road_km=25, min_road_nodes=2)

    assert len(graph.nodes) == 5 + 2  # one connector and one ferry node, for A only
    assert [(r.mode, r.end - r.start) for r in ranges[-2:]] == [("connector", 1), ("ferry", 1)]
    assert graph.graph_object.graph[6] == {5: 0.001}  # no link to the dropped terminal


def _road_with_a_stub():
    """Road A = nodes 0-3 (a real network, 4 nodes), a 2-node stub at lon 0.30 and a sea node 6.
    Built fresh per call: add_ferry_network extends the graph, nodes and mode_ranges it is given."""
    nodes = [[0.0, 0.0], [0.0, 0.05], [0.0, 0.10], [0.0, 0.15], [0.0, 0.30], [0.0, 0.301], [0.0, 0.5]]
    graph = [{1: 5.5}, {0: 5.5, 2: 5.5}, {1: 5.5, 3: 5.5}, {2: 5.5, 6: 1e6}, {5: 0.1, 6: 1e6}, {4: 0.1}, {3: 1e6, 4: 1e6}]
    ranges = [journey.ModeRange(0, 6, "road"), journey.ModeRange(6, 7, "sea")]
    return GeoGraph(graph=graph, nodes=nodes), ranges


def test_a_terminal_joins_a_real_road_network_not_the_port_stub_beside_it():
    """The Tunis bug: the nearest road node of a port is often a 2-4 node stub whose only way to the
    highways is through a port hub (a 96 h hold). The terminal sits ON the 2-node stub (node 4)
    and must join the 4-node road A (node 3, 16.7 km away) once stubs are excluded."""
    terminals = [{"name": "Stubby", "lat": 0.0, "lon": 0.30}]
    connector, ferry_node = 7, 8

    combined, ranges = _road_with_a_stub()
    with_rule = journey.add_ferry_network(combined, ranges, terminals, [], max_road_km=25, min_road_nodes=3)
    assert set(with_rule.graph_object.graph[connector]) == {ferry_node, 3}

    combined, ranges = _road_with_a_stub()
    without_rule = journey.add_ferry_network(combined, ranges, terminals, [], max_road_km=25, min_road_nodes=1)
    assert set(without_rule.graph_object.graph[connector]) == {ferry_node, 4}  # with no size rule it joins the stub


def test_no_terminals_leaves_the_graph_and_ranges_alone():
    combined, ranges = _two_coasts()
    assert journey.add_ferry_network(combined, ranges, [], []) is combined
    assert len(ranges) == 2


def test_a_sea_routed_link_becomes_a_chain_of_ferry_nodes_priced_as_ferry():
    graph, ranges, hub_types = _ferry_graph(sea_routes=_BOWED)

    assert len(graph.nodes) == 5 + 4 + 2  # connectors, terminals, then the two waypoints
    assert [(r.mode, r.end - r.start) for r in ranges[-2:]] == [("connector", 2), ("ferry", 4)]
    g = graph.graph_object.graph
    ferry_a, ferry_b, way_1, way_2 = 7, 8, 9, 10
    assert ferry_b not in g[ferry_a]  # no chord any more
    assert g[ferry_a][way_1] == g[way_1][ferry_a] == 60.0
    assert g[way_1][way_2] == 40.0 and g[way_2][ferry_b] == g[ferry_b][way_2] == 40.0
    assert graph.nodes[way_1] == [0.5, 0.3]

    scaled = journey.scale_combined_graph(graph, ranges, _FACTORS, hub_types)
    result = journey.journey_for_pair(
        scaled, ranges, journey.compute_components(scaled.graph_object.graph), 0.0, 0.0, 0.0, 1.05, _FACTORS, hub_types
    )
    assert result["mode_sequence"] == "road,ferry,road"
    assert result["ferry_km"] == pytest.approx(140.0, abs=0.2)  # the sea path, not the 110 km chord
    assert result["sea_km"] == 0  # the waypoints are ferry nodes: never the sea rate or the port hold


def test_a_sea_route_chain_runs_from_the_lower_terminal_index_to_the_higher():
    """links are (i, j) with i < j and edge_km lists the legs from terminal i to terminal j."""
    combined, ranges = _two_coasts()
    terminals = [{"name": "A", "lat": 0.0, "lon": 0.05}, {"name": "B", "lat": 0.0, "lon": 1.0}]
    routes = {(0, 1): {"waypoints": [[0.5, 0.3]], "edge_km": [10.0, 20.0]}}
    graph = journey.add_ferry_network(combined, ranges, terminals, [(0, 1, 110.0)], min_road_nodes=2, sea_routes=routes)
    g = graph.graph_object.graph
    assert g[7][9] == 10.0 and g[9][8] == 20.0  # terminal A (7) -> waypoint (9) -> terminal B (8)


# --- sailing over the sea network ---


def _sea_with_a_peninsula():
    """Three sea nodes forming a bay: s0 (0, 0) and s2 (0, 1) are only joined through s1 (1, 0.5)
    to the north, as a headland blocks the direct way. s3 is an unconnected pond."""
    nodes = [[0.0, 0.0], [1.0, 0.5], [0.0, 1.0], [5.0, 5.0]]
    d01 = ferry._great_circle_km(0.0, 0.0, 1.0, 0.5)
    graph = [{1: d01}, {0: d01, 2: d01}, {1: d01}, {}]
    return graph, nodes, d01


def test_a_link_follows_the_sea_path_round_the_headland_not_the_chord():
    graph, nodes, d01 = _sea_with_a_peninsula()
    terminals = [{"name": "A", "lat": 0.0, "lon": 0.0}, {"name": "B", "lat": 0.0, "lon": 1.0}]

    routes, problems = ferry.route_links_over_sea(terminals, [(0, 1, 111.0)], graph, nodes)

    assert problems == []
    route = routes[(0, 1)]
    assert route["waypoints"] == [[0.0, 0.0], [1.0, 0.5], [0.0, 1.0]]
    assert sum(route["edge_km"]) == pytest.approx(2 * d01, rel=1e-6)  # both terminals sit on a sea node
    assert sum(route["edge_km"]) > 111.0


def test_a_terminal_off_the_sea_network_adds_its_snap_leg_and_a_far_one_is_reported():
    graph, nodes, d01 = _sea_with_a_peninsula()
    terminals = [{"name": "A", "lat": 0.0, "lon": 0.1}, {"name": "B", "lat": 0.0, "lon": 1.0}]  # A: 11 km from s0
    near, _ = ferry.route_links_over_sea(terminals, [(0, 1, 111.0)], graph, nodes, max_detour=5)
    snap_km = ferry._great_circle_km(0.0, 0.1, 0.0, 0.0)
    assert near[(0, 1)]["edge_km"][0] == pytest.approx(snap_km * config.CONNECTOR_CIRCUITY)

    far, problems = ferry.route_links_over_sea(terminals, [(0, 1, 111.0)], graph, nodes, max_snap_km=5)
    assert far == {} and "km from the sea network" in problems[0] and "A - B" in problems[0]


def test_an_unreachable_or_absurd_sea_path_is_reported_and_left_to_the_straight_edge():
    graph, nodes, _ = _sea_with_a_peninsula()
    pond = [{"name": "A", "lat": 0.0, "lon": 0.0}, {"name": "Pond", "lat": 5.0, "lon": 5.0}]
    routes, problems = ferry.route_links_over_sea(pond, [(0, 1, 800.0)], graph, nodes)
    # the pond node has no edges, so it is not a usable sea node: the terminal snaps to the bay, 700+ km away
    assert routes == {} and problems

    terminals = [{"name": "A", "lat": 0.0, "lon": 0.0}, {"name": "B", "lat": 0.0, "lon": 1.0}]
    routes, problems = ferry.route_links_over_sea(terminals, [(0, 1, 111.0)], graph, nodes, max_detour=1.1)
    assert routes == {} and "sea path" in problems[0]


@pytest.mark.parametrize("class_name", sorted(config.PRODUCT_CLASSES))
@pytest.mark.parametrize("routed", [False, True])
def test_fast_engine_prices_the_ferry_edges_like_scgraph(class_name, routed):
    graph, ranges, hub_types = _ferry_graph(sea_routes=_BOWED if routed else None)
    bundle = config.PRODUCT_CLASSES[class_name]
    fast = routing_engine.FastGraph(graph, ranges, hub_types)
    weights = fast.weights(bundle)
    scaled = journey.scale_combined_graph(graph, ranges, bundle, hub_types).graph_object.graph
    for u in range(fast.n):
        row = slice(fast.indptr[u], fast.indptr[u + 1])
        assert {int(v): w for v, w in zip(fast.indices[row], weights[row])} == pytest.approx(scaled[u])


def test_a_ferry_hub_stop_is_charged_ferry_terminal_hours():
    bundle = config.PRODUCT_CLASSES["medium_ambient"]
    assert bundle["half_transfer_cost"]["ferry_terminal"] == pytest.approx(
        config.TRANSFER_TIME_HOURS["ferry_terminal"] * config.URGENCY_VOT_EUR_PER_TONNE_HOUR["medium"] / 2
    )


# --- validation: Comext reports a Ro-Ro lorry as road or as sea ---


def test_ferry_km_count_as_road_and_a_substantial_crossing_is_a_ferry_route():
    assert validation.arrival_mode({"road": 100, "ferry": 500}) == "ferry"  # ferry over 25% of the trip
    assert validation.arrival_mode({"ferry": 300}) == "ferry"
    assert validation.arrival_mode({"road": 100, "rail": 250, "ferry": 200}) == "ferry"  # 300 road km against 250 rail
    assert validation.arrival_mode({"road": 100, "rail": 200, "ferry": 50}) == "rail"
    assert validation.arrival_mode({"road": 100, "ferry": 500, "sea": 1}) == "sea"  # any sea leg still wins
    assert validation.arrival_mode({"road": 100, "ferry": 500, "air": 900}) == "air"


def test_a_small_ferry_hop_on_a_long_overland_route_stays_road():
    """Algiers-Marseille (830 km) at the end of a 5,000 km truck run is a road route: crediting it
    with Comext's sea would hide the overland-instead-of-sea error."""
    assert validation.arrival_mode({"road": 5067, "ferry": 830}) == "road"
    assert validation.arrival_mode({"road": 8736, "ferry": 261}) == "road"
    assert validation.arrival_mode({"road": 750, "ferry": 250}) == "ferry"  # exactly the 25% threshold


def _lane(partner, dominant, tonnes=100.0):
    return {"partner": partner, "reporter": "XX", "product_class": "medium_ambient", "tonnes": tonnes,
            "dominant_mode": dominant,
            **{f"tonnes_{m}": (tonnes if m == dominant else 0.0) for m in ("sea", "rail", "road", "air", "waterway")}}


def _predictions(rows):
    return pd.DataFrame([{"partner": p, "reporter": "XX", "product_class": "medium_ambient", "predicted_mode": m,
                          "total_km": 1.0, "cost_eur_per_tonne": 1.0} for p, m in rows])


def test_a_ferry_prediction_agrees_with_observed_road_or_sea_but_not_rail_or_air():
    lanes = pd.DataFrame([_lane("A", "road"), _lane("B", "sea"), _lane("C", "rail"), _lane("D", "air")])
    predictions = _predictions([("A", "ferry"), ("B", "ferry"), ("C", "ferry"), ("D", "ferry")])

    merged = validation.merge_lanes(lanes, predictions)

    assert list(merged["agree"]) == [True, True, False, False]
    assert list(merged["agree_strict"]) == [True, False, False, False]  # strict: the ferry counts as road only


def test_non_ferry_predictions_are_scored_exactly_and_the_report_carries_both_scores():
    lanes = pd.DataFrame([_lane("A", "sea", 300.0), _lane("B", "road", 100.0), _lane("C", "sea", 100.0)])
    predictions = _predictions([("A", "road"), ("B", "road"), ("C", "ferry")])  # A wrong, B right, C ferry on a sea lane

    report = validation.score_lanes(lanes, predictions)

    assert report.loc["ALL", "agree_tonnes_%"] == pytest.approx(100 * 200 / 500)  # B and C
    assert report.loc["ALL", "agree_strict_tonnes_%"] == pytest.approx(100 * 100 / 500)  # only B
    assert report.loc["ALL", "pred_ferry_%"] == pytest.approx(100 * 100 / 500)
    assert report.loc["ALL", "pred_road_%"] == pytest.approx(100 * 400 / 500)
