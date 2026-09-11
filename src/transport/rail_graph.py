"""Rail distance via scgraph's bundled world_railways geograph (OSM-derived
global rail network, real Dijkstra-routed shortest paths - not a road-
distance proxy). See scripts/spike_rail_graph.py for the connectivity
validation this is built on.

Two entry points:
- rail_distance_km_coords: raw lat/lon -> lat/lon (used for inland legs to/
  from ports in the journey feature).
- rail_distance_km: country dict -> country dict (the raw candidate column
  in compute_distances.py), which additionally applies config.RAIL_CUT_EDGES.

Both return (km_or_None, error_or_None): None with no error means "not
rail-reachable" (routine - either the network has no path (scgraph raises a
plain Exception for this - the overwhelmingly common case, since global rail
connectivity is inherently sparse: benchmarking found ~90% of a random
country-pair sample has no rail path at all), or the nearest node is
further than config.RAIL_MAX_SNAP_KM from the requested point); a non-None
error means something else went wrong unexpectedly.
"""

import geopy.distance
from scgraph.geograph import GeoGraph

from transport import config

_geograph = None

# scgraph has no dedicated exception type for "no path exists" - it raises a
# plain Exception with this message (see scgraph/graph.py). Match on it so
# the routine, overwhelmingly common case of "no rail connection between
# these two points" is treated as a normal null, not logged as a failure.
_NOT_CONNECTED_MARKER = "not connected"


def load_rail_geograph():
    """Lazily load & cache the world_railways GeoGraph as a process-local
    singleton - expensive (~3-5s, ~275k nodes) to reload per call."""
    global _geograph
    if _geograph is None:
        _geograph = GeoGraph.load_geograph(config.RAIL_DATASET_NAME)
    return _geograph


def _rail_distance_km(lat_a, lon_a, lat_b, lon_b, geograph=None):
    """Core routing logic shared by both public entry points."""
    if geograph is None:
        geograph = load_rail_geograph()

    try:
        result = geograph.get_shortest_path(
            origin_node={"latitude": lat_a, "longitude": lon_a},
            destination_node={"latitude": lat_b, "longitude": lon_b},
            output_units="km",
            # scgraph prints a verbose warning to stderr before raising on a
            # disconnected pair - suppress it, since "no rail path" is the
            # overwhelmingly common, routine outcome here (~90% of pairs).
            silent=True,
        )
    except Exception as e:  # noqa: BLE001 - deliberately broad, logged per-pair
        if _NOT_CONNECTED_MARKER in str(e).lower():
            return None, None  # no rail path exists - routine, not a failure
        return None, f"{type(e).__name__}: {e}"

    # coordinate_path always starts/ends with the raw query point itself
    # (echoed back unmodified), followed/preceded by the actual snapped
    # network node - so the real snap distance is measured against
    # path[1]/path[-2], NOT path[0]/path[-1] (which are always ~0km from
    # the query point by construction, since they ARE the query point).
    path = result["coordinate_path"]
    origin_snap_node = path[1] if len(path) > 1 else path[0]
    dest_snap_node = path[-2] if len(path) > 1 else path[-1]
    snap_a = geopy.distance.distance((lat_a, lon_a), tuple(origin_snap_node)).km
    snap_b = geopy.distance.distance((lat_b, lon_b), tuple(dest_snap_node)).km
    if snap_a > config.RAIL_MAX_SNAP_KM or snap_b > config.RAIL_MAX_SNAP_KM:
        return None, None  # too far from the rail network - routine, not an error

    return round(result["length"]), None


def rail_distance_km_coords(lat_a, lon_a, lat_b, lon_b, geograph=None):
    """Coordinate-level entry point (used for inland legs to/from ports)."""
    return _rail_distance_km(lat_a, lon_a, lat_b, lon_b, geograph=geograph)


def rail_distance_km(country_a, country_b, geograph=None):
    """Country-pair entry point (the raw whole-country candidate column)."""
    pair = {country_a["alpha_2"], country_b["alpha_2"]}
    for code_from, code_to in config.RAIL_CUT_EDGES:
        if {code_from, code_to} == pair:
            return None, None

    return _rail_distance_km(
        country_a["lat"], country_a["lon"], country_b["lat"], country_b["lon"], geograph=geograph
    )
