import json

import pytest
from scgraph.geograph import GeoGraph

import turnip
from turnip import config, journey, network_graph


def _line_graph(coords, edge_km):
    """A simple 2-node graph: node 0 <-> node 1, edge_km apart."""
    nodes = [list(c) for c in coords]
    return GeoGraph(graph=[{1: edge_km}, {0: edge_km}], nodes=nodes)


# Under generalized cost, every mode's per-km cost is a real, non-trivial
# formula-derived value (no mode is pinned at a 1.0 "baseline" the way road
# used to be) - so a test graph built directly with literal real-km edge
# weights needs an explicit IDENTITY cost bundle to get real km back out
# unchanged. Used by tests that are about topology/fallback/caching
# mechanics, not about pricing.
_IDENTITY_COST_FACTORS = {"road": 1.0, "rail": 1.0, "sea": 1.0, "air": 1.0, "waterway": 1.0}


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
    primary = journey.journey_for_pair(
        combined, ranges, component_of, 0.0, 0.0, 0.5, 5.5, cost_factors=_IDENTITY_COST_FACTORS
    )
    assert primary["undecidable_reason"] == "no_path"

    # the fallback-enabled call should rescue it via the road network.
    result = journey.journey_for_pair_with_road_fallback(
        combined, ranges, component_of, road_kdtree, 0.0, 0.0, 0.5, 5.5, cost_factors=_IDENTITY_COST_FACTORS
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
    primary = journey.journey_for_pair(
        combined, ranges, component_of, *origin, *dest, cost_factors=_IDENTITY_COST_FACTORS
    )
    assert primary["undecidable_reason"] == "no_path"

    result = journey.journey_for_pair_with_road_fallback(
        combined, ranges, component_of, road_kdtree, *origin, *dest, cost_factors=_IDENTITY_COST_FACTORS
    )
    assert result["undecidable_reason"] is None
    assert result["mode_sequence"] == "road"
    # 100km edge + approach (origin ~ 0.58 deg lon ~ 64km straight * 1.2); destination adds none
    assert 100 + 60 < result["road_km"] < 100 + 100


def test_journey_for_pair_with_road_fallback_precomputed_indices_match_derived():
    # coordinate-reuse (efficiency plan item 1): compute_all_journeys now
    # resolves each country's snap ONCE (via _build_country_node_index)
    # and passes it in, instead of letting journey_for_pair_with_road_fallback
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

    with_precomputed = journey.journey_for_pair_with_road_fallback(
        combined, ranges, component_of, road_kdtree, 0.0, 0.0, 0.5, 5.5,
        origin_snap=journey.snap_point(combined, ranges, component_of, road_kdtree, 0.0, 0.0),
        dest_snap=journey.snap_point(combined, ranges, component_of, road_kdtree, 0.5, 5.5),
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

    index = journey._build_country_node_index(combined, ranges, component_of, road_kdtree, countries)

    tree, index_map = road_kdtree
    for c in countries:
        snap = index[c["alpha_2"]]
        assert snap == journey.snap_point(combined, ranges, component_of, road_kdtree, c["lat"], c["lon"])
        # both points sit next to a main-network road node: that node is the entry
        assert snap.node_idx == combined.geokdtree.closest_idx(point=(c["lat"], c["lon"]))
        assert snap.road_idx == index_map[tree.closest_idx(point=(c["lat"], c["lon"]))]
        assert (snap.lat, snap.lon) == tuple(combined.nodes[snap.node_idx])
        assert 0 < snap.approach_km < 30  # ~15 km straight x 1.2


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
    assert stats["model_version"] == turnip.__version__
    assert "network_fingerprint" in stats and "scgraph_version" in stats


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

    first = journey.journey_for_pair(star, ranges, component_of, 0.0, 0.0, 0.0, 1.0, cost_factors=_IDENTITY_COST_FACTORS)
    second = journey.journey_for_pair(star, ranges, component_of, 0.0, 0.0, 0.0, 2.0, cost_factors=_IDENTITY_COST_FACTORS)
    third = journey.journey_for_pair(star, ranges, component_of, 0.0, 0.0, 0.0, 3.0, cost_factors=_IDENTITY_COST_FACTORS)

    assert 90 < first["road_km"] < 110
    assert 240 < second["road_km"] < 260
    assert 390 < third["road_km"] < 410
    # repeating the very first query again (same origin, same destination,
    # now definitely hitting the cached tree) must still agree with itself.
    repeat_of_first = journey.journey_for_pair(
        star, ranges, component_of, 0.0, 0.0, 0.0, 1.0, cost_factors=_IDENTITY_COST_FACTORS
    )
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
    # edge, not just the connector's own short snap segment. Built in REAL
    # km (via _do_merge directly, no pre-scaling) and THEN scaled via
    # scale_combined_graph - the same order the real pipeline uses, and the
    # only order where approach edges (now priced by generalized cost, not
    # left untouched) are scaled consistently with _edge_modes_and_km's
    # recovery.
    sea_raw = _line_graph([(0.0, 0.0), (0.0, 10.0)], edge_km=1000.0)
    road_raw = _line_graph([(1.0, 1.0), (1.0, 2.0)], edge_km=100.0)

    ranges = [journey.ModeRange(0, len(sea_raw.nodes), "sea")]
    combined_km = sea_raw
    journey._do_merge(combined_km, road_raw, connection_nodes=[[0.5, 0.5]], other_mode="road", ranges=ranges)
    component_of = journey.compute_components(combined_km.graph_object.graph)

    cost_factors = {**_IDENTITY_COST_FACTORS, "sea": 0.25}
    combined = journey.scale_combined_graph(combined_km, ranges, cost_factors)

    result = journey.journey_for_pair(combined, ranges, component_of, 0.0, 10.0, 1.0, 2.0, cost_factors=cost_factors)
    assert result["undecidable_reason"] is None
    assert result["mode_sequence"] == "sea,road"
    # real km recovered (not the 0.25x-scaled cost): the full 1000km
    # sea0<->sea1 edge plus a short (haversine * circuity) connector snap.
    assert 1050 < result["sea_km"] < 1150
    # the 100km road0<->road1 edge plus its own short connector snap.
    assert 150 < result["road_km"] < 250


def _small_km_graph():
    """4 nodes: 0,1 = road; 2 = connector; 3 = rail. Real km throughout - the
    shape build_combined_graph now always returns (no scaling)."""
    nodes = [[0.0, 0.0], [0.0, 1.0], [0.0, 2.0], [0.0, 3.0]]
    graph = [
        {1: 100.0},
        {0: 100.0, 2: 5.0},
        {1: 5.0, 3: 8.0},
        {2: 8.0},
    ]
    ranges = [journey.ModeRange(0, 2, "road"), journey.ModeRange(2, 3, "connector"), journey.ModeRange(3, 4, "rail")]
    return GeoGraph(graph=graph, nodes=nodes), ranges


def test_scale_combined_graph_scales_same_mode_and_approach_edges():
    combined_km, ranges = _small_km_graph()
    cost_factors = {"road": 2.0, "rail": 3.0, "sea": 1.0, "air": 1.0, "waterway": 1.0}

    scaled = journey.scale_combined_graph(combined_km, ranges, cost_factors)
    g = scaled.graph_object.graph

    # road<->road: real km * road factor
    assert g[0][1] == 200.0
    assert g[1][0] == 200.0
    # approach edges (road<->connector, connector<->rail): real km * the
    # REAL (non-connector) endpoint's mode factor, no hub_type_ranges/
    # half_transfer_cost given here so the fee term is 0 - approach edges
    # are priced like any other travel on that mode under generalized cost,
    # unlike the old flat-multiplier world where they were left untouched.
    assert g[1][2] == 5.0 * cost_factors["road"]
    assert g[2][1] == 5.0 * cost_factors["road"]
    assert g[2][3] == 8.0 * cost_factors["rail"]
    assert g[3][2] == 8.0 * cost_factors["rail"]
    # scaling doesn't mutate the input graph
    assert combined_km.graph_object.graph[0][1] == 100.0


def test_scale_combined_graph_none_reproduces_the_module_level_default():
    combined_km, ranges = _small_km_graph()
    explicit = journey.scale_combined_graph(combined_km, ranges, journey.COST_FACTORS)
    default = journey.scale_combined_graph(combined_km, ranges, None)
    assert explicit.graph_object.graph == default.graph_object.graph


def test_scale_combined_graph_preserves_structure_across_different_classes():
    """Two different cost bundles produce graphs with the SAME nodes and the
    SAME adjacency (which nodes connect to which), differing only in edge
    weight values - confirms component_of/mode_ranges computed once against
    the km graph stay valid for every class's scaled graph."""
    combined_km, ranges = _small_km_graph()
    bulk_like = journey.scale_combined_graph(combined_km, ranges, {"road": 1.0, "rail": 0.5, "sea": 1, "air": 1, "waterway": 1})
    fresh_like = journey.scale_combined_graph(combined_km, ranges, {"road": 2.0, "rail": 0.8, "sea": 1, "air": 1, "waterway": 1})

    assert bulk_like.nodes == fresh_like.nodes == combined_km.nodes
    bulk_g, fresh_g = bulk_like.graph_object.graph, fresh_like.graph_object.graph
    assert [set(d) for d in bulk_g] == [set(d) for d in fresh_g]  # same adjacency keys
    assert bulk_g[0][1] != fresh_g[0][1]  # road factor differs (1.0 vs 2.0) -> weight actually differs
    # approach edges are priced by their real (non-connector) mode's factor
    # too under generalized cost, so they differ across classes exactly like
    # same-mode edges do (road: 1.0 vs 2.0) - see
    # test_scale_combined_graph_scales_same_mode_and_approach_edges. Only a
    # genuine connector<->connector edge (neither endpoint a real mode) stays
    # untouched regardless of class - see
    # test_hub_crossing_collects_exactly_one_transfer_cost_regardless_of_hop_count.
    assert bulk_g[1][2] != fresh_g[1][2]


def test_scale_combined_graph_prices_approach_edges_with_half_the_transfer_fee():
    """With hub_type_ranges supplied AND a cost_factors bundle carrying
    half_transfer_cost, an approach edge (exactly one connector endpoint)
    picks up real_km * cost_factors[mode] PLUS the hub's half-fee - the
    invariant that generalized cost adds on top of the old "connector edges
    untouched" behaviour."""
    combined_km, ranges = _small_km_graph()  # 0,1=road; 2=connector; 3=rail
    hub_type_ranges = [journey.HubTypeRange(2, 3, "sea_port")]
    cost_factors = {
        "road": 2.0, "rail": 3.0, "sea": 1.0, "air": 1.0, "waterway": 1.0,
        "half_transfer_cost": {"sea_port": 50.0, "hub": 5.0},
    }
    scaled = journey.scale_combined_graph(combined_km, ranges, cost_factors, hub_type_ranges)
    g = scaled.graph_object.graph
    assert g[1][2] == 5.0 * 2.0 + 50.0  # road<->connector approach edge, priced as road + half sea_port fee
    assert g[2][1] == 5.0 * 2.0 + 50.0
    assert g[2][3] == 8.0 * 3.0 + 50.0  # connector<->rail approach edge, priced as rail + half sea_port fee
    assert g[3][2] == 8.0 * 3.0 + 50.0


def test_compute_hub_type_ranges_classifies_by_originating_merge():
    # mirrors the real merge order: sea (base) -> road -> rail -> waterway -> air
    ranges = [
        journey.ModeRange(0, 10, "sea"),
        journey.ModeRange(10, 13, "connector"), journey.ModeRange(13, 20, "road"),
        journey.ModeRange(20, 23, "connector"), journey.ModeRange(23, 30, "rail"),
        journey.ModeRange(30, 35, "connector"), journey.ModeRange(35, 40, "waterway"),  # 3 port_coords + 2 inland-only
        journey.ModeRange(40, 42, "connector"), journey.ModeRange(42, 50, "air"),
    ]
    hub_types = journey._compute_hub_type_ranges(ranges, n_port_coords=3)

    def hub_type_of(idx):
        for r in hub_types:
            if r.start <= idx < r.end:
                return r.hub_type
        return None

    assert hub_type_of(11) == "sea_port"  # road-merge connector
    assert hub_type_of(21) == "sea_port"  # rail-merge connector
    assert hub_type_of(31) == "sea_port"  # waterway-merge connector, within the port_coords prefix (3 entries)
    assert hub_type_of(33) == "hub"  # waterway-merge connector, past the port_coords prefix (inland-only)
    assert hub_type_of(40) == "hub"  # air-merge connector
    assert hub_type_of(41) == "hub"


def test_edge_modes_and_km_round_trips_real_km_through_a_fee_bearing_approach_edge():
    """scale then decompose must recover the EXACT original real km through
    an approach edge, even though it now carries a nonzero fee - confirming
    the fee is correctly subtracted before dividing back out."""
    combined_km, ranges = _small_km_graph()
    hub_type_ranges = [journey.HubTypeRange(2, 3, "sea_port")]
    cost_factors = {
        "road": 2.0, "rail": 3.0, "sea": 1.0, "air": 1.0, "waterway": 1.0,
        "half_transfer_cost": {"sea_port": 50.0, "hub": 5.0},
    }
    scaled = journey.scale_combined_graph(combined_km, ranges, cost_factors, hub_type_ranges)
    edges = journey._edge_modes_and_km(scaled, [0, 1, 2, 3], ranges, cost_factors, hub_type_ranges)
    assert edges == [("road", 100.0), ("road", 5.0), ("rail", 8.0)]


def test_hub_crossing_collects_exactly_one_transfer_cost_regardless_of_hop_count():
    """Reproduces the real star topology confirmed against the live graph:
    a "center" connector (created by the first merge, e.g. road) has direct
    zero-weight edges to every later merge's "leaf" connector (rail,
    waterway, ...), never leaf-to-leaf directly. A road<->sea crossing (both
    approach the SAME center connector, 0 connector<->connector hops) and a
    rail<->waterway crossing (2 chained connector<->connector hops through
    the center) must collect the SAME, single transfer_cost - not
    double-counted for the 2-hop case, not missing for the 0-hop case."""
    cost_factors = {
        "road": 1.0, "rail": 1.0, "sea": 1.0, "air": 1.0, "waterway": 1.0,
        # half-fee 20.0 -> a full transfer_cost of 40.0 per crossing (2 approach edges x 20.0 each)
        "half_transfer_cost": {"sea_port": 20.0, "hub": 0.0},
    }
    # nodes: 0=sea, 1=center connector (sea_port), 2=road, 3=rail leaf connector (sea_port),
    # 4=rail, 5=waterway leaf connector (sea_port), 6=waterway
    graph = [
        {1: 10.0},                        # 0 sea
        {0: 10.0, 2: 1.0, 3: 0.0, 5: 0.0},  # 1 center connector: approach->sea, approach->road, transfer->rail leaf, transfer->waterway leaf
        {1: 1.0},                          # 2 road
        {1: 0.0, 4: 2.0},                  # 3 rail leaf connector: transfer->center, approach->rail
        {3: 2.0},                          # 4 rail
        {1: 0.0, 6: 3.0},                  # 5 waterway leaf connector: transfer->center, approach->waterway
        {5: 3.0},                          # 6 waterway
    ]
    nodes = [[0.0, i] for i in range(7)]
    combined_km = GeoGraph(graph=graph, nodes=nodes)
    mode_ranges = [
        journey.ModeRange(0, 1, "sea"), journey.ModeRange(1, 2, "connector"), journey.ModeRange(2, 3, "road"),
        journey.ModeRange(3, 4, "connector"), journey.ModeRange(4, 5, "rail"),
        journey.ModeRange(5, 6, "connector"), journey.ModeRange(6, 7, "waterway"),
    ]
    hub_type_ranges = [journey.HubTypeRange(1, 2, "sea_port"), journey.HubTypeRange(3, 4, "sea_port"),
                        journey.HubTypeRange(5, 6, "sea_port")]

    scaled = journey.scale_combined_graph(combined_km, mode_ranges, cost_factors, hub_type_ranges)
    component_of = journey.compute_components(scaled.graph_object.graph)

    # road<->sea: 0 connector<->connector hops (both approach node 1 directly)
    road_sea = journey.journey_for_pair(scaled, mode_ranges, component_of, 0.0, 2.0, 0.0, 0.0, cost_factors, hub_type_ranges)
    # rail<->waterway: 2 chained connector<->connector hops through the center
    rail_waterway = journey.journey_for_pair(scaled, mode_ranges, component_of, 0.0, 4.0, 0.0, 6.0, cost_factors, hub_type_ranges)

    assert road_sea["undecidable_reason"] is None
    assert rail_waterway["undecidable_reason"] is None
    road_sea_fee = road_sea["total_cost_eur_per_tonne"] - (road_sea["road_km"] + road_sea["sea_km"])
    rail_waterway_fee = rail_waterway["total_cost_eur_per_tonne"] - (rail_waterway["rail_km"] + rail_waterway["waterway_km"])
    assert road_sea_fee == pytest.approx(40.0)
    assert rail_waterway_fee == pytest.approx(40.0)


def _build_road_and_rail_alternatives(cost_factors):
    """Two parallel direct routes between the same physical start/end
    (0,0)<->(0,1): road at 100km real distance, rail at 170km. Under
    "general"-like factors (road=1.0, rail~0.667) road wins on cost
    (100*1.0=100 < 170*0.667=113.4); under "bulk"-like factors (road=1.0,
    rail=0.5) rail wins (170*0.5=85 < 100*1.0=100) - a genuine crossover
    driven purely by cost_factors, not real distance."""
    road_raw = _line_graph([(0.0, 0.0), (0.0, 1.0)], edge_km=100.0)
    rail_raw = _line_graph([(0.0, 0.0), (0.0, 1.0)], edge_km=170.0)
    road = network_graph.scale_geograph_weights(road_raw, cost_factors["road"])
    rail = network_graph.scale_geograph_weights(rail_raw, cost_factors["rail"])
    ranges = [journey.ModeRange(0, len(road.nodes), "road")]
    combined = road
    journey._do_merge(combined, rail, connection_nodes=[[0.0, 0.0], [0.0, 1.0]], other_mode="rail", ranges=ranges)
    component_of = journey.compute_components(combined.graph_object.graph)
    return combined, ranges, component_of


def test_cost_factors_changes_which_mode_wins():
    general_factors = {"road": 1.0, "rail": 2 / 3, "sea": 0.25, "air": 4.0, "waterway": 0.4}
    bulk_factors = {"road": 1.0, "rail": 0.5, "sea": 0.12, "air": 15.0, "waterway": 0.25}

    combined, ranges, component_of = _build_road_and_rail_alternatives(general_factors)
    general_result = journey.journey_for_pair(
        combined, ranges, component_of, 0.0, 0.0, 0.0, 1.0, cost_factors=general_factors
    )
    # under general-like factors road (100km) beats rail (170km) on cost
    assert general_result["road_km"] > 0 and general_result["rail_km"] == 0.0

    combined, ranges, component_of = _build_road_and_rail_alternatives(bulk_factors)
    bulk_result = journey.journey_for_pair(
        combined, ranges, component_of, 0.0, 0.0, 0.0, 1.0, cost_factors=bulk_factors
    )
    # the SAME two real routes, but bulk-like factors flip the cost winner to rail
    assert bulk_result["rail_km"] > 0 and bulk_result["road_km"] == 0.0


def test_cost_factors_none_reproduces_the_module_level_default():
    combined, ranges, component_of = _build_road_and_rail_alternatives(journey.COST_FACTORS)
    explicit = journey.journey_for_pair(
        combined, ranges, component_of, 0.0, 0.0, 0.0, 1.0, cost_factors=journey.COST_FACTORS
    )
    default = journey.journey_for_pair(combined, ranges, component_of, 0.0, 0.0, 0.0, 1.0)
    assert explicit == default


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


def test_cheaper_cost_network_is_chosen_over_shorter_real_distance():
    # A single shared hub connects a "road" leg and a "rail" leg, each
    # reaching the same destination area from slightly different points -
    # rail's real distance is longer but, once cost-scaled, cheaper (under
    # slow_ambient's low VOT, rail's much cheaper EUR/tkm dominates over its
    # slower speed), and should be the one the search actually uses.
    bulk_factors = config.PRODUCT_CLASSES["slow_ambient"]
    road_raw = _line_graph([(0.0, 0.0), (0.0, 1.0)], edge_km=100.0)  # hub -> road destination
    rail_raw = _line_graph([(0.0, 0.0), (0.0, 1.001)], edge_km=140.0)  # hub -> rail destination (still cheaper despite being longer)

    road = network_graph.scale_geograph_weights(road_raw, bulk_factors["road"])
    rail = network_graph.scale_geograph_weights(rail_raw, bulk_factors["rail"])

    ranges = [journey.ModeRange(0, len(road.nodes), "road")]
    combined = road
    # single hub, at the shared origin only (not both endpoints) - avoids a
    # degenerate second shortcut at the destination side.
    journey._do_merge(combined, rail, connection_nodes=[[0.0, 0.0]], other_mode="rail", ranges=ranges)
    component_of = journey.compute_components(combined.graph_object.graph)

    result = journey.journey_for_pair(
        combined, ranges, component_of, 0.0, 0.0, 0.0, 1.001, cost_factors=bulk_factors
    )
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
    assert journey.split_role_key("FR|cultivation") == ("FR", "cultivation", None)


def test_role_point_keys_round_trip_with_a_crop():
    key = journey.role_point_key("BR", "cultivation", "coffee")
    assert key == "BR|cultivation|coffee"
    assert journey.split_role_key(key) == ("BR", "cultivation", "coffee")
    # a falsy crop leaves the classic two-part key untouched
    assert journey.role_point_key("BR", "cultivation", None) == "BR|cultivation"


def test_build_role_points_makes_one_keyed_point_per_country_and_role():
    countries = [{"alpha_2": "AA"}, {"alpha_2": "BB"}]
    table = {(c, r): {"lat": 1.0, "lon": 2.0, "source": "raster_medoid"} for c in ("AA", "BB") for r in ("cultivation", "processing")}
    points = journey.build_role_points(countries, table)
    assert sorted(p["alpha_2"] for p in points) == ["AA|cultivation", "AA|processing", "BB|cultivation", "BB|processing"]
    assert all(p["country"] in ("AA", "BB") and p["source"] == "raster_medoid" for p in points)
    assert all(p["crop"] is None for p in points)


def _by_crop_fixture():
    countries = [{"alpha_2": "AA"}, {"alpha_2": "BB"}]
    table = {
        (c, r): {"lat": 1.0, "lon": 2.0, "source": "raster_medoid"}
        for c in ("AA", "BB") for r in ("cultivation", "processing", "consumption")
    }
    by_crop = {
        ("AA", "coffee"): {"lat": 10.0, "lon": 20.0, "source": "raster_medoid"},
        ("AA", "wheat"): {"lat": 3.0, "lon": 4.0, "source": "centroid_fallback"},
        ("BB", "coffee"): {"lat": 30.0, "lon": 40.0, "source": "raster_medoid"},
    }
    return countries, table, by_crop


def test_build_role_points_by_crop_replaces_the_all_crops_cultivation_point():
    countries, table, by_crop = _by_crop_fixture()
    points = journey.build_role_points(countries, table, by_crop)
    keys = [p["alpha_2"] for p in points]
    # cultivation is per-crop only (no plain "XX|cultivation" left), in country-major then
    # alphabetical-crop order; processing/consumption are unchanged single points per country
    assert keys == [
        "AA|consumption", "AA|cultivation|coffee", "AA|cultivation|wheat", "AA|processing",
        "BB|consumption", "BB|cultivation|coffee", "BB|processing",
    ]
    aa_coffee = next(p for p in points if p["alpha_2"] == "AA|cultivation|coffee")
    assert (aa_coffee["country"], aa_coffee["role"], aa_coffee["crop"]) == ("AA", "cultivation", "coffee")
    assert (aa_coffee["lat"], aa_coffee["lon"], aa_coffee["source"]) == (10.0, 20.0, "raster_medoid")
    assert next(p for p in points if p["alpha_2"] == "AA|cultivation|wheat")["source"] == "centroid_fallback"
    assert next(p for p in points if p["alpha_2"] == "AA|processing")["crop"] is None


def test_build_role_points_by_crop_skips_countries_the_crop_table_has_no_rows_for():
    countries, table, by_crop = _by_crop_fixture()
    del by_crop[("BB", "coffee")]
    points = journey.build_role_points(countries, table, by_crop)
    assert not any(p["alpha_2"].startswith("BB|cultivation") for p in points)
    assert {"BB|processing", "BB|consumption"} <= {p["alpha_2"] for p in points}


def test_role_leg_pairs_by_crop_multiply_only_the_cultivation_legs():
    countries, table, by_crop = _by_crop_fixture()
    points = journey.build_role_points(countries, table, by_crop)
    pairs = journey.role_leg_pairs(points)
    by_leg = {}
    for a, b in pairs:
        by_leg.setdefault((a["role"], b["role"]), []).append((a["alpha_2"], b["alpha_2"]))
    # cultivation legs: 3 crop points (2 in AA, 1 in BB) x the OTHER country's single point
    assert len(by_leg[("cultivation", "processing")]) == 3
    assert len(by_leg[("cultivation", "consumption")]) == 3
    assert ("AA|cultivation|coffee", "BB|processing") in by_leg[("cultivation", "processing")]
    assert ("BB|cultivation|coffee", "AA|consumption") in by_leg[("cultivation", "consumption")]
    # processing->consumption never involves cultivation: unchanged (2 countries -> 2 ordered pairs)
    assert len(by_leg[("processing", "consumption")]) == 2
    # each crop point is its own origin task, carrying BOTH legs' destinations
    tasks = {o["alpha_2"]: len(d) for o, d in journey._group_pairs_by_origin(pairs)}
    assert tasks["AA|cultivation|coffee"] == 2 and tasks["AA|cultivation|wheat"] == 2


def test_by_crop_fallback_points_collapse_onto_one_tree_via_node_clustering():
    # coffee and wheat in AA both fell back to AA's centroid: identical coordinates, so the
    # same graph node - they must share one cluster (one shortest-path tree), while a
    # genuinely different crop medoid stays in its own cluster.
    combined = GeoGraph(graph=[{1: 10.0}, {0: 10.0, 2: 10.0}, {1: 10.0}], nodes=[[0.0, 0.0], [0.0, 1.0], [0.0, 2.0]])
    ranges = [journey.ModeRange(0, 3, "road")]
    road_kdtree = journey.build_mode_kdtree(combined, ranges, "road", journey.compute_components(combined.graph_object.graph))
    countries = [{"alpha_2": "AA"}, {"alpha_2": "BB"}]
    table = {
        ("AA", "cultivation"): {"lat": 0.0, "lon": 0.0, "source": "raster_medoid"},
        ("AA", "processing"): {"lat": 0.0, "lon": 0.0, "source": "raster_medoid"},
        ("BB", "processing"): {"lat": 0.0, "lon": 2.0, "source": "raster_medoid"},
        ("BB", "consumption"): {"lat": 0.0, "lon": 2.0, "source": "raster_medoid"},
    }
    by_crop = {
        ("AA", "coffee"): {"lat": 0.0, "lon": 0.0, "source": "centroid_fallback"},
        ("AA", "wheat"): {"lat": 0.0, "lon": 0.0, "source": "centroid_fallback"},
        ("AA", "rice"): {"lat": 0.0, "lon": 1.9, "source": "raster_medoid"},
    }
    points = journey.build_role_points(countries, table, by_crop)
    pairs = journey.role_leg_pairs(points)
    node_index = journey._build_country_node_index(
        combined, ranges, journey.compute_components(combined.graph_object.graph), road_kdtree, points
    )

    clusters = dict(journey._cluster_origin_groups_by_node(journey._group_pairs_by_origin(pairs), node_index))
    sizes = {node: sorted(o["alpha_2"] for o, _ in group) for node, group in clusters.items()}
    # both fallback crops share node 0's cluster (one tree) - as does AA's processing point, which
    # also sits at the centroid; the genuinely different rice medoid snaps to node 2 on its own
    assert {"AA|cultivation|coffee", "AA|cultivation|wheat"} <= set(sizes[0])
    assert "AA|cultivation|rice" not in sizes[0]
    assert sizes[2] == ["AA|cultivation|rice"]


def test_prepare_role_run_with_cultivation_by_crop_routes_per_crop_points(monkeypatch):
    combined = GeoGraph(graph=[{1: 10.0}, {0: 10.0, 2: 10.0}, {1: 10.0}], nodes=[[0.0, 0.0], [0.0, 1.0], [0.0, 2.0]])
    ranges = [journey.ModeRange(0, 3, "road")]
    component_of = journey.compute_components(combined.graph_object.graph)
    monkeypatch.setattr(journey, "load_or_build_combined_graph", lambda *a, **k: (combined, ranges, component_of, []))
    countries = [{"alpha_2": "AA", "lat": 0.0, "lon": 0.0}, {"alpha_2": "BB", "lat": 0.0, "lon": 2.0}]
    table = {
        (c, r): {"lat": 0.0, "lon": 0.0 if c == "AA" else 2.0, "source": "raster_medoid"}
        for c in ("AA", "BB") for r in ("cultivation", "processing", "consumption")
    }
    by_crop = {
        ("AA", "coffee"): {"lat": 0.0, "lon": 0.0, "source": "raster_medoid"},
        ("BB", "coffee"): {"lat": 0.0, "lon": 2.0, "source": "raster_medoid"},
    }

    points, pairs, replaced = journey.prepare_role_run(countries, table, [], [], cultivation_by_crop=by_crop)

    assert replaced == []
    assert {p["alpha_2"] for p in points if p["role"] == "cultivation"} == {"AA|cultivation|coffee", "BB|cultivation|coffee"}
    origins = {a["alpha_2"] for a, _ in pairs}
    assert "AA|cultivation|coffee" in origins and "AA|cultivation" not in origins

    # without cultivation_by_crop the classic single all-crops point is used, exactly as before
    classic_points, _, _ = journey.prepare_role_run(countries, table, [], [])
    assert {p["alpha_2"] for p in classic_points if p["role"] == "cultivation"} == {"AA|cultivation", "BB|cultivation"}


def test_role_leg_pairs_are_ordered_between_country_only_and_grouped_by_origin():
    pairs = journey.role_leg_pairs(_role_points())
    # 3 legs between different roles x 3 origin countries x 2 other countries,
    # plus P->P once per unordered country pair (3)
    assert len(pairs) == 3 * 3 * 2 + 3
    assert len(pairs) == journey.expected_role_pair_count(3)
    assert all(a["country"] != b["country"] for a, b in pairs)
    assert {(a["role"], b["role"]) for a, b in pairs} == set(config.ROLE_LEGS)
    # cultivation appears as an origin in two legs (C->P, C->U): one task per origin point
    tasks = journey._group_pairs_by_origin(pairs)
    by_origin = {origin["alpha_2"]: len(dests) for origin, dests in tasks}
    assert by_origin["AA|cultivation"] == 4  # processing + consumption of BB and CC
    assert by_origin["AA|processing"] == 4  # consumption of BB and CC, processing of BB and CC
    assert by_origin["CC|processing"] == 2  # consumption of AA and BB; P->P already covered from AA and BB
    assert "AA|consumption" not in by_origin  # consumption is never an origin


def test_role_leg_pairs_same_role_leg_is_one_direction_only():
    pairs = journey.role_leg_pairs(_role_points(), legs=(("processing", "processing"),))
    keys = {(a["country"], b["country"]) for a, b in pairs}
    assert keys == {("AA", "BB"), ("AA", "CC"), ("BB", "CC")}


def test_expected_role_pair_count():
    n = 246
    assert journey.expected_role_pair_count(n, legs=(("cultivation", "processing"),)) == n * (n - 1)
    assert journey.expected_role_pair_count(n, legs=(("processing", "processing"),)) == n * (n - 1) // 2
    assert journey.expected_role_pair_count(n) == 3 * n * (n - 1) + n * (n - 1) // 2


def test_cluster_origin_groups_by_node_merges_colliding_origins():
    # AA|cultivation|corn and AA|cultivation|wheat both fell back to the
    # SAME node (5) - e.g. both crops had too few weighted raster cells in
    # AA, so both fell back to AA's centroid, which snaps to the identical
    # graph node. BB|cultivation|corn snaps to a distinct node (9).
    node_index = {
        "AA|cultivation|corn": journey.PointSnap(5, 50, 0.0, 0.0, 0.0),
        "AA|cultivation|wheat": journey.PointSnap(5, 51, 0.0, 0.0, 0.0),
        "BB|cultivation|corn": journey.PointSnap(9, 90, 0.0, 0.0, 0.0),
    }
    origin_groups = [
        ({"alpha_2": "AA|cultivation|corn"}, ["d1", "d2"]),
        ({"alpha_2": "AA|cultivation|wheat"}, ["d3"]),
        ({"alpha_2": "BB|cultivation|corn"}, ["d4"]),
    ]

    clusters = journey._cluster_origin_groups_by_node(origin_groups, node_index)

    assert len(clusters) == 2
    by_node = dict(clusters)
    assert len(by_node[5]) == 2  # both AA cultivation points, sharing node 5
    assert {g[0]["alpha_2"] for g in by_node[5]} == {"AA|cultivation|corn", "AA|cultivation|wheat"}
    assert len(by_node[9]) == 1
    assert by_node[9][0][0]["alpha_2"] == "BB|cultivation|corn"


def test_compute_all_journeys_produces_correct_results_for_colliding_origins(tmp_path, monkeypatch):
    """Integration check: two DIFFERENT origin points that snap to the SAME
    graph node (simulating two role points that both fell back to one
    country's centroid) must still each get their own correctly-labeled,
    correctly-computed result when routed through compute_all_journeys's
    clustering - proving the node-sharing optimization doesn't corrupt or
    conflate distinct point identities."""
    combined = GeoGraph(graph=[{1: 10.0}, {0: 10.0}], nodes=[[0.0, 0.0], [0.0, 1.0]])
    mode_ranges = [journey.ModeRange(0, 2, "road")]
    component_of = journey.compute_components(combined.graph_object.graph)
    monkeypatch.setattr(
        journey, "load_or_build_combined_graph",
        lambda *a, **k: (combined, mode_ranges, component_of, []),
    )

    origin_a = {"alpha_2": "AA|cultivation|corn", "lat": 0.0, "lon": 0.0}
    origin_b = {"alpha_2": "AA|cultivation|wheat", "lat": 0.0, "lon": 0.0}  # same coords -> same node as origin_a
    dest = {"alpha_2": "BB", "lat": 0.0, "lon": 1.0}
    pairs = [(origin_a, dest), (origin_b, dest)]

    jsonl_path = tmp_path / "out.jsonl"
    journey.compute_all_journeys(
        [origin_a, origin_b, dest], ports_list=[], airports_list=[],
        resume=False, use_graph_cache=False, workers=1, pairs=pairs, jsonl_path=jsonl_path,
        cost_factors=_IDENTITY_COST_FACTORS,
    )

    records = [json.loads(line) for line in jsonl_path.read_text(encoding="utf-8").splitlines()]
    by_from = {r["from"]: r for r in records}
    assert set(by_from) == {"AA|cultivation|corn", "AA|cultivation|wheat"}
    assert by_from["AA|cultivation|corn"]["to"] == "BB"
    assert by_from["AA|cultivation|wheat"]["to"] == "BB"
    assert by_from["AA|cultivation|corn"]["road_km"] == by_from["AA|cultivation|wheat"]["road_km"] == 10.0
    assert by_from["AA|cultivation|corn"]["undecidable_reason"] is None
    assert by_from["AA|cultivation|wheat"]["undecidable_reason"] is None


def test_cluster_eviction_does_not_leak_into_a_later_unrelated_cluster():
    """A cluster's deferred (once-per-cluster, not once-per-origin-point)
    eviction must not corrupt or short-circuit an entirely different,
    later cluster's own tree build."""
    star = GeoGraph(
        graph=[{1: 100.0, 2: 100.0}, {0: 100.0}, {0: 100.0}],
        nodes=[[0.0, 0.0], [0.0, 1.0], [0.0, 2.0]],
    )
    ranges = [journey.ModeRange(0, 3, "road")]
    component_of = journey.compute_components(star.graph_object.graph)
    cache = star.graph_object.get_cache()

    # cluster A: origin at node 0 - query, then evict (as
    # _compute_journeys_for_node_cluster does once the whole cluster's
    # destinations are done).
    result_a = journey.journey_for_pair(
        star, ranges, component_of, 0.0, 0.0, 0.0, 1.0, cost_factors=_IDENTITY_COST_FACTORS
    )
    assert cache[0] != 0
    journey._evict_origin_cache(star, 0)
    assert cache[0] == 0

    # cluster B: a completely different origin node - must still build its
    # own correct, fresh tree, unaffected by cluster A's eviction.
    result_b = journey.journey_for_pair(
        star, ranges, component_of, 0.0, 2.0, 0.0, 0.0, cost_factors=_IDENTITY_COST_FACTORS
    )
    assert cache[2] != 0
    assert result_b["road_km"] == result_a["road_km"] == 100.0  # both a 100km edge into node 0, symmetric graph


def _pt(alpha_2, country, role, lat, lon, crop=None, source="raster_medoid"):
    return {"alpha_2": alpha_2, "country": country, "role": role, "crop": crop, "lat": lat, "lon": lon, "source": source}


def test_dedupe_points_by_coordinates_collapses_fallbacks_and_keeps_distinct_points():
    points = [
        _pt("AA|cultivation|coffee", "AA", "cultivation", 1.0, 2.0, "coffee", "centroid_fallback"),
        _pt("AA|cultivation|rice", "AA", "cultivation", 5.0, 6.0, "rice"),  # a real, distinct medoid
        _pt("AA|cultivation|wheat", "AA", "cultivation", 1.0, 2.0, "wheat", "centroid_fallback"),
        _pt("AA|cultivation|yam", "AA", "cultivation", 1.0000000001, 2.0, "yam", "centroid_fallback"),  # < 6 decimals apart
    ]
    unique, alias = journey.dedupe_points_by_coordinates(points)
    assert [p["alpha_2"] for p in unique] == ["AA|cultivation|coffee", "AA|cultivation|rice"]
    assert alias == {"AA|cultivation|wheat": "AA|cultivation|coffee", "AA|cultivation|yam": "AA|cultivation|coffee"}
    # deterministic: the same input always picks the same canonical point
    assert journey.dedupe_points_by_coordinates(points) == (unique, alias)


def test_dedupe_keeps_same_coordinate_points_of_different_country_or_role_apart():
    points = [
        _pt("AA|cultivation|coffee", "AA", "cultivation", 1.0, 2.0, "coffee"),
        _pt("BB|cultivation|coffee", "BB", "cultivation", 1.0, 2.0, "coffee"),  # same spot, other country
        _pt("AA|processing", "AA", "processing", 1.0, 2.0),  # same spot, other role
    ]
    unique, alias = journey.dedupe_points_by_coordinates(points)
    assert len(unique) == 3 and alias == {}


def test_sharded_writer_routes_each_record_to_its_own_file(tmp_path):
    with journey._ShardedJsonlWriter(lambda r: tmp_path / f"{r['from'][:2]}.jsonl", batch_size=2) as out:
        out.write({"from": "AA|cultivation|coffee", "to": "BB|processing"})
        out.write({"from": "BB|cultivation|coffee", "to": "AA|processing"})
        out.write({"from": "AA|cultivation|rice", "to": "BB|processing"})
    assert out.n_written == 3
    aa = [json.loads(line) for line in (tmp_path / "AA.jsonl").read_text().splitlines()]
    bb = [json.loads(line) for line in (tmp_path / "BB.jsonl").read_text().splitlines()]
    assert [r["from"] for r in aa] == ["AA|cultivation|coffee", "AA|cultivation|rice"]
    assert [r["from"] for r in bb] == ["BB|cultivation|coffee"]


def test_point_aliases_round_trip_and_merge_across_runs(tmp_path):
    assert journey.load_point_aliases(tmp_path) == ({}, [])
    journey.write_point_aliases(tmp_path, {"AA|cultivation|wheat": "AA|cultivation|coffee"}, ["AA|cultivation|rice"])
    # a later run over a different crop subset must not erase what the first one wrote
    journey.write_point_aliases(tmp_path, {"BB|cultivation|yam": "BB|cultivation|oat"}, ["BB|cultivation|rice"])
    alias, replaced = journey.load_point_aliases(tmp_path)
    assert alias == {"AA|cultivation|wheat": "AA|cultivation|coffee", "BB|cultivation|yam": "BB|cultivation|oat"}
    assert replaced == ["AA|cultivation|rice", "BB|cultivation|rice"]


def _crop_run_fixture():
    """Road line n0..n3 at lon 0..3. AA: coffee (real) + wheat (fallback, same coordinate as coffee)."""
    combined = GeoGraph(
        graph=[{1: 100.0}, {0: 100.0, 2: 100.0}, {1: 100.0, 3: 100.0}, {2: 100.0}],
        nodes=[[0.0, 0.0], [0.0, 1.0], [0.0, 2.0], [0.0, 3.0]],
    )
    ranges = [journey.ModeRange(0, 4, "road")]
    component_of = journey.compute_components(combined.graph_object.graph)
    countries = [{"alpha_2": "AA", "lat": 0.0, "lon": 0.0}, {"alpha_2": "BB", "lat": 0.0, "lon": 3.0}]
    table = {
        ("AA", "cultivation"): {"lat": 0.0, "lon": 0.0, "source": "raster_medoid"},
        ("BB", "cultivation"): {"lat": 0.0, "lon": 3.0, "source": "raster_medoid"},
        ("AA", "processing"): {"lat": 0.0, "lon": 1.0, "source": "raster_medoid"},
        ("BB", "processing"): {"lat": 0.0, "lon": 2.0, "source": "raster_medoid"},
        ("AA", "consumption"): {"lat": 0.0, "lon": 1.0, "source": "raster_medoid"},
        ("BB", "consumption"): {"lat": 0.0, "lon": 3.0, "source": "raster_medoid"},
    }
    by_crop = {
        ("AA", "coffee"): {"lat": 0.0, "lon": 0.0, "source": "raster_medoid"},
        ("AA", "wheat"): {"lat": 0.0, "lon": 0.0, "source": "centroid_fallback"},
        ("BB", "coffee"): {"lat": 0.0, "lon": 3.0, "source": "raster_medoid"},
    }
    return combined, ranges, component_of, countries, table, by_crop


def test_prepare_role_crop_run_dedupes_fallbacks_and_can_restrict_to_crops(monkeypatch):
    combined, ranges, component_of, countries, table, by_crop = _crop_run_fixture()
    monkeypatch.setattr(journey, "load_or_build_combined_graph", lambda *a, **k: (combined, ranges, component_of, []))

    origins, destinations, alias, replaced = journey.prepare_role_crop_run(countries, table, by_crop, [], [])
    assert sorted(p["alpha_2"] for p in origins) == ["AA|cultivation|coffee", "BB|cultivation|coffee"]
    assert alias == {"AA|cultivation|wheat": "AA|cultivation|coffee"}  # wheat fell back onto coffee's coordinate
    assert sorted(p["alpha_2"] for p in destinations) == ["AA|consumption", "AA|processing", "BB|consumption", "BB|processing"]
    assert replaced == []

    origins, _, alias, _ = journey.prepare_role_crop_run(countries, table, by_crop, [], [], crops=["wheat"])
    assert [p["alpha_2"] for p in origins] == ["AA|cultivation|wheat"] and alias == {}

    with pytest.raises(ValueError, match="unknown crop"):
        journey.prepare_role_crop_run(countries, table, by_crop, [], [], crops=["quinoa"])


def test_crop_role_shards_build_one_shard_per_origin_country_with_only_its_pairs(tmp_path):
    _, _, _, countries, table, by_crop = _crop_run_fixture()
    points = journey.build_role_points(countries, table, by_crop)
    origins = [p for p in points if p["role"] == "cultivation"]
    destinations = [p for p in points if p["role"] in ("processing", "consumption")]

    shards, total = journey.crop_role_shards(origins, destinations, tmp_path)

    assert [path.name for path, _ in shards] == ["AA.jsonl", "BB.jsonl"]
    # AA has 2 crop origins x the 2 destinations in BB; BB has 1 origin x the 2 destinations in AA
    assert total == 2 * 2 + 1 * 2
    aa_pairs = shards[0][1]()
    assert len(aa_pairs) == 4 and all(a["country"] == "AA" and b["country"] == "BB" for a, b in aa_pairs)
    assert {(a["role"], b["role"]) for a, b in aa_pairs} == set(config.CROP_ROLE_LEGS)


def test_compute_all_journeys_sharded_writes_per_country_checkpoints_and_resumes(tmp_path, monkeypatch):
    combined, ranges, component_of, countries, table, by_crop = _crop_run_fixture()
    monkeypatch.setattr(journey, "load_or_build_combined_graph", lambda *a, **k: (combined, ranges, component_of, []))
    origins, destinations, alias, _ = journey.prepare_role_crop_run(countries, table, by_crop, [], [])
    shards, total = journey.crop_role_shards(origins, destinations, tmp_path)

    def run(resume):
        journey.compute_all_journeys(
            origins + destinations, [], [], resume=resume, use_graph_cache=False, workers=1, shards=shards,
            shard_path_for=lambda record: journey.crop_shard_path(tmp_path, record), total_pairs=total,
            cost_factors=_IDENTITY_COST_FACTORS,
        )

    run(resume=False)

    def records(name):
        return [json.loads(line) for line in (tmp_path / name).read_text().splitlines()]

    aa, bb = records("AA.jsonl"), records("BB.jsonl")
    assert sorted((r["from"], r["to"]) for r in aa) == [
        ("AA|cultivation|coffee", "BB|consumption"), ("AA|cultivation|coffee", "BB|processing"),
    ]
    assert {r["from"] for r in bb} == {"BB|cultivation|coffee"}
    # AA coffee at lon 0 -> BB processing at lon 2: two 100 km road edges, and every record sits in its origin's shard
    assert next(r for r in aa if r["to"] == "BB|processing")["road_km"] == 200.0
    assert all(r["from"].startswith("AA") for r in aa) and all(r["from"].startswith("BB") for r in bb)
    assert "AA|cultivation|wheat" not in {r["from"] for r in aa}  # aliased fallback crop is never routed on its own

    # resume: everything is already checkpointed, so nothing is recomputed or duplicated
    run(resume=True)
    assert len(records("AA.jsonl")) == 2 and len(records("BB.jsonl")) == 2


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
    out, replaced = journey.replace_unroutable_points(points, countries, combined, ranges, road_kdtree, component_of)
    assert replaced == ["AA|cultivation"]
    assert (out[0]["lat"], out[0]["lon"], out[0]["source"]) == (0.5, 10.2, "centroid_fallback_network")
    assert (out[1]["lat"], out[1]["lon"]) == (0.5, 10.4)
    assert (out[2]["lat"], out[2]["lon"]) == (0.0, 0.0)


def test_road_runs_are_maximal_stretches_ended_by_any_other_mode():
    edges = [("road", 300.0), ("transfer", 0.1), ("road", 200.0), ("sea", 1000.0), ("road", 900.0), ("rail", 50.0), ("road", 40.0)]
    assert journey.road_runs(edges) == [500.0, 900.0, 40.0]
    assert journey.road_runs([("sea", 10.0)]) == []


def test_road_free_rebate_covers_the_free_distance_of_each_run_separately():
    factors = {"road_free_km": 780.0, "road_rebate_per_km": 0.1}
    # a 300 km run (all free) + a 1,560 km run (780 free): 0.1 * (300 + 780)
    assert journey.road_free_rebate([("road", 300.0), ("sea", 5.0), ("road", 1560.0)], factors) == pytest.approx(108.0)
    assert journey.road_free_rebate([("road", 300.0)], {}) == 0.0  # no rule in the bundle


def _road_rule_factors():
    return {**_IDENTITY_COST_FACTORS, "road_long": 2.0, "road_free_km": 780.0, "road_rebate_per_km": 1.0}


def _road_pair_cost(km):
    combined = GeoGraph(graph=[{1: km * 2.0}, {0: km * 2.0}], nodes=[[0.0, 0.0], [0.0, 10.0]])  # priced at road_long
    ranges = [journey.ModeRange(0, 2, "road")]
    component_of = journey.compute_components(combined.graph_object.graph)
    return journey.journey_for_pair(combined, ranges, component_of, 0.0, 0.0, 0.0, 10.0, cost_factors=_road_rule_factors())


def test_short_road_run_costs_the_short_haul_rate_and_long_run_gets_only_the_free_rebate():
    short = _road_pair_cost(500.0)
    assert short["road_km"] == 500.0  # real km recovered through the long-haul rate
    assert short["total_cost_eur_per_tonne"] == pytest.approx(500.0)  # 500 x short-haul 1.0: all inside the free distance
    long_ = _road_pair_cost(1560.0)
    assert long_["road_km"] == 1560.0
    # 780 km at the short-haul rate (1.0) + 780 km at the long-haul rate (2.0)
    assert long_["total_cost_eur_per_tonne"] == pytest.approx(780.0 + 780.0 * 2.0)


def test_scale_combined_graph_prices_road_edges_at_the_long_haul_rate():
    combined_km = GeoGraph(graph=[{1: 100.0}, {0: 100.0}], nodes=[[0.0, 0.0], [0.0, 1.0]])
    ranges = [journey.ModeRange(0, 2, "road")]
    scaled = journey.scale_combined_graph(combined_km, ranges, _road_rule_factors())
    assert scaled.graph_object.graph[0][1] == 200.0


def _air_factors(fixed=50.0):
    return {**_IDENTITY_COST_FACTORS, "air": 2.0, "air_fixed": fixed}


def test_air_edges_carry_a_fixed_cost_per_flight_leg_and_unscale_back_to_real_km():
    combined_km = GeoGraph(graph=[{1: 100.0}, {0: 100.0}], nodes=[[0.0, 0.0], [0.0, 1.0]])
    ranges = [journey.ModeRange(0, 2, "air")]
    scaled = journey.scale_combined_graph(combined_km, ranges, _air_factors())
    assert scaled.graph_object.graph[0][1] == 100.0 * 2.0 + 50.0
    assert journey._edge_modes_and_km(scaled, [0, 1], ranges, _air_factors()) == [("air", 100.0)]
    # a bundle without air_fixed prices air exactly as before
    plain = journey.scale_combined_graph(combined_km, ranges, {**_IDENTITY_COST_FACTORS, "air": 2.0})
    assert plain.graph_object.graph[0][1] == 200.0


def test_air_approach_edges_are_not_flights_and_carry_no_fixed_cost():
    # node 0 = air, node 1 = the hub's connector: an approach edge, never a flight
    combined_km = GeoGraph(graph=[{1: 5.0}, {0: 5.0}], nodes=[[0.0, 0.0], [0.0, 0.05]])
    ranges = [journey.ModeRange(0, 1, "air"), journey.ModeRange(1, 2, "connector")]
    scaled = journey.scale_combined_graph(combined_km, ranges, _air_factors())
    assert scaled.graph_object.graph[0][1] == 5.0 * 2.0
    assert journey._edge_modes_and_km(scaled, [0, 1], ranges, _air_factors()) == [("air", 5.0)]


def _three_airports(direct_km):
    combined_km = GeoGraph(
        graph=[{1: 100.0, 2: direct_km}, {0: 100.0, 2: 100.0}, {0: direct_km, 1: 100.0}],
        nodes=[[0.0, 0.0], [0.0, 1.0], [0.0, 2.0]],
    )
    ranges = [journey.ModeRange(0, 3, "air")]
    scaled = journey.scale_combined_graph(combined_km, ranges, _air_factors())
    component_of = journey.compute_components(scaled.graph_object.graph)
    return scaled, ranges, component_of


def test_a_direct_flight_pays_one_leg_cost_and_a_chain_pays_one_per_leg():
    # direct 200 km leg: 200*2 + 50 = 450 beats the 2-leg chain 2*(100*2 + 50) = 500
    scaled, ranges, component_of = _three_airports(200.0)
    direct = journey.journey_for_pair(scaled, ranges, component_of, 0.0, 0.0, 0.0, 2.0, cost_factors=_air_factors())
    assert direct["air_km"] == 200.0 and direct["total_cost_eur_per_tonne"] == pytest.approx(450.0)
    # a much longer direct edge (260 km: 570) loses to the chain, which is charged per landing
    scaled, ranges, component_of = _three_airports(260.0)
    chain = journey.journey_for_pair(scaled, ranges, component_of, 0.0, 0.0, 0.0, 2.0, cost_factors=_air_factors())
    assert chain["air_km"] == 200.0 and chain["total_cost_eur_per_tonne"] == pytest.approx(500.0)


# --- point snap, approach pricing, hub connector caps ---


def _two_road_fragments():
    """Main road network: nodes 0-1 (~111 km apart on the equator at lon 10-11).
    Node 2 is a one-node ROAD fragment far from everything; the rail node 3 sits
    right next to the query point but is an isolated rail fragment (like Georgia's
    or Angola's), and rail nodes 4-5 are a rail pair away from the point."""
    combined = GeoGraph(
        graph=[{1: 111.0}, {0: 111.0}, {}, {}, {5: 50.0}, {4: 50.0}],
        nodes=[[0.0, 10.0], [0.0, 11.0], [40.0, 40.0], [0.0, 9.9], [30.0, 30.0], [30.0, 31.0]],
    )
    ranges = [journey.ModeRange(0, 3, "road"), journey.ModeRange(3, 6, "rail")]
    component_of = journey.compute_components(combined.graph_object.graph)
    road_kdtree = journey.build_mode_kdtree(combined, ranges, "road", component_of)
    return combined, ranges, component_of, road_kdtree


def test_snap_point_prefers_a_road_node_of_the_main_network_over_a_nearer_rail_fragment():
    combined, ranges, component_of, road_kdtree = _two_road_fragments()

    snap = journey.snap_point(combined, ranges, component_of, road_kdtree, 0.0, 9.85)

    assert combined.geokdtree.closest_idx(point=(0.0, 9.85)) == 3  # any-mode nearest: the rail fragment
    assert snap.node_idx == 0 == snap.road_idx  # snapped onto the main road node ~16 km away instead
    assert (snap.lat, snap.lon) == (0.0, 10.0)
    assert snap.approach_km == pytest.approx(16.7 * config.CONNECTOR_CIRCUITY, rel=0.02)


def test_snap_point_keeps_a_main_road_node_and_refuses_a_road_beyond_the_cap():
    combined, ranges, component_of, road_kdtree = _two_road_fragments()

    on_road = journey.snap_point(combined, ranges, component_of, road_kdtree, 0.0, 10.02)
    assert on_road.node_idx == 0 and on_road.approach_km < 5

    # ~3,300 km from the main road network: beyond the cap the any-mode node is kept
    far = journey.snap_point(combined, ranges, component_of, road_kdtree, 30.0, 30.5)
    assert far.node_idx in (4, 5) and far.node_idx != far.road_idx


def test_snap_cap_shrinks_with_the_country_area_but_never_below_the_floor():
    assert journey.snap_cap_km(None) == config.MAX_SNAP_APPROACH_KM
    assert journey.snap_cap_km(8_500_000) == config.MAX_SNAP_APPROACH_KM  # big country: flat cap
    assert journey.snap_cap_km(328) == pytest.approx(config.SNAP_AREA_FACTOR * 328 ** 0.5)  # Bonaire-sized
    assert journey.snap_cap_km(1) == config.SNAP_MIN_KM  # floor


def test_snap_point_area_guard_stops_a_tiny_island_snapping_across_the_water():
    combined, ranges, component_of, road_kdtree = _two_road_fragments()
    # ~90 km from the road node: inside the flat cap, outside the cap of a 100 km2 island
    point = (0.0, 9.19)
    assert journey.snap_point(combined, ranges, component_of, road_kdtree, *point).node_idx == 0
    guarded = journey.snap_point(combined, ranges, component_of, road_kdtree, *point, area_km2=100)
    assert guarded.node_idx == 3  # keeps the any-mode node (here the rail fragment)


def test_pair_result_includes_the_approach_legs_priced_as_road():
    combined, ranges, component_of, road_kdtree = _two_road_fragments()

    result = journey.journey_for_pair_with_road_fallback(
        combined, ranges, component_of, road_kdtree, 0.0, 9.85, 0.0, 11.05, cost_factors=_IDENTITY_COST_FACTORS
    )

    start = journey.snap_point(combined, ranges, component_of, road_kdtree, 0.0, 9.85).approach_km
    end = journey.snap_point(combined, ranges, component_of, road_kdtree, 0.0, 11.05).approach_km
    assert result["undecidable_reason"] is None
    assert result["mode_sequence"] == "road"
    assert result["road_km"] == pytest.approx(111.0 + start + end, abs=0.2)
    assert result["total_km"] == pytest.approx(111.0 + start + end, abs=0.2)
    # search cost 111 plus the approach at the (identity) road rate: cost tracks km
    assert result["total_cost_eur_per_tonne"] == pytest.approx(111.0 + start + end, abs=0.2)


def test_with_approach_writes_road_only_for_an_approach_worth_listing():
    base = {
        "mode_sequence": "sea", "road_km": 0.0, "rail_km": 0.0, "sea_km": 500.0, "air_km": 0.0,
        "waterway_km": 0.0, "transfer_km": 0.0, "total_km": 500.0, "total_cost_eur_per_tonne": 100.0,
        "undecidable_reason": None,
    }
    out = journey._with_approach(base, 30.0, 0.4, _IDENTITY_COST_FACTORS)
    assert out["mode_sequence"] == "road,sea"  # 30 km listed, 0.4 km not
    assert out["road_km"] == 30.4 and out["total_km"] == 530.4
    assert out["total_cost_eur_per_tonne"] == 130.4

    already_road = journey._with_approach({**base, "mode_sequence": "road,sea"}, 30.0, 0.0, _IDENTITY_COST_FACTORS)
    assert already_road["mode_sequence"] == "road,sea"

    undecidable = {**base, "undecidable_reason": "no_path"}
    assert journey._with_approach(undecidable, 30.0, 30.0, _IDENTITY_COST_FACTORS) is undecidable


def _hub_graph():
    """Ranges: road 0-2, connector 2-4, rail 4-6, air 6-7. Connector 2 sits at a port
    ~1,110 km (weight 1,332 = x1.2) from a road node and 5 km (weight 6) from a rail
    node; connector 3 has a short road link; connectors 2-3 are joined by a transfer edge."""
    graph = [
        {1: 10.0, 3: 12.0},  # road 0
        {0: 10.0, 2: 1332.0},  # road 1
        {1: 1332.0, 4: 6.0, 3: 0.0, 6: 0.0},  # connector 2
        {0: 12.0, 2: 0.0},  # connector 3
        {2: 6.0, 5: 40.0},  # rail 4
        {4: 40.0},  # rail 5
        {2: 0.0},  # air 6
    ]
    nodes = [[0.0, 0.0], [0.0, 0.1], [10.0, 10.0], [0.0, 0.05], [10.0, 10.04], [10.0, 10.4], [10.0, 10.0]]
    ranges = [
        journey.ModeRange(0, 2, "road"), journey.ModeRange(2, 4, "connector"),
        journey.ModeRange(4, 6, "rail"), journey.ModeRange(6, 7, "air"),
    ]
    return graph, nodes, ranges


def test_prune_long_connector_edges_removes_only_over_cap_connector_edges():
    graph, _nodes, ranges = _hub_graph()

    removed = journey.prune_long_connector_edges(graph, ranges, {"road": 150, "rail": 50})

    assert removed == {"road": 1}
    assert 1 not in graph[2] and 2 not in graph[1]  # the 1,110 km road link, both directions
    assert graph[2][4] == 6.0  # short rail link kept
    assert graph[3][0] == 12.0  # short road link kept
    assert graph[2][3] == 0.0 and graph[2][6] == 0.0  # transfer and air edges untouched
    assert graph[0][1] == 10.0  # same-mode network edges untouched


def test_prune_long_connector_edges_leaves_uncapped_modes_alone():
    graph, _nodes, ranges = _hub_graph()
    assert journey.prune_long_connector_edges(graph, ranges, {"rail": 1}) == {"rail": 1}
    assert graph[2][1] == 1332.0  # road not in caps: not pruned


def _fake_build(calls, graph_factory):
    def build(ports, airports, inland, connector_caps=None, ferry_network=None):
        calls.append(connector_caps)
        graph, nodes, ranges = graph_factory()
        return GeoGraph(graph=graph, nodes=nodes), ranges, journey.compute_components(graph), []
    return build


def _write_cache(cache, fingerprint):
    import pickle

    graph, nodes, ranges = _hub_graph()
    entry = {"graph": graph, "nodes": nodes, "mode_ranges": ranges,
             "component_of": journey.compute_components(graph), "hub_type_ranges": []}
    if fingerprint is not None:
        entry["network_fingerprint"] = fingerprint
    with open(cache, "wb") as f:
        pickle.dump(entry, f)


def test_graph_cache_with_the_current_fingerprint_is_a_hit(tmp_path, monkeypatch):
    cache = tmp_path / "graph.pkl"
    monkeypatch.setattr(config, "HUB_CONNECT_MAX_KM", {"road": 150})
    _write_cache(cache, journey._network_fingerprint())
    calls = []
    monkeypatch.setattr(journey, "build_combined_graph", _fake_build(calls, _hub_graph))

    journey.load_or_build_combined_graph([], [], cache_path=cache, cost_factors=_IDENTITY_COST_FACTORS)

    assert calls == []


def test_graph_cache_without_or_with_another_fingerprint_is_rebuilt_with_the_current_caps(tmp_path, monkeypatch):
    import pickle

    cache = tmp_path / "graph.pkl"
    monkeypatch.setattr(config, "HUB_CONNECT_MAX_KM", {"road": 150})
    calls = []
    monkeypatch.setattr(journey, "build_combined_graph", _fake_build(calls, _hub_graph))
    monkeypatch.setattr(journey.ferry, "load_ferry_network", lambda *a, **k: ([], []))  # no real CSV in a mechanics test
    other_caps = {**journey._network_fingerprint(), "connector_caps": {"road": 999}}
    other_waterway = {**journey._network_fingerprint(), "waterway": "whitelist:someotherhash"}
    other_ferry = {**journey._network_fingerprint(), "ferry": "tiers:1;circuity:1.1;road:25;csv:someotherhash"}
    no_ferry_key = {k: v for k, v in journey._network_fingerprint().items() if k != "ferry"}  # written before the ferry mode

    for stale in (None, other_caps, other_waterway, other_ferry, no_ferry_key):  # legacy, other caps / waterway / ferry network
        calls.clear()
        _write_cache(cache, stale)
        journey.load_or_build_combined_graph([], [], cache_path=cache, cost_factors=_IDENTITY_COST_FACTORS)
        assert calls == [{"road": 150}]  # rebuilt: pruned edges and merged waterway nodes cannot be restored
        with open(cache, "rb") as f:
            assert pickle.load(f)["network_fingerprint"] == journey._network_fingerprint()  # and rewritten


def test_checkpoint_cost_guard_records_the_fingerprint_and_refuses_to_mix(tmp_path, capsys):
    meta = journey.checkpoint_meta_path(tmp_path / "out.jsonl")
    assert meta.name == "out.jsonl.meta.json"
    bulk, fresh = config.PRODUCT_CLASSES["slow_ambient"], config.PRODUCT_CLASSES["fast_ambient"]
    assert journey.cost_factors_fingerprint(bulk) != journey.cost_factors_fingerprint(fresh)
    assert journey.cost_factors_fingerprint(None) == journey.cost_factors_fingerprint(config.PRODUCT_CLASSES[config.DEFAULT_PRODUCT_CLASS])

    # a checkpoint from before the sidecar existed: warned about, and nothing is asserted for it
    journey._check_checkpoint_cost(meta, True, bulk)
    assert "WARNING" in capsys.readouterr().out and not meta.exists()

    journey._check_checkpoint_cost(meta, False, bulk)  # a fresh checkpoint
    assert json.loads(meta.read_text(encoding="utf-8"))["cost_fingerprint"] == journey.cost_factors_fingerprint(bulk)
    journey._check_checkpoint_cost(meta, True, bulk)  # resumed with the same numbers
    with pytest.raises(RuntimeError, match="cost fingerprint"):
        journey._check_checkpoint_cost(meta, True, fresh)
    journey._check_checkpoint_cost(meta, True, fresh, resume=False)  # --no-resume starts over
    assert json.loads(meta.read_text(encoding="utf-8"))["cost_fingerprint"] == journey.cost_factors_fingerprint(fresh)


def test_compute_all_journeys_will_not_resume_a_checkpoint_priced_with_other_numbers(tmp_path, monkeypatch):
    combined = GeoGraph(graph=[{1: 10.0}, {0: 10.0}], nodes=[[0.0, 0.0], [0.0, 1.0]])
    mode_ranges = [journey.ModeRange(0, 2, "road")]
    component_of = journey.compute_components(combined.graph_object.graph)
    monkeypatch.setattr(journey, "load_or_build_combined_graph", lambda *a, **k: (combined, mode_ranges, component_of, []))
    monkeypatch.setattr(config, "JOURNEY_RUN_STATS_JSON", tmp_path / "stats.json")
    monkeypatch.setattr(config, "FAILED_JOURNEY_PAIRS_LOG", tmp_path / "failed.log")
    points = [{"alpha_2": "AA", "lat": 0.0, "lon": 0.0}, {"alpha_2": "BB", "lat": 0.0, "lon": 1.0}]
    jsonl_path = tmp_path / "out.jsonl"

    def run(cost_factors):
        journey.compute_all_journeys(
            points, ports_list=[], airports_list=[], use_graph_cache=False, jsonl_path=jsonl_path, cost_factors=cost_factors)

    run(_IDENTITY_COST_FACTORS)
    assert journey.checkpoint_meta_path(jsonl_path).exists()
    stats = json.loads((tmp_path / "stats.json").read_text(encoding="utf-8"))
    assert stats["cost_fingerprint"] == journey.cost_factors_fingerprint(_IDENTITY_COST_FACTORS)
    run(_IDENTITY_COST_FACTORS)  # same numbers: resumes, nothing left to do
    with pytest.raises(RuntimeError, match="cost fingerprint"):
        run({**_IDENTITY_COST_FACTORS, "road": 2.0})
    assert len(jsonl_path.read_text(encoding="utf-8").splitlines()) == 1  # nothing was appended


def test_graph_cache_written_under_old_package_name_still_loads():
    import io
    import pickle

    obj = {"mode_ranges": [journey.ModeRange(0, 3, "road")], "hub_type_ranges": [journey.HubTypeRange(3, 4, "hub")]}
    old = pickle.dumps(obj, protocol=0).replace(b"turnip.journey", b"transport.journey")
    assert b"transport.journey" in old
    assert journey._CacheUnpickler(io.BytesIO(old)).load() == obj
