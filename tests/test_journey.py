import json

from scgraph.geograph import GeoGraph

from transport import config, journey, network_graph


def _line_graph(coords, edge_km):
    """A simple 2-node graph: node 0 <-> node 1, edge_km apart."""
    nodes = [list(c) for c in coords]
    return GeoGraph(graph=[{1: edge_km}, {0: edge_km}], nodes=nodes)


def test_road_fallback_rescues_a_pair_whose_nearest_any_mode_node_is_isolated():
    # road: two nodes, directly connected (the "real" route we want found).
    road_raw = GeoGraph(graph=[{1: 100.0}, {0: 100.0}], nodes=[[0.5, 0.5], [0.5, 5.5]])
    # rail: a bridgeable pair (far away, gets connected to road via the
    # merge's connector) PLUS a separate isolated node placed very close to
    # the true query origin - so plain nearest-any-mode snapping picks this
    # isolated node instead of the much-farther-but-connected road node.
    rail_raw = GeoGraph(
        graph=[{1: 50.0}, {0: 50.0}, {}],
        nodes=[[70.0, 70.0], [70.0, 71.0], [0.001, 0.001]],
    )

    ranges = [journey.ModeRange(0, len(road_raw.nodes), "road")]
    combined = road_raw
    journey._do_merge(combined, rail_raw, connection_nodes=[[70.0, 70.0]], other_mode="rail", ranges=ranges)
    component_of = journey.compute_components(combined.graph_object.graph)
    road_kdtree = journey.build_mode_kdtree(combined, ranges, "road", component_of)

    # sanity check: the primary (any-mode-nearest) attempt indeed fails,
    # because it snaps origin onto the isolated rail node.
    primary = journey.journey_for_pair(combined, ranges, component_of, 0.0, 0.0, 0.5, 5.5)
    assert primary["undecidable_reason"] == "no_path"

    # the fallback-enabled call should rescue it via the road network.
    result = journey.journey_for_pair_with_road_fallback(
        combined, ranges, component_of, road_kdtree, 0.0, 0.0, 0.5, 5.5
    )
    assert result["undecidable_reason"] is None
    assert result["mode_sequence"] == "road"
    # the 100km road leg plus a real (haversine*1.2) approach segment from
    # the true origin (0,0) to the forced road node (0.5,0.5).
    assert 150 < result["road_km"] < 200


def test_road_kdtree_with_component_only_contains_the_main_network():
    combined = GeoGraph(
        graph=[{1: 1.0, 2: 1.0}, {0: 1.0, 2: 1.0}, {0: 1.0, 1: 1.0}, {4: 1.0}, {3: 1.0}],  # 3-node main + 2-node fragment
        nodes=[[0, 0], [0, 1], [0, 2], [10, 10], [10, 11]],
    )
    ranges = [journey.ModeRange(0, 5, "road")]
    component_of = journey.compute_components(combined.graph_object.graph)

    tree, index_map = journey.build_mode_kdtree(combined, ranges, "road", component_of)
    assert list(index_map) == [0, 1, 2]  # fragment nodes 3,4 excluded
    # a point right next to the fragment still resolves to a MAIN node
    assert index_map[tree.closest_idx(point=(10.0, 10.0))] in (0, 1, 2)

    _, all_map = journey.build_mode_kdtree(combined, ranges, "road")
    assert list(all_map) == [0, 1, 2, 3, 4]  # without component_of: unfiltered


def test_road_fallback_refuses_a_snap_beyond_the_approach_cap():
    # A genuinely remote fragment (~1,100 km from the main network) must stay
    # undecidable rather than be teleported onto the network.
    combined = GeoGraph(
        graph=[{1: 100.0}, {0: 100.0}, {3: 5.0}, {2: 5.0}],
        nodes=[[0.5, 10.0], [0.5, 10.5], [0.0, 0.0], [0.0, 0.1]],
    )
    ranges = [journey.ModeRange(0, 4, "road")]
    component_of = journey.compute_components(combined.graph_object.graph)
    road_kdtree = journey.build_mode_kdtree(combined, ranges, "road", component_of)

    result = journey.journey_for_pair_with_road_fallback(
        combined, ranges, component_of, road_kdtree, 0.0, 0.0, 0.5, 10.5
    )
    assert result["undecidable_reason"] == "no_path"


def test_road_fallback_snaps_to_main_network_within_cap_and_keeps_good_endpoint():
    # fragment right next to the main network: origin (0.5, 9.4) is 0.1 deg (~11km)
    # from the main node (0.5, 10.0)... but its nearest node is the fragment at (0.5, 9.45)
    combined = GeoGraph(
        graph=[{1: 100.0}, {0: 100.0}, {3: 1.0}, {2: 1.0}],
        nodes=[[0.5, 10.0], [0.5, 10.5], [0.5, 9.45], [0.5, 9.4]],
    )
    ranges = [journey.ModeRange(0, 4, "road")]
    component_of = journey.compute_components(combined.graph_object.graph)
    road_kdtree = journey.build_mode_kdtree(combined, ranges, "road", component_of)

    origin = (0.5, 9.42)  # nearest node is in the 2-node fragment
    dest = (0.5, 10.5)  # exactly on a main node -> must NOT be re-snapped/forced
    assert journey.journey_for_pair(combined, ranges, component_of, *origin, *dest)["undecidable_reason"] == "no_path"

    result = journey.journey_for_pair_with_road_fallback(combined, ranges, component_of, road_kdtree, *origin, *dest)
    assert result["undecidable_reason"] is None
    assert result["mode_sequence"] == "road"
    # 100km edge + approach (origin ~ 0.58 deg lon ~ 64km straight * 1.2); destination adds none
    assert 100 + 60 < result["road_km"] < 100 + 100


def test_journey_for_pair_with_road_fallback_precomputed_indices_match_derived():
    # coordinate-reuse (efficiency plan item 1): compute_all_journeys now
    # resolves each country's node indices ONCE (via _build_country_node_index)
    # and passes them in, instead of letting journey_for_pair_with_road_fallback
    # re-derive them from lat/lon on every pair. Passing precomputed indices
    # must give byte-identical results to leaving them unset (the old, still-
    # supported behavior for other callers).
    road_raw = GeoGraph(graph=[{1: 100.0}, {0: 100.0}], nodes=[[0.5, 0.5], [0.5, 5.5]])
    rail_raw = GeoGraph(
        graph=[{1: 50.0}, {0: 50.0}, {}],
        nodes=[[70.0, 70.0], [70.0, 71.0], [0.001, 0.001]],
    )
    ranges = [journey.ModeRange(0, len(road_raw.nodes), "road")]
    combined = road_raw
    journey._do_merge(combined, rail_raw, connection_nodes=[[70.0, 70.0]], other_mode="rail", ranges=ranges)
    component_of = journey.compute_components(combined.graph_object.graph)
    road_kdtree = journey.build_mode_kdtree(combined, ranges, "road", component_of)

    derived = journey.journey_for_pair_with_road_fallback(
        combined, ranges, component_of, road_kdtree, 0.0, 0.0, 0.5, 5.5
    )

    tree, index_map = road_kdtree
    with_precomputed = journey.journey_for_pair_with_road_fallback(
        combined, ranges, component_of, road_kdtree, 0.0, 0.0, 0.5, 5.5,
        origin_idx=combined.geokdtree.closest_idx(point=(0.0, 0.0)),
        destination_idx=combined.geokdtree.closest_idx(point=(0.5, 5.5)),
        road_origin_idx=index_map[tree.closest_idx(point=(0.0, 0.0))],
        road_dest_idx=index_map[tree.closest_idx(point=(0.5, 5.5))],
    )
    assert with_precomputed == derived


def test_build_country_node_index_matches_individual_lookups():
    combined = _line_graph([(0.0, 0.0), (0.0, 10.0)], edge_km=100.0)
    ranges = [journey.ModeRange(0, 2, "road")]
    component_of = journey.compute_components(combined.graph_object.graph)
    road_kdtree = journey.build_mode_kdtree(combined, ranges, "road", component_of)
    countries = [
        {"alpha_2": "AA", "lat": 0.1, "lon": 0.1},
        {"alpha_2": "BB", "lat": 0.0, "lon": 9.9},
    ]

    index = journey._build_country_node_index(combined, road_kdtree, countries)

    tree, index_map = road_kdtree
    for c in countries:
        expected_origin = combined.geokdtree.closest_idx(point=(c["lat"], c["lon"]))
        expected_road = index_map[tree.closest_idx(point=(c["lat"], c["lon"]))]
        assert index[c["alpha_2"]] == (expected_origin, expected_road)


def test_batched_jsonl_writer_flushes_full_batches_and_remainder(tmp_path):
    path = tmp_path / "out.jsonl"
    with journey._BatchedJsonlWriter(path, batch_size=3) as out:
        out.write({"from": "A", "to": "B"})
        out.write({"from": "A", "to": "C"})
        assert path.read_text() == ""  # buffered, not yet flushed

        out.write({"from": "A", "to": "D"})
        assert len(path.read_text().splitlines()) == 3  # batch of 3 reached

        out.write({"from": "A", "to": "E"})  # trailing partial batch

    lines = path.read_text().splitlines()
    assert len(lines) == 4
    assert json.loads(lines[-1]) == {"from": "A", "to": "E"}


def test_evict_origin_cache_clears_cached_tree_without_breaking_later_queries():
    star = GeoGraph(
        graph=[
            {1: 100.0, 2: 250.0, 3: 400.0},
            {0: 100.0},
            {0: 250.0},
            {0: 400.0},
        ],
        nodes=[[0.0, 0.0], [0.0, 1.0], [0.0, 2.0], [0.0, 3.0]],
    )
    ranges = [journey.ModeRange(0, 4, "road")]
    component_of = journey.compute_components(star.graph_object.graph)

    first = journey.journey_for_pair(star, ranges, component_of, 0.0, 0.0, 0.0, 1.0)
    cache = star.graph_object.get_cache()
    assert cache[0] != 0  # tree for origin node 0 got cached by the query above

    journey._evict_origin_cache(star, 0)
    assert cache[0] == 0  # evicted

    # a later query from the SAME origin must still work correctly - the
    # cache miss just rebuilds the tree, it doesn't break anything.
    repeat = journey.journey_for_pair(star, ranges, component_of, 0.0, 0.0, 0.0, 1.0)
    assert repeat["road_km"] == first["road_km"]

    # evicting an index whose tree was never built (a no-op setdefault-style
    # eviction) must not raise.
    journey._evict_origin_cache(star, 3)


def test_write_run_stats_writes_expected_fields(tmp_path, monkeypatch):
    jsonl_path = tmp_path / "journeys_pairs.jsonl"
    jsonl_path.write_text('{"from": "A", "to": "B"}\n{"from": "A", "to": "C"}\n', encoding="utf-8")
    stats_path = tmp_path / "journey_run_stats.json"
    monkeypatch.setattr(config, "JOURNEY_RUN_STATS_JSON", stats_path)

    journey._write_run_stats(jsonl_path, elapsed_seconds=12.3, pairs_computed_this_run=2, workers=4)

    stats = json.loads(stats_path.read_text(encoding="utf-8"))
    assert stats["elapsed_seconds"] == 12.3
    assert stats["pairs_computed_this_run"] == 2
    assert stats["workers"] == 4
    assert stats["total_pairs_in_checkpoint"] == 2  # de-duplicated (from, to) key count
    assert "completed_at" in stats


def test_repeated_queries_from_same_origin_return_correct_distinct_results():
    # journey_for_pair uses algorithm_fn="cached_shortest_path" internally,
    # which builds a full shortest-path tree from the origin on its FIRST
    # call and reuses it on subsequent calls with the same origin (see the
    # docstring/README roadmap for the validation behind this choice). The
    # real risk with any such cache is a stale/wrong result on a later call
    # with a different destination - a star topology with three distinct,
    # unambiguous distances from one origin catches that directly.
    star = GeoGraph(
        graph=[
            {1: 100.0, 2: 250.0, 3: 400.0},
            {0: 100.0},
            {0: 250.0},
            {0: 400.0},
        ],
        nodes=[[0.0, 0.0], [0.0, 1.0], [0.0, 2.0], [0.0, 3.0]],
    )
    ranges = [journey.ModeRange(0, 4, "road")]
    component_of = journey.compute_components(star.graph_object.graph)

    first = journey.journey_for_pair(star, ranges, component_of, 0.0, 0.0, 0.0, 1.0)
    second = journey.journey_for_pair(star, ranges, component_of, 0.0, 0.0, 0.0, 2.0)
    third = journey.journey_for_pair(star, ranges, component_of, 0.0, 0.0, 0.0, 3.0)

    assert 90 < first["road_km"] < 110
    assert 240 < second["road_km"] < 260
    assert 390 < third["road_km"] < 410
    # repeating the very first query again (same origin, same destination,
    # now definitely hitting the cached tree) must still agree with itself.
    repeat_of_first = journey.journey_for_pair(star, ranges, component_of, 0.0, 0.0, 0.0, 1.0)
    assert repeat_of_first["road_km"] == first["road_km"]


def test_road_fallback_still_undecidable_when_road_itself_is_disconnected():
    # two separate road components that never touch each other - forcing
    # both endpoints onto their nearest road node still can't bridge a
    # genuine gap, so the fallback must not fabricate a false success.
    combined = GeoGraph(
        graph=[{1: 100.0}, {0: 100.0}, {3: 100.0}, {2: 100.0}],
        nodes=[[0.5, 0.5], [0.5, 5.5], [50.0, 50.0], [50.0, 55.0]],
    )
    ranges = [journey.ModeRange(0, 4, "road")]
    component_of = journey.compute_components(combined.graph_object.graph)
    road_kdtree = journey.build_mode_kdtree(combined, ranges, "road", component_of)

    result = journey.journey_for_pair_with_road_fallback(
        combined, ranges, component_of, road_kdtree, 0.0, 0.0, 50.0, 50.0
    )
    assert result["undecidable_reason"] == "no_path"


def test_compute_components():
    # nodes 0,1 connected; node 2 isolated
    graph = [{1: 10.0}, {0: 10.0}, {}]
    component_of = journey.compute_components(graph)
    assert component_of[0] == component_of[1]
    assert component_of[2] != component_of[0]


def test_mode_range_arithmetic():
    ranges = [journey.ModeRange(0, 5, "sea"), journey.ModeRange(5, 8, "connector"), journey.ModeRange(8, 12, "road")]
    assert journey.node_to_mode(0, ranges) == "sea"
    assert journey.node_to_mode(4, ranges) == "sea"
    assert journey.node_to_mode(5, ranges) == "connector"
    assert journey.node_to_mode(7, ranges) == "connector"
    assert journey.node_to_mode(8, ranges) == "road"
    assert journey.node_to_mode(11, ranges) == "road"


def test_build_combined_graph_and_decompose_single_mode_journey():
    # sea: two nodes 1000km apart (real km), road: two nodes 100km apart -
    # a "port" connects them both at a shared coordinate. Query from sea1
    # (not sea0) so the search must actually traverse the full sea0<->sea1
    # edge, not just the connector's own short snap segment.
    sea_raw = _line_graph([(0.0, 0.0), (0.0, 10.0)], edge_km=1000.0)
    road_raw = _line_graph([(1.0, 1.0), (1.0, 2.0)], edge_km=100.0)

    sea = network_graph.scale_geograph_weights(sea_raw, 0.25)  # SEA_COST_FACTOR-like
    road = network_graph.scale_geograph_weights(road_raw, 1.0)  # ROAD_COST_FACTOR-like

    ranges = [journey.ModeRange(0, len(sea.nodes), "sea")]
    combined = sea
    journey._do_merge(combined, road, connection_nodes=[[0.5, 0.5]], other_mode="road", ranges=ranges)
    component_of = journey.compute_components(combined.graph_object.graph)

    result = journey.journey_for_pair(combined, ranges, component_of, 0.0, 10.0, 1.0, 2.0)
    assert result["undecidable_reason"] is None
    assert result["mode_sequence"] == "sea,road"
    # real km recovered (not the 0.25x-scaled cost): the full 1000km
    # sea0<->sea1 edge plus a short (haversine * circuity) connector snap.
    assert 1050 < result["sea_km"] < 1150
    # the 100km road0<->road1 edge plus its own short connector snap.
    assert 150 < result["road_km"] < 250


def test_undecidable_when_no_path_exists():
    # add_coord_node's "closest" snapping has no distance cap - it always
    # finds SOME nearest node, however far, so merging any connector always
    # bridges the two networks into one component (confirmed empirically).
    # Genuine disconnection in the real data comes from a sub-network
    # having a component NO connector ever touches - modeled here as a
    # 4-node "other" graph with two separate internal components, where the
    # connector coordinate is only close to one of them.
    sea_raw = _line_graph([(0.0, 0.0), (0.0, 10.0)], edge_km=1000.0)
    other_raw = GeoGraph(
        graph=[{1: 50.0}, {0: 50.0}, {3: 50.0}, {2: 50.0}],  # 0<->1, 2<->3, no link between the pairs
        nodes=[[0.5, 0.5], [0.5, 1.5], [80.0, 80.0], [80.0, 81.0]],
    )
    sea = network_graph.scale_geograph_weights(sea_raw, 0.25)
    other = network_graph.scale_geograph_weights(other_raw, 1.0)

    ranges = [journey.ModeRange(0, len(sea.nodes), "sea")]
    combined = sea
    # connector coordinate is right next to other's node 0 (0.5,0.5) - only
    # that side gets bridged to sea; other's node 2/3 pair stays isolated.
    journey._do_merge(combined, other, connection_nodes=[[0.5, 0.5]], other_mode="road", ranges=ranges)
    component_of = journey.compute_components(combined.graph_object.graph)

    same_component = journey.journey_for_pair(combined, ranges, component_of, 0.0, 0.0, 0.0, 10.0)
    assert same_component["undecidable_reason"] is None

    # genuinely different components - must be caught by the component
    # pre-check (undecidable_reason == "no_path"), NEVER by calling
    # get_shortest_path and catching its exception - see journey_for_pair's
    # docstring for why letting that exception path trigger at all is
    # unsafe (a confirmed scgraph bug corrupts the shared graph on failure).
    different_component = journey.journey_for_pair(combined, ranges, component_of, 0.0, 0.0, 80.0, 80.0)
    assert different_component["undecidable_reason"] == "no_path"
    assert different_component["total_km"] is None

    # the graph must be untouched by the undecidable query above - a
    # subsequent same-component query still works fine afterward.
    still_works = journey.journey_for_pair(combined, ranges, component_of, 0.0, 0.0, 0.0, 10.0)
    assert still_works["undecidable_reason"] is None


def test_rail_cost_factor_reproduces_the_1_5x_preference_rule():
    """RAIL_COST_FACTOR = 1/1.5 must reproduce exactly the rule this project
    already committed to for direct road-vs-rail comparisons: prefer rail
    iff rail_km <= 1.5 * road_km. Tested as direct arithmetic (not via a
    full merge+Dijkstra search) since that's what actually needs to hold -
    scgraph's own Dijkstra correctness on a weighted graph isn't this
    project's responsibility to re-prove."""
    road_cost_factor = config.ROAD_COST_FACTOR
    rail_cost_factor = config.RAIL_COST_FACTOR
    real_road_km = 100.0

    at_boundary = 1.5 * real_road_km
    assert rail_cost_factor * at_boundary <= road_cost_factor * real_road_km

    just_over_boundary = at_boundary + 1
    assert rail_cost_factor * just_over_boundary > road_cost_factor * real_road_km

    comfortably_within = 120.0
    assert rail_cost_factor * comfortably_within < road_cost_factor * real_road_km


def test_cheaper_cost_network_is_chosen_over_shorter_real_distance():
    # A single shared hub connects a "road" leg and a "rail" leg, each
    # reaching the same destination area from slightly different points -
    # rail's real distance is longer but, once cost-scaled, cheaper, and
    # should be the one the search actually uses.
    road_raw = _line_graph([(0.0, 0.0), (0.0, 1.0)], edge_km=100.0)  # hub -> road destination
    rail_raw = _line_graph([(0.0, 0.0), (0.0, 1.001)], edge_km=140.0)  # hub -> rail destination (within 1.5x)

    road = network_graph.scale_geograph_weights(road_raw, config.ROAD_COST_FACTOR)
    rail = network_graph.scale_geograph_weights(rail_raw, config.RAIL_COST_FACTOR)

    ranges = [journey.ModeRange(0, len(road.nodes), "road")]
    combined = road
    # single hub, at the shared origin only (not both endpoints) - avoids a
    # degenerate second shortcut at the destination side.
    journey._do_merge(combined, rail, connection_nodes=[[0.0, 0.0]], other_mode="rail", ranges=ranges)
    component_of = journey.compute_components(combined.graph_object.graph)

    result = journey.journey_for_pair(combined, ranges, component_of, 0.0, 0.0, 0.0, 1.001)
    assert result["undecidable_reason"] is None
    assert result["rail_km"] > 100  # the substantive 140km rail leg was used
    assert result["road_km"] < 10  # at most a tiny connector-snap artifact, not the 100km road leg


def _role_points():
    return [
        {"alpha_2": f"{c}|{r}", "country": c, "role": r, "lat": 0.0, "lon": 0.0, "source": "raster_medoid"}
        for c in ("AA", "BB", "CC")
        for r in ("cultivation", "processing", "consumption")
    ]


def test_role_point_keys_round_trip():
    assert journey.role_point_key("FR", "cultivation") == "FR|cultivation"
    assert journey.split_role_key("FR|cultivation") == ("FR", "cultivation")


def test_build_role_points_makes_one_keyed_point_per_country_and_role():
    countries = [{"alpha_2": "AA"}, {"alpha_2": "BB"}]
    table = {(c, r): {"lat": 1.0, "lon": 2.0, "source": "raster_medoid"} for c in ("AA", "BB") for r in ("cultivation", "processing")}
    points = journey.build_role_points(countries, table)
    assert sorted(p["alpha_2"] for p in points) == ["AA|cultivation", "AA|processing", "BB|cultivation", "BB|processing"]
    assert all(p["country"] in ("AA", "BB") and p["source"] == "raster_medoid" for p in points)


def test_role_leg_pairs_are_ordered_between_country_only_and_grouped_by_origin():
    pairs = journey.role_leg_pairs(_role_points())
    # 3 legs x 3 origin countries x 2 other destination countries
    assert len(pairs) == 3 * 3 * 2
    assert all(a["country"] != b["country"] for a, b in pairs)
    assert {(a["role"], b["role"]) for a, b in pairs} == set(config.ROLE_LEGS)
    # cultivation appears as an origin in two legs (C->P, C->U): one task per origin point
    tasks = journey._group_pairs_by_origin(pairs)
    by_origin = {origin["alpha_2"]: len(dests) for origin, dests in tasks}
    assert by_origin["AA|cultivation"] == 4  # processing + consumption of BB and CC
    assert by_origin["AA|processing"] == 2  # only consumption of BB and CC
    assert "AA|consumption" not in by_origin  # consumption is never an origin


def test_replace_unroutable_points_swaps_only_remote_raster_points_for_the_centroid():
    # main network: nodes 0-1 near (0.5, 10); a fragment far away at (0, 0)
    combined = GeoGraph(
        graph=[{1: 100.0}, {0: 100.0}, {3: 5.0}, {2: 5.0}],
        nodes=[[0.5, 10.0], [0.5, 10.5], [0.0, 0.0], [0.0, 0.1]],
    )
    ranges = [journey.ModeRange(0, 4, "road")]
    component_of = journey.compute_components(combined.graph_object.graph)
    road_kdtree = journey.build_mode_kdtree(combined, ranges, "road", component_of)
    countries = [{"alpha_2": "AA", "lat": 0.5, "lon": 10.2}]
    points = [
        {"alpha_2": "AA|cultivation", "country": "AA", "role": "cultivation", "lat": 0.0, "lon": 0.0, "source": "raster_medoid"},  # remote fragment
        {"alpha_2": "AA|processing", "country": "AA", "role": "processing", "lat": 0.5, "lon": 10.4, "source": "raster_medoid"},  # on the main network
        {"alpha_2": "AA|consumption", "country": "AA", "role": "consumption", "lat": 0.0, "lon": 0.0, "source": "centroid_fallback"},  # already a centroid
    ]
    out, replaced = journey.replace_unroutable_points(points, countries, combined, road_kdtree, component_of)
    assert replaced == ["AA|cultivation"]
    assert (out[0]["lat"], out[0]["lon"], out[0]["source"]) == (0.5, 10.2, "centroid_fallback_network")
    assert (out[1]["lat"], out[1]["lon"]) == (0.5, 10.4)
    assert (out[2]["lat"], out[2]["lon"]) == (0.0, 0.0)
