import pytest
from scgraph.geograph import GeoGraph

from transport import config, cost_model, journey, route_service

DEFAULTS = config.DEFAULT_COST_PARAMS
SEA_HOLD = DEFAULTS.transfer_hours["sea_port"]
VOT_MEDIUM = DEFAULTS.vot_eur_per_tonne_hour["medium"]
A, B = (0.0, 0.0), (0.0, 21.0)


def _corridor():
    """road A0 - A1 = sea port = sea S0 ~~~ S1 = sea port = road B0 - B1, in real km.
    Nodes 0-3 road, 4-5 connectors (one hub each), 6-7 sea; the only route from
    A (0, 0) to B (0, 21) is road, sea, road with two hub crossings."""
    nodes = [[0.0, 0.0], [0.0, 1.0], [0.0, 20.1], [0.0, 21.0], [0.0, 1.0], [0.0, 20.0], [0.0, 1.1], [0.0, 20.0]]
    graph = [
        {1: 110.0},                  # 0 road A0
        {0: 110.0, 4: 5.0},          # 1 road A1
        {3: 100.0, 5: 5.0},          # 2 road B0
        {2: 100.0},                  # 3 road B1
        {1: 5.0, 6: 5.0},            # 4 connector A (approach edges to road and to sea)
        {2: 5.0, 7: 5.0},            # 5 connector B
        {4: 5.0, 7: 2000.0},         # 6 sea S0
        {5: 5.0, 6: 2000.0},         # 7 sea S1
    ]
    ranges = [journey.ModeRange(0, 4, "road"), journey.ModeRange(4, 6, "connector"), journey.ModeRange(6, 8, "sea")]
    hub_types = [journey.HubTypeRange(4, 6, "sea_port")]
    combined_km = GeoGraph(graph=graph, nodes=nodes)
    return combined_km, ranges, journey.compute_components(graph), hub_types


@pytest.fixture(params=["fast", "scgraph"])
def service(request):
    return route_service.RouteService(*_corridor(), engine=request.param)


def test_corridor_route_has_geometry_stops_and_a_breakdown_that_adds_up(service):
    leg = service.route_leg(A, B, DEFAULTS, "medium", "ambient")
    assert leg["ok"]
    assert leg["mode_sequence"] == "road,sea,road"
    assert [s["mode"] for s in leg["segments"]] == ["road", "sea", "road"]
    assert leg["segments"][1]["km"] == pytest.approx(2010.0)  # both sea approach edges + the crossing
    assert len(leg["stops"]) == 2
    assert all(s["hub_type"] == "sea_port" and s["hours"] == SEA_HOLD for s in leg["stops"])
    assert [s["from_mode"] for s in leg["stops"]] == ["road", "sea"]
    assert leg["breakdown"]["total"] == pytest.approx(leg["total_cost_eur_per_tonne"], abs=0.05)
    assert leg["breakdown"]["transfer"]["cost"] == pytest.approx(2 * SEA_HOLD * VOT_MEDIUM)


def test_breakdown_splits_money_from_time_and_tracks_the_class(service):
    bulk = service.route_leg(A, B, DEFAULTS, "slow", "ambient")["breakdown"]
    fresh = service.route_leg(A, B, DEFAULTS, "fast", "ambient")["breakdown"]
    assert bulk["money"] == pytest.approx(fresh["money"])  # freight rates do not depend on urgency
    vot = DEFAULTS.vot_eur_per_tonne_hour
    assert fresh["time"] > vot["fast"] / vot["slow"] * bulk["time"] / 2
    reefer = service.route_leg(A, B, DEFAULTS, "slow", "refrigerated")["breakdown"]
    assert reefer["money"] > bulk["money"]
    assert reefer["by_mode"]["sea"]["money"] == pytest.approx(bulk["by_mode"]["sea"]["money"] * (1 + DEFAULTS.reefer_surcharge["sea"]))


def test_editing_transfer_hours_changes_the_cost_by_exactly_the_saved_waiting(service):
    base = service.route_leg(A, B, DEFAULTS, "medium", "ambient")
    quick = service.route_leg(A, B, DEFAULTS.from_dict({"transfer_hours": {"sea_port": 0}}, DEFAULTS), "medium", "ambient")
    assert base["total_cost_eur_per_tonne"] - quick["total_cost_eur_per_tonne"] == pytest.approx(2 * SEA_HOLD * VOT_MEDIUM, abs=0.05)
    assert quick["hours"] == pytest.approx(base["hours"] - 2 * SEA_HOLD)


def test_a_slower_road_costs_more_and_takes_longer(service):
    base = service.route_leg(A, B, DEFAULTS, "medium", "ambient")
    slow = service.route_leg(A, B, DEFAULTS.from_dict({"speed_kmh": {"road": 30}}, DEFAULTS), "medium", "ambient")
    assert slow["total_cost_eur_per_tonne"] > base["total_cost_eur_per_tonne"]
    assert slow["hours"] > base["hours"]


def test_scgraph_engine_reuses_scaled_graphs_and_evicts_beyond_the_cap(monkeypatch):
    service = route_service.RouteService(*_corridor(), engine="scgraph")
    calls = []
    real = journey.scale_combined_graph
    monkeypatch.setattr(journey, "scale_combined_graph", lambda *a, **k: calls.append(1) or real(*a, **k))
    service.route_leg(A, B, DEFAULTS, "medium", "ambient")
    service.route_leg(A, B, DEFAULTS, "medium", "ambient")
    assert len(calls) == 1
    service.route_leg(A, B, DEFAULTS, "slow", "ambient")
    service.route_leg(A, B, DEFAULTS, "fast", "ambient")  # a third bundle pushes the oldest out (cap 2)
    service.route_leg(A, B, DEFAULTS, "medium", "ambient")
    assert len(calls) == 4


def test_fast_engine_prices_each_bundle_once_and_keeps_only_the_most_recent():
    service = route_service.RouteService(*_corridor(), engine="fast", max_priced=2)
    for urgency in ("medium", "medium", "slow", "fast", "medium"):
        service.route_leg(A, B, DEFAULTS, urgency, "ambient")
    assert len(service._priced) == 2


def test_engines_agree_on_every_class_and_an_edited_parameter():
    fast = route_service.RouteService(*_corridor(), engine="fast")
    reference = route_service.RouteService(*_corridor(), engine="scgraph")
    edited = DEFAULTS.from_dict({"speed_kmh": {"sea": 40}, "transfer_hours": {"sea_port": 30}}, DEFAULTS)
    for params in (DEFAULTS, edited):
        for urgency in config.URGENCIES:
            for temperature in config.TEMPERATURES:
                got, want = (e.route_leg(A, (0.0, 20.1), params, urgency, temperature) for e in (fast, reference))
                assert got["total_cost_eur_per_tonne"] == want["total_cost_eur_per_tonne"]
                assert got["mode_sequence"] == want["mode_sequence"]
                assert got["total_km"] == want["total_km"]


def test_repeat_queries_from_one_origin_stay_correct_with_trees_kept(service):
    first = service.route_leg(A, B, DEFAULTS, "medium", "ambient")
    again = service.route_leg(A, (0.0, 20.1), DEFAULTS, "medium", "ambient")
    assert again["ok"] and again["total_cost_eur_per_tonne"] < first["total_cost_eur_per_tonne"]
    assert service.route_leg(A, B, DEFAULTS, "medium", "ambient")["total_cost_eur_per_tonne"] == first["total_cost_eur_per_tonne"]


def test_an_off_network_point_gets_a_priced_approach_leg_that_is_still_in_the_breakdown(service):
    leg = service.route_leg((0.2, 0.0), B, DEFAULTS, "medium", "ambient")
    assert leg["ok"]
    start, node = leg["approach_start"]
    assert start == [0.2, 0.0] and node == [0.0, 0.0]
    assert leg["breakdown"]["total"] == pytest.approx(leg["total_cost_eur_per_tonne"], abs=0.05)


def test_undecidable_leg_reports_a_reason_not_an_exception():
    combined_km, ranges, _components, hub_types = _corridor()
    combined_km.graph_object.graph[4] = {}  # cut the corridor at the first hub
    combined_km.graph_object.graph[1] = {0: 110.0}
    combined_km.graph_object.graph[6] = {7: 2000.0}
    components = journey.compute_components(combined_km.graph_object.graph)
    leg = route_service.RouteService(combined_km, ranges, components, hub_types).route_leg(A, B, DEFAULTS, "medium", "ambient")
    assert leg == {"ok": False, "reason": "no_path"}


def test_default_journey_result_is_unchanged_by_the_with_path_option():
    combined_km, ranges, components, hub_types = _corridor()
    bundle = cost_model.build_class_bundle(DEFAULTS, "medium", "ambient")
    scaled = journey.scale_combined_graph(combined_km, ranges, bundle, hub_types)
    tree = journey.build_mode_kdtree(scaled, ranges, "road", components)
    plain = journey.journey_for_pair_with_road_fallback(
        scaled, ranges, components, tree, *A, *B, cost_factors=bundle, hub_type_ranges=hub_types)
    with_path = journey.journey_for_pair_with_road_fallback(
        scaled, ranges, components, tree, *A, *B, cost_factors=bundle, hub_type_ranges=hub_types, with_path=True)
    assert "route" not in plain
    assert {k: v for k, v in with_path.items() if k != "route"} == plain
    assert with_path["route"]["path"] == [0, 1, 4, 6, 7, 5, 2, 3]


def test_hub_stops_at_the_start_of_a_path_carry_a_single_approach_fee():
    combined_km, ranges, _components, hub_types = _corridor()
    bundle = cost_model.build_class_bundle(DEFAULTS, "medium", "ambient")
    stops = route_service.hub_stops([4, 6, 7], ranges, hub_types, combined_km.nodes, DEFAULTS, bundle)
    assert len(stops) == 1
    assert stops[0]["from_mode"] is None and stops[0]["to_mode"] == "sea"
    assert stops[0]["hours"] == SEA_HOLD / 2 and stops[0]["cost"] == pytest.approx(SEA_HOLD / 2 * VOT_MEDIUM)


def test_road_rest_rule_shows_up_as_extra_road_time_only_beyond_the_free_distance():
    bundle = cost_model.build_class_bundle(DEFAULTS, "medium", "ambient")
    free_km = DEFAULTS.road_free_hours * 65
    short = route_service.cost_breakdown([("road", free_km - 80.0)], [], 0.0, 0, DEFAULTS, "medium", "ambient", bundle)
    long_ = route_service.cost_breakdown([("road", free_km + 1000.0)], [], 0.0, 0, DEFAULTS, "medium", "ambient", bundle)
    assert short["by_mode"]["road"]["hours"] == pytest.approx((free_km - 80.0) / 65)
    assert long_["by_mode"]["road"]["hours"] == pytest.approx(free_km / 65 + 1000 / 65 / DEFAULTS.road_long_haul_speed_factor)
    # the same total the router prices: long-haul rate everywhere, minus the free-distance rebate
    priced = (free_km + 1000) * bundle["road_long"] - free_km * bundle["road_rebate_per_km"]
    assert long_["total"] == pytest.approx(priced)


def test_air_flights_each_pay_the_fixed_cost():
    bundle = cost_model.build_class_bundle(DEFAULTS, "slow", "ambient")
    result = route_service.cost_breakdown([("air", 1000.0), ("air", 500.0)], [], 0.0, 2, DEFAULTS, "slow", "ambient", bundle)
    assert result["flights"] == 2
    marginal = bundle["air"] * 1500
    assert result["total"] == pytest.approx(marginal + 2 * 400)


def test_connector_to_connector_edges_cost_their_km_and_are_part_of_the_total():
    # a hub visited twice leaves a few km of unscaled edge between its connectors (1 EUR/t per km)
    bundle = cost_model.build_class_bundle(DEFAULTS, "slow", "ambient")
    plain = route_service.cost_breakdown([("rail", 100.0)], [], 0.0, 0, DEFAULTS, "slow", "ambient", bundle)
    joined = route_service.cost_breakdown([("rail", 100.0), ("transfer", 6.7)], [], 0.0, 0, DEFAULTS, "slow", "ambient", bundle)
    assert plain["connector"] == {"km": 0.0, "cost": 0.0}
    assert joined["connector"] == {"km": 6.7, "cost": pytest.approx(6.7)}
    assert joined["total"] == pytest.approx(plain["total"] + 6.7)


def test_unwrap_longitudes_makes_an_antimeridian_crossing_continuous():
    segments = [{"coords": [[0.0, 170.0], [0.0, 179.0]]}, {"coords": [[0.0, 179.0], [0.0, -175.0], [0.0, -170.0]]}]
    route_service.unwrap_longitudes(segments)
    assert [c[1] for c in segments[0]["coords"] + segments[1]["coords"]] == [170.0, 179.0, 179.0, 185.0, 190.0]


def test_simplify_polyline_drops_collinear_points_and_keeps_corners():
    line = [[0.0, i * 0.1] for i in range(11)]
    assert route_service.simplify_polyline(line, 0.01) == [[0.0, 0.0], [0.0, 1.0]]
    bent = [[0.0, 0.0], [0.0, 1.0], [1.0, 1.0]]
    assert route_service.simplify_polyline(bent, 0.01) == bent
    assert route_service.simplify_polyline([[1.0, 2.0]], 0.01) == [[1.0, 2.0]]


def test_mode_segments_merges_same_mode_and_folds_transfer_edges_in():
    edges = [("road", 1.0), ("road", 2.0), ("transfer", 0.0), ("sea", 5.0)]
    coords = [[0, 0], [0, 1], [0, 2], [0, 2], [0, 3]]
    segments = route_service.mode_segments(edges, coords)
    assert [(s["mode"], s["km"]) for s in segments] == [("road", 3.0), ("sea", 5.0)]
    assert segments[0]["coords"] == [[0, 0], [0, 1], [0, 2], [0, 2]]


def test_only_air_to_air_edges_are_flights_not_the_approach_edges_into_an_airport():
    ranges = [journey.ModeRange(0, 2, "road"), journey.ModeRange(2, 4, "connector"), journey.ModeRange(4, 7, "air")]
    # road -> connector -> air (approach) -> air -> air (two flights) -> connector -> road
    assert route_service.count_flights([0, 2, 4, 5, 6, 3, 1], ranges) == 2
    assert route_service.count_flights([0, 2, 4], ranges) == 0
