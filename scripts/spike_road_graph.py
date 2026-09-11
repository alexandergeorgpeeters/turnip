"""S1: diagnostic spike for scgraph's bundled `world_highways` geograph -
mirrors spike_rail_graph.py exactly, for the real road network that the
unified journey graph will use (separate from road_graph.py's simplified
geodesic+circuity model, which stays untouched for the standalone road_km
candidate column).

Usage: python scripts/spike_road_graph.py
"""

import sys
import time
from collections import deque
from pathlib import Path

import geopy.distance

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from scgraph.geograph import GeoGraph  # noqa: E402

DATASET = "world_highways"

PLAUSIBLE_PAIRS = [
    ("Paris", (48.8566, 2.3522), "Berlin", (52.5200, 13.4050)),
    ("Madrid", (40.4168, -3.7038), "Lisbon", (38.7223, -9.1393)),
    ("Beijing", (39.9042, 116.4074), "Moscow", (55.7558, 37.6173)),
    ("Brussels", (50.8503, 4.3517), "Amsterdam", (52.3676, 4.9041)),
    ("New York", (40.7128, -74.0060), "Los Angeles", (34.0522, -118.2437)),
]

# For road (unlike rail), some of these might actually be expected to show
# SOME path (e.g. via a long detour) rather than a hard disconnect - road
# networks are denser globally. Still worth checking none of these produce
# a suspiciously short/direct "teleport" distance.
SHOULD_BE_ABSENT_OR_SUSPICIOUS_PAIRS = [
    ("Panama City", (8.9824, -79.5199), "Bogota", (4.7110, -74.0721)),  # Darien Gap
    ("London", (51.5072, -0.1276), "Dublin", (53.3498, -6.2603)),  # no road tunnel
    ("Tokyo", (35.6762, 139.6503), "Seoul", (37.5665, 126.9780)),  # sea between
    ("Havana", (23.1136, -82.3666), "Miami", (25.7617, -80.1918)),  # sea between
]


def connected_components(graph):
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
        t0 = time.time()
        result = geograph.get_shortest_path(
            origin_node={"latitude": coord_a[0], "longitude": coord_a[1]},
            destination_node={"latitude": coord_b[0], "longitude": coord_b[1]},
            output_units="km",
            silent=True,
        )
        dt = time.time() - t0
    except Exception as e:  # noqa: BLE001 - spike script, want to see any failure mode
        print(f"  {label_a} -> {label_b}: EXCEPTION {type(e).__name__}: {e}")
        return

    length = result["length"]
    path = result["coordinate_path"]
    origin_snap_node = path[1] if len(path) > 1 else path[0]
    dest_snap_node = path[-2] if len(path) > 1 else path[-1]
    snap_a = snap_distance_km(*coord_a, origin_snap_node)
    snap_b = snap_distance_km(*coord_b, dest_snap_node)
    geodesic = geopy.distance.distance(coord_a, coord_b).km
    print(
        f"  {label_a} -> {label_b}: {length:.0f}km (geodesic={geodesic:.0f}km, "
        f"snap_a={snap_a:.1f}km, snap_b={snap_b:.1f}km, {dt:.2f}s)"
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

    print("\nplausible pairs (should connect with a sane distance):")
    for label_a, coord_a, label_b, coord_b in PLAUSIBLE_PAIRS:
        check_pair(geograph, label_a, coord_a, label_b, coord_b)

    print("\nknown-gap pairs (watch for suspiciously short/direct distances - a 'teleport'):")
    for label_a, coord_a, label_b, coord_b in SHOULD_BE_ABSENT_OR_SUSPICIOUS_PAIRS:
        check_pair(geograph, label_a, coord_a, label_b, coord_b)


if __name__ == "__main__":
    main()
