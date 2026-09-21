"""Building blocks for the unified multi-modal journey graph: scaled copies
of scgraph's real road/rail/sea networks, plus a synthetic complete graph
for air (no real flight-route dataset exists anywhere). See journey.py for
how these get merged into one combined graph.

Road comes from world_highways (real OSM road topology), rail from
world_railways, sea from marnet - all three real scgraph-hosted network
datasets.
"""

import copy

import numpy as np
from scgraph.geograph import GeoGraph

from transport import config

EARTH_RADIUS_KM = 6371.0088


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


def build_air_geograph(airports):
    """Synthetic complete graph: every pair of airports directly connected,
    weight = great-circle distance * AIR_CIRCUITY_FACTOR (not yet cost-
    scaled - see scale_geograph_weights). There is no real flight-route
    network to route over, unlike road/rail/sea.

    Uses a vectorized haversine formula rather than geopy's slower
    ellipsoidal calculation per pair - building ~n^2/2 edges via individual
    geopy calls would be prohibitively slow. Haversine's accuracy loss
    versus geopy's WGS-84 calculation is negligible at this scale (well
    under 1%) and consistent with AIR_CIRCUITY_FACTOR already being a
    rough correction factor.

    The distance matrix is converted to a plain nested Python list
    (.tolist()) BEFORE the graph dict is built - required, not cosmetic:
    building the per-node adjacency dicts via repeated numpy scalar
    indexing (dist_km[i, j] inside a Python-level double loop) turned out
    to be prohibitively slow once airports.ALLOWED_TYPES grew to include
    medium_airport (~5,280 airports -> ~27.9M directed adjacency entries,
    ~20x the ~1,173-large-airport-only case) - a from-scratch build didn't
    finish in 10+ minutes before this fix. Plain Python list indexing
    inside the same loop has no such per-access overhead."""
    n = len(airports)
    lat = np.radians(np.array([a["lat"] for a in airports]))
    lon = np.radians(np.array([a["lon"] for a in airports]))

    dlat = lat[:, None] - lat[None, :]
    dlon = lon[:, None] - lon[None, :]
    haversine_a = np.sin(dlat / 2) ** 2 + np.cos(lat[:, None]) * np.cos(lat[None, :]) * np.sin(dlon / 2) ** 2
    central_angle = 2 * np.arcsin(np.sqrt(np.clip(haversine_a, 0, 1)))
    dist_km = EARTH_RADIUS_KM * central_angle * config.AIR_CIRCUITY_FACTOR

    nodes = [[a["lat"], a["lon"]] for a in airports]
    dist_rows = dist_km.tolist()
    graph = [{j: row[j] for j in range(n) if j != i} for i, row in enumerate(dist_rows)]
    return GeoGraph(graph=graph, nodes=nodes)
