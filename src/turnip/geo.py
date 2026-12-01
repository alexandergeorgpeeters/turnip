"""Small vectorised great-circle helpers shared by ports.py, airports.py and
network_graph.py."""

import numpy as np

EARTH_RADIUS_KM = 6371.0088


def haversine_km_matrix(points_a, points_b):
    """(len(a), len(b)) array of great-circle km. Points are [lat, lon] pairs
    in degrees. Plain haversine (no circuity factor); accuracy loss versus a
    WGS-84 ellipsoid is well under 1%."""
    a = np.radians(np.asarray(points_a, dtype=float).reshape(-1, 2))
    b = np.radians(np.asarray(points_b, dtype=float).reshape(-1, 2))
    dlat = a[:, None, 0] - b[None, :, 0]
    dlon = a[:, None, 1] - b[None, :, 1]
    h = np.sin(dlat / 2) ** 2 + np.cos(a[:, None, 0]) * np.cos(b[None, :, 0]) * np.sin(dlon / 2) ** 2
    return EARTH_RADIUS_KM * 2 * np.arcsin(np.sqrt(np.clip(h, 0, 1)))


def nearest_km(candidates, base):
    """For each [lat, lon] in candidates, km to the nearest point in base
    (inf if base is empty)."""
    if len(base) == 0:
        return np.full(len(candidates), np.inf)
    return haversine_km_matrix(candidates, base).min(axis=1)


def haversine_km_pairs(points_a, points_b):
    """Great-circle km between each CORRESPONDING pair in points_a/points_b
    (same length, elementwise) - unlike haversine_km_matrix's full cross
    product (len(a) x len(b), which can be too large to materialize - e.g.
    inland_ports.py's ~12k UN/LOCODE candidates against a 500k+-node
    waterway network is a 48 GiB matrix), this is O(n). Used where the
    nearest match per point was already found some other way (e.g. a
    GeoKDTree query) and only the corresponding distance is needed."""
    a = np.radians(np.asarray(points_a, dtype=float).reshape(-1, 2))
    b = np.radians(np.asarray(points_b, dtype=float).reshape(-1, 2))
    dlat = a[:, 0] - b[:, 0]
    dlon = a[:, 1] - b[:, 1]
    h = np.sin(dlat / 2) ** 2 + np.cos(a[:, 0]) * np.cos(b[:, 0]) * np.sin(dlon / 2) ** 2
    return EARTH_RADIUS_KM * 2 * np.arcsin(np.sqrt(np.clip(h, 0, 1)))
