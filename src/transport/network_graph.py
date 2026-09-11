"""Building blocks for the unified multi-modal journey graph: scaled copies
of scgraph's real road/rail/sea networks, plus a synthetic complete graph
for air (no real flight-route dataset exists anywhere). See journey.py for
how these get merged into one combined graph.

Road uses world_highways (real OSM road topology) rather than
road_graph.py's simplified geodesic+circuity model - that model, and the
standalone road_km candidate column it drives, are untouched by this
module. Same for sea: this uses scgraph's marnet dataset rather than the
searoute package used for the standalone sea_km column.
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


def scale_geograph_weights(geograph, factor):
    """Return a NEW GeoGraph with every edge weight multiplied by factor -
    encodes relative mode cost before merging into the combined graph.
    Leaves the original geograph (and its stored real-km weights) untouched,
    so it stays independently usable elsewhere (e.g. rail_graph.py's
    load_rail_geograph() singleton is never scaled in place)."""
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
    geopy calls would be prohibitively slow for ~1,173 large airports
    (~687k edges). Haversine's accuracy loss versus geopy's WGS-84
    calculation is negligible at this scale (well under 1%) and consistent
    with AIR_CIRCUITY_FACTOR already being a rough correction factor."""
    n = len(airports)
    lat = np.radians(np.array([a["lat"] for a in airports]))
    lon = np.radians(np.array([a["lon"] for a in airports]))

    dlat = lat[:, None] - lat[None, :]
    dlon = lon[:, None] - lon[None, :]
    haversine_a = np.sin(dlat / 2) ** 2 + np.cos(lat[:, None]) * np.cos(lat[None, :]) * np.sin(dlon / 2) ** 2
    central_angle = 2 * np.arcsin(np.sqrt(np.clip(haversine_a, 0, 1)))
    dist_km = EARTH_RADIUS_KM * central_angle * config.AIR_CIRCUITY_FACTOR

    nodes = [[a["lat"], a["lon"]] for a in airports]
    graph = [{j: float(dist_km[i, j]) for j in range(n) if j != i} for i in range(n)]
    return GeoGraph(graph=graph, nodes=nodes)
