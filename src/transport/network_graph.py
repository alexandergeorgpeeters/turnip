"""Building blocks for the unified multi-modal journey graph: scaled copies
of scgraph's real road/rail/sea networks, plus a synthetic hub-and-spoke
graph for air (no real flight-route dataset exists anywhere). See journey.py
for how these get merged into one combined graph.

Road comes from world_highways (real OSM road topology), rail from
world_railways, sea from marnet - all three real scgraph-hosted network
datasets.
"""

import copy

import numpy as np
from scgraph.geograph import GeoGraph

from transport import config, geo


def load_sea_geograph():
    return GeoGraph.load_geograph(config.SEA_JOURNEY_DATASET_NAME)


def load_road_geograph():
    return GeoGraph.load_geograph(config.ROAD_JOURNEY_DATASET_NAME)


_rail_geograph = None


def load_rail_geograph():
    """Lazily load & cache the world_railways GeoGraph as a process-local
    singleton - expensive (~3-5s, ~275k nodes) to reload per call."""
    global _rail_geograph
    if _rail_geograph is None:
        _rail_geograph = GeoGraph.load_geograph(config.RAIL_DATASET_NAME)
    return _rail_geograph


def load_waterway_geograph(use_cache=True):
    """Inland waterway network built locally from HydroRIVERS (unlike
    road/rail/sea, which are pre-built and just fetched from scgraph) - see
    waterway.build_waterway_geograph. Kept as a thin wrapper so
    load_{sea,road,rail,waterway}_geograph stay symmetric; the heavy
    geopandas import lives in waterway.py, not at this module's import time
    (requirements.txt doesn't include it - see requirements-raster.txt)."""
    from transport import waterway

    return waterway.build_waterway_geograph(use_cache=use_cache)


def scale_geograph_weights(geograph, factor):
    """Return a NEW GeoGraph with every edge weight multiplied by factor -
    encodes relative mode cost before merging into the combined graph.
    Leaves the original geograph (and its stored real-km weights) untouched,
    so it stays independently usable elsewhere (e.g. load_rail_geograph()'s
    singleton is never scaled in place)."""
    scaled_graph = [
        {neighbor: weight * factor for neighbor, weight in edges.items()}
        for edges in geograph.graph_object.graph
    ]
    return GeoGraph(graph=scaled_graph, nodes=copy.deepcopy(geograph.nodes))


def in_arctic_exclusion_box(lat, lon):
    """True if (lat, lon) is in the static Russian Arctic exclusion box -
    see config.ARCTIC_EXCLUSION_* and exclude_arctic_edges."""
    if lat <= config.ARCTIC_EXCLUSION_LAT_MIN:
        return False
    return lon >= config.ARCTIC_EXCLUSION_LON_MIN or lon <= config.ARCTIC_EXCLUSION_LON_MAX


def exclude_arctic_edges(geograph):
    """Return a NEW GeoGraph with every edge touching the Arctic exclusion
    box HARD REMOVED (not penalized) - a genuinely ice-bound route should
    never be "just expensive but still technically chosen". Nodes stay at
    their original indices (only adjacency is emptied), so an excluded node
    is simply permanently unreachable - routing-equivalent to deletion,
    without renumbering (mode_ranges/component_of key off fixed index
    ranges set right after this call)."""
    excluded = [in_arctic_exclusion_box(lat, lon) for lat, lon in geograph.nodes]
    new_graph = [
        {} if excluded[i] else {j: w for j, w in edges.items() if not excluded[j]}
        for i, edges in enumerate(geograph.graph_object.graph)
    ]
    return GeoGraph(graph=new_graph, nodes=copy.deepcopy(geograph.nodes))


def build_air_geograph(airports, spoke_links=None):
    """Synthetic hub-and-spoke air graph (no real flight-route network exists
    to route over, unlike road/rail/sea). Each airport dict may carry
    role "hub" or "spoke" (see airports.load_airports; a missing role counts
    as "hub"):

    - hubs form a COMPLETE graph (every pair directly connected);
    - each spoke links, both directions, to its `spoke_links`
      (default config.AIR_SPOKE_LINKS) nearest hubs only - no spoke-spoke
      edges.

    Weight = great-circle km * AIR_CIRCUITY_FACTOR (not yet cost-scaled - see
    scale_geograph_weights). Node order = input order.

    Why not one complete graph over everything: edges grow with n^2. With
    ~5,280 airports that was ~27.9M edges (92% of the whole combined graph)
    and one per-origin shortest-path tree took ~67s instead of ~3s.

    Uses a vectorized haversine (geo.haversine_km_matrix) rather than geopy's
    slower per-pair ellipsoidal calculation; the accuracy loss is well under
    1%. The distance matrix is converted to plain Python lists (.tolist())
    BEFORE the adjacency dicts are built - repeated numpy scalar indexing
    inside a Python double loop was prohibitively slow at this size."""
    if spoke_links is None:
        spoke_links = config.AIR_SPOKE_LINKS
    nodes = [[a["lat"], a["lon"]] for a in airports]
    hub_ids = [i for i, a in enumerate(airports) if a.get("role", "hub") == "hub"]
    spoke_ids = [i for i, a in enumerate(airports) if a.get("role", "hub") != "hub"]
    graph = [{} for _ in airports]

    hub_nodes = [nodes[i] for i in hub_ids]
    hub_rows = (geo.haversine_km_matrix(hub_nodes, hub_nodes) * config.AIR_CIRCUITY_FACTOR).tolist()
    for a, row in zip(hub_ids, hub_rows):
        graph[a] = {b: row[k] for k, b in enumerate(hub_ids) if b != a}

    if spoke_ids and hub_ids:
        spoke_dist = geo.haversine_km_matrix([nodes[i] for i in spoke_ids], hub_nodes) * config.AIR_CIRCUITY_FACTOR
        n_links = min(spoke_links, len(hub_ids))
        nearest = np.argsort(spoke_dist, axis=1)[:, :n_links]
        for s, dists, near in zip(spoke_ids, spoke_dist, nearest):
            for k in near:
                hub, w = hub_ids[k], float(dists[k])
                graph[s][hub] = w
                graph[hub][s] = w
    return GeoGraph(graph=graph, nodes=nodes)
