"""Diagnostic spike for the inland waterway mode (waterway.py), mirroring
spike_sea_graph.py/spike_road_graph.py. Run this against the REAL HydroRIVERS
data BEFORE relying on config.WATERWAY_MAX_ORD_FLOW, and again after changing
it - the threshold is explicitly flagged as unconfirmed (see the
implementation plan and config.py's comment on WATERWAY_MAX_ORD_FLOW).

Reports:
(a) filter time, rows kept at the configured ORD_FLOW threshold, graph build
    time (GeoGraph.load_from_geojson - unproven at this scale in this repo,
    since road/rail/sea are all pre-built and fetched from scgraph, never run
    through this local geometry-to-graph path before), resulting node/edge
    counts, connected-component count.
(b) distance-lookup plausibility on a few known navigable-river corridors -
    the actual spot-check for whether the threshold is too strict (misses
    real rivers, corridor fails/detours) or too loose (huge graph, slow
    build). If a corridor fails or looks implausible, WATERWAY_MAX_ORD_FLOW
    likely needs loosening (a larger number); if the graph is far bigger/
    slower than expected, tighten it (a smaller number) or reduce
    WATERWAY_GEOJSON_PCT_TO_KEEP.

Usage: python scripts/spike_waterway_graph.py
(extracts the ~1.3 GB HydroRIVERS zip on first run if not already extracted,
then filters + builds the graph - a few minutes, not the multi-hour scale of
a full pipeline run)
"""

import sys
import time
from collections import deque
from pathlib import Path

import geopy.distance

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from transport import config, waterway  # noqa: E402

# (label, (lat, lon)) pairs on known commercial inland-waterway corridors -
# not exact port coordinates, just "on/near the river".
KNOWN_CORRIDORS = [
    ("Rotterdam (Rhine mouth)", (51.92, 4.48), "Basel (Rhine, Switzerland)", (47.56, 7.59)),
    ("New Orleans (Mississippi mouth)", (29.95, -90.07), "St. Louis (Mississippi)", (38.63, -90.20)),
    ("Constanta (Danube mouth area)", (44.18, 28.65), "Vienna (Danube)", (48.21, 16.37)),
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
    print(f"  {label_a} -> {label_b}: {length:.0f}km (geodesic={geodesic:.0f}km, circuity x{length / geodesic:.2f}, {dt:.2f}s)")
    return result


def main():
    print(f"=== (a) build the waterway graph at WATERWAY_MAX_ORD_FLOW={config.WATERWAY_MAX_ORD_FLOW} ===")

    t0 = time.time()
    waterway.ensure_extracted()
    print(f"extracted (or already present) in {time.time() - t0:.1f}s")

    t0 = time.time()
    gdf = waterway.filter_navigable_rivers(config.HYDRORIVERS_SHP, config.WATERWAY_MAX_ORD_FLOW)
    print(f"filtered in {time.time() - t0:.1f}s: {len(gdf)} reaches kept")

    config.WATERWAY_FILTERED_GEOJSON.parent.mkdir(parents=True, exist_ok=True)
    gdf.to_file(config.WATERWAY_FILTERED_GEOJSON, driver="GeoJSON")

    t0 = time.time()
    geograph = waterway.build_waterway_geograph(use_cache=True)
    print(f"graph built in {time.time() - t0:.1f}s: {len(geograph.nodes)} nodes")

    t0 = time.time()
    sizes, _ = connected_components(geograph.graph_object.graph)
    sizes_sorted = sorted(sizes, reverse=True)
    total_edges = sum(len(row) for row in geograph.graph_object.graph)
    print(f"components computed in {time.time() - t0:.1f}s: {len(sizes)} total, {total_edges} directed edges")
    print(f"largest component: {sizes_sorted[0]} nodes ({100 * sizes_sorted[0] / len(geograph.nodes):.1f}% of all)")
    print(f"top 10 component sizes: {sizes_sorted[:10]}")

    print("\n=== (b) known navigable-river corridors ===")
    for label_a, coord_a, label_b, coord_b in KNOWN_CORRIDORS:
        check_pair(geograph, label_a, coord_a, label_b, coord_b)
    print(
        "\nif a corridor failed or its circuity looks absurd, WATERWAY_MAX_ORD_FLOW is probably too strict "
        "(missing real rivers) - try loosening it (a larger number) and re-run. If the graph above is far "
        "bigger/slower than expected, tighten WATERWAY_MAX_ORD_FLOW or lower WATERWAY_GEOJSON_PCT_TO_KEEP instead."
    )


if __name__ == "__main__":
    main()
