"""S0: tiny synthetic-graph spike validating scgraph's merge_with_other_geograph
mechanics before touching any real multi-hundred-MB dataset. Confirms:

1. Node-index arithmetic after a merge matches what our own bookkeeping
   (network_graph.py's ModeRange) will assume.
2. The geokdtree-staleness gotcha is real: a SECOND merge onto the same
   growing "combined" graph, using 'kdclosest' snapping, fails to notice
   nodes added by the FIRST merge unless combined.geokdtree is manually
   rebuilt in between.
3. `other_geograph` is left unmutated (safe to reuse) after being merged
   into `self`.

Usage: python scripts/spike_merge_mechanics.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from geokdtree import GeoKDTree  # noqa: E402
from scgraph.geograph import GeoGraph  # noqa: E402


def make_graph(node_coords, edge_km=100.0):
    """A simple path graph: node i connects to node i+1 with weight edge_km."""
    nodes = [list(c) for c in node_coords]
    graph = [{} for _ in nodes]
    for i in range(len(nodes) - 1):
        graph[i][i + 1] = edge_km
        graph[i + 1][i] = edge_km
    return GeoGraph(graph=graph, nodes=nodes)


def check_node_index_arithmetic():
    print("=== 1. Node-index arithmetic ===")
    sea = make_graph([(0.0, 0.0), (0.0, 1.0)])
    road = make_graph([(10.0, 10.0), (10.0, 11.0)])

    n_self_before = len(sea.nodes)
    n_other_before = len(road.nodes)
    connection_nodes = [[5.0, 5.0]]
    k = len(connection_nodes)

    sea.merge_with_other_geograph(road, connection_nodes=connection_nodes)

    expected_connector_range = (n_self_before, n_self_before + k)
    expected_road_range = (n_self_before + k, n_self_before + k + n_other_before)
    print(f"  predicted connector range: {expected_connector_range}")
    print(f"  predicted road range:      {expected_road_range}")
    print(f"  actual total nodes:        {len(sea.nodes)} (expected {n_self_before + k + n_other_before})")
    print(f"  connector node coord:      {sea.nodes[expected_connector_range[0]]}")
    print(f"  first road-range node:     {sea.nodes[expected_road_range[0]]} (expect close to [10.0, 10.0] or [10.0, 11.0])")
    print(f"  second road-range node:    {sea.nodes[expected_road_range[0] + 1]}")

    ok = (
        len(sea.nodes) == n_self_before + k + n_other_before
        and sea.nodes[expected_road_range[0]] in ([10.0, 10.0], [10.0, 11.0])
    )
    print(f"  PASS: {ok}\n")
    return ok


def check_other_graph_unmutated():
    print("=== 2. other_geograph left unmutated after merge ===")
    sea = make_graph([(0.0, 0.0), (0.0, 1.0)])
    road = make_graph([(10.0, 10.0), (10.0, 11.0)])

    road_nodes_before = [list(n) for n in road.nodes]
    road_graph_before = [dict(d) for d in road.graph_object.graph]

    sea.merge_with_other_geograph(road, connection_nodes=[[5.0, 5.0]])

    ok = road.nodes == road_nodes_before and road.graph_object.graph == road_graph_before
    print(f"  road.nodes unchanged: {road.nodes == road_nodes_before}")
    print(f"  road.graph unchanged: {road.graph_object.graph == road_graph_before}")
    print(f"  PASS: {ok}\n")
    return ok


def check_geokdtree_staleness():
    print("=== 3. geokdtree staleness gotcha ===")
    # combined starts as "sea": two nodes far from everything else.
    combined = make_graph([(0.0, 0.0), (0.0, 1.0)])

    # merge 1: "road" - a node very close to (10.0, 10.0).
    road = make_graph([(10.0, 10.0), (10.0, 11.0)])
    combined.merge_with_other_geograph(
        road, connection_nodes=[[5.0, 5.0]],
        node_addition_type_current_geograph="kdclosest",
        node_addition_type_other_geograph="kdclosest",
    )
    # combined now has: [sea0, sea1, connector1, road0(10,10), road1(10,11)]
    road_node_idx = 3  # the (10.0, 10.0) node, per arithmetic confirmed above

    # merge 2: "rail" - connect via a point VERY close to the road node
    # (10.0, 10.0), i.e. much closer to it than to anything in the original
    # sea seed. Without a geokdtree rebuild after merge 1, 'kdclosest'
    # snapping for merge 2 should fail to consider the road node at all
    # (it wasn't in the tree when __init__ built it), and should instead
    # incorrectly snap to one of the original sea nodes.
    rail = make_graph([(20.0, 20.0), (20.0, 21.0)])

    stale_closest_idx = combined.geokdtree.closest_idx(point=(10.01, 10.01))
    print(f"  BEFORE manual rebuild: geokdtree.closest_idx near (10.01,10.01) -> node {stale_closest_idx} = {combined.nodes[stale_closest_idx]}")
    print(f"  (road node actually at index {road_node_idx} = {combined.nodes[road_node_idx]} - {'MATCH' if stale_closest_idx == road_node_idx else 'STALE, as predicted'})")
    stale_was_wrong = stale_closest_idx != road_node_idx

    combined.geokdtree = GeoKDTree(points=combined.nodes)
    fresh_closest_idx = combined.geokdtree.closest_idx(point=(10.01, 10.01))
    print(f"  AFTER manual rebuild:  geokdtree.closest_idx near (10.01,10.01) -> node {fresh_closest_idx} = {combined.nodes[fresh_closest_idx]}")
    fresh_is_correct = fresh_closest_idx == road_node_idx
    print(f"  rebuild fixes it: {fresh_is_correct}")

    ok = stale_was_wrong and fresh_is_correct
    print(f"  PASS (staleness confirmed real AND rebuild fixes it): {ok}\n")
    return ok


if __name__ == "__main__":
    results = [
        check_node_index_arithmetic(),
        check_other_graph_unmutated(),
        check_geokdtree_staleness(),
    ]
    print(f"=== {sum(results)}/{len(results)} checks passed ===")
    if not all(results):
        raise SystemExit(1)
