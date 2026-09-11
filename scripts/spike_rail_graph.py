"""Diagnostic spike for scgraph's bundled `world_railways` geograph: is it a
sane, realistically-segmented global rail network, or does it silently
"teleport" across real-world gaps (oceans, the Darien Gap, gauge breaks)?

This is the go/no-go gate for the rail feature (see the implementation plan)
- run this BEFORE building rail_graph.py, and use its output to set
config.RAIL_MAX_SNAP_KM and the initial config.RAIL_CUT_EDGES contents.

Kept as a standing diagnostic tool, not deleted after first use - re-run
whenever scgraph's dataset updates or RAIL_MAX_SNAP_KM needs revisiting.

Usage: python scripts/spike_rail_graph.py
"""

import sys
import time
from collections import deque
from pathlib import Path

import geopy.distance

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from scgraph.geograph import GeoGraph  # noqa: E402

DATASET = "world_railways"

# lat, lon test points - a mix of "should clearly connect via rail" and
# "should clearly NOT connect via rail" pairs, to sanity-check the graph
# doesn't route across real-world gaps.
PLAUSIBLE_PAIRS = [
    ("Paris", (48.8566, 2.3522), "Berlin", (52.5200, 13.4050)),
    ("Madrid", (40.4168, -3.7038), "Lisbon", (38.7223, -9.1393)),
    ("Beijing", (39.9042, 116.4074), "Moscow", (55.7558, 37.6173)),
    ("Brussels", (50.8503, 4.3517), "Amsterdam", (52.3676, 4.9041)),
]

SHOULD_BE_ABSENT_PAIRS = [
    ("Panama City", (8.9824, -79.5199), "Bogota", (4.7110, -74.0721)),  # Darien Gap
    ("London", (51.5072, -0.1276), "Dublin", (53.3498, -6.2603)),  # no rail tunnel
    ("Tokyo", (35.6762, 139.6503), "Seoul", (37.5665, 126.9780)),  # sea between
    ("Havana", (23.1136, -82.3666), "Miami", (25.7617, -80.1918)),  # sea between
]


def connected_components(graph):
    """BFS over the adjacency list (list of {neighbor_idx: dist} dicts).
    Returns list of component sizes, largest first, and the component id
    for every node index (for later sampling)."""
    n = len(graph)
    component_of = [-1] * n
    sizes = []
    for start in range(n):
        if component_of[start] != -1:
            continue
        comp_id = len(sizes)
        size = 0
        q = deque([start])
        component_of[start] = comp_id
        while q:
            node = q.popleft()
            size += 1
            for neighbor in graph[node]:
                if neighbor != node and component_of[neighbor] == -1:
                    component_of[neighbor] = comp_id
                    q.append(neighbor)
        sizes.append(size)
    return sizes, component_of


def snap_distance_km(requested_lat, requested_lon, snapped_latlon):
    return geopy.distance.distance((requested_lat, requested_lon), tuple(snapped_latlon)).km


def check_pair(geograph, label_a, coord_a, label_b, coord_b):
    try:
        result = geograph.get_shortest_path(
            origin_node={"latitude": coord_a[0], "longitude": coord_a[1]},
            destination_node={"latitude": coord_b[0], "longitude": coord_b[1]},
            output_units="km",
        )
    except Exception as e:  # noqa: BLE001 - spike script, want to see any failure mode
        print(f"  {label_a} -> {label_b}: EXCEPTION {type(e).__name__}: {e}")
        return

    length = result["length"]
    # coordinate_path always starts/ends with the raw query point itself
    # (echoed back), followed/preceded by the actual snapped network node -
    # so the real snap distance is against path[1]/path[-2], not path[0]/[-1].
    path = result["coordinate_path"]
    origin_snap_node = path[1] if len(path) > 1 else path[0]
    dest_snap_node = path[-2] if len(path) > 1 else path[-1]
    snap_a = snap_distance_km(*coord_a, origin_snap_node)
    snap_b = snap_distance_km(*coord_b, dest_snap_node)
    print(
        f"  {label_a} -> {label_b}: {length:.0f}km "
        f"(snap_a={snap_a:.1f}km, snap_b={snap_b:.1f}km)"
    )


def main():
    print(f"loading {DATASET} ...")
    t0 = time.time()
    geograph = GeoGraph.load_geograph(DATASET)
    print(f"  loaded in {time.time() - t0:.1f}s: {len(geograph.nodes)} nodes")

    print("\ncomputing connected components (BFS over adjacency list) ...")
    t0 = time.time()
    sizes, component_of = connected_components(geograph.graph)
    print(f"  done in {time.time() - t0:.1f}s")
    sizes_sorted = sorted(sizes, reverse=True)
    print(f"  {len(sizes)} components total")
    print(f"  largest component: {sizes_sorted[0]} nodes ({100 * sizes_sorted[0] / len(geograph.nodes):.1f}% of all nodes)")
    print(f"  top 10 component sizes: {sizes_sorted[:10]}")
    small = [s for s in sizes if s < 5]
    print(f"  {len(small)} components have fewer than 5 nodes (likely isolated branch fragments)")

    print("\nplausible pairs (should connect with a sane distance):")
    for label_a, coord_a, label_b, coord_b in PLAUSIBLE_PAIRS:
        check_pair(geograph, label_a, coord_a, label_b, coord_b)

    print("\nshould-be-absent pairs (real-world gap - watch for suspiciously short/plausible distances):")
    for label_a, coord_a, label_b, coord_b in SHOULD_BE_ABSENT_PAIRS:
        check_pair(geograph, label_a, coord_a, label_b, coord_b)


if __name__ == "__main__":
    main()
