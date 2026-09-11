"""S2: diagnostic spike for scgraph's maritime datasets.

Two parts:
(a) connectivity/plausibility check of `marnet` alone, mirroring the rail
    and road spikes.
(b) THE key open question for the unified journey graph: does the bundled
    `world_highways_and_marnet` dataset already have road<->sea connectivity
    baked in as real interchange nodes, or is it just two networks
    concatenated with no cross-links? Tested by querying a cross-continent
    centroid pair against that dataset ALONE, with no port-merging done by
    us. If it succeeds with a plausible route, road can skip an explicit
    port-merge step; if not, fall back to merging `marnet` in manually via
    ports, matching rail's pattern.

Usage: python scripts/spike_sea_graph.py
"""

import sys
import time
from collections import deque
from pathlib import Path

import geopy.distance

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from scgraph.geograph import GeoGraph  # noqa: E402

MARITIME_DATASET = "marnet"
COMBINED_DATASET = "world_highways_and_marnet"

# Port-ish coastal coordinates (not exact ports, just "near a coast") for
# part (a)'s plausibility check.
PLAUSIBLE_SEA_PAIRS = [
    ("Shanghai", (31.2, 121.5), "Rotterdam", (51.95, 4.14)),
    ("Los Angeles", (33.7, -118.3), "Tokyo", (35.6, 139.7)),
    ("New York", (40.7, -74.0), "Southampton", (50.9, -1.4)),
]

# Part (b): cross-continent CENTROID pairs (inland, not coastal) - the
# actual kind of query the unified journey graph will run. If
# world_highways_and_marnet connects these directly (no port-merge done by
# us), that's strong evidence of pre-baked road<->sea interchanges.
CENTROID_PAIRS_FOR_PREMERGE_TEST = [
    ("USA centroid", (38.0, -97.0), "France centroid", (46.0, 2.0)),
    ("China centroid", (35.0, 105.0), "Brazil centroid", (-10.0, -55.0)),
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
    except Exception as e:  # noqa: BLE001
        print(f"  {label_a} -> {label_b}: EXCEPTION {type(e).__name__}: {e}")
        return None

    length = result["length"]
    geodesic = geopy.distance.distance(coord_a, coord_b).km
    print(f"  {label_a} -> {label_b}: {length:.0f}km (geodesic={geodesic:.0f}km, {dt:.2f}s)")
    return result


def part_a():
    print(f"=== (a) {MARITIME_DATASET} connectivity/plausibility ===")
    t0 = time.time()
    geograph = GeoGraph.load_geograph(MARITIME_DATASET)
    print(f"loaded in {time.time() - t0:.1f}s: {len(geograph.nodes)} nodes")

    t0 = time.time()
    sizes, _ = connected_components(geograph.graph)
    sizes_sorted = sorted(sizes, reverse=True)
    print(f"components computed in {time.time() - t0:.1f}s: {len(sizes)} total")
    print(f"largest component: {sizes_sorted[0]} nodes ({100 * sizes_sorted[0] / len(geograph.nodes):.1f}% of all)")
    print(f"top 10 sizes: {sizes_sorted[:10]}")

    print("\nplausible maritime pairs:")
    for label_a, coord_a, label_b, coord_b in PLAUSIBLE_SEA_PAIRS:
        check_pair(geograph, label_a, coord_a, label_b, coord_b)


def part_b():
    print(f"\n=== (b) does {COMBINED_DATASET} have pre-baked road<->sea connectivity? ===")
    t0 = time.time()
    geograph = GeoGraph.load_geograph(COMBINED_DATASET)
    print(f"loaded in {time.time() - t0:.1f}s: {len(geograph.nodes)} nodes")

    print("\ncross-continent CENTROID pairs (no port-merge performed by us):")
    any_succeeded = False
    for label_a, coord_a, label_b, coord_b in CENTROID_PAIRS_FOR_PREMERGE_TEST:
        result = check_pair(geograph, label_a, coord_a, label_b, coord_b)
        if result is not None:
            any_succeeded = True
    if any_succeeded:
        print("\n=> at least one cross-continent centroid pair succeeded WITHOUT our own port-merge:")
        print("   road<->sea connectivity appears pre-baked in this dataset.")
    else:
        print("\n=> all cross-continent centroid pairs failed without our own port-merge:")
        print("   road<->sea connectivity is NOT pre-baked - fall back to merging marnet")
        print("   manually via ports, matching rail's pattern.")


if __name__ == "__main__":
    part_a()
    part_b()
