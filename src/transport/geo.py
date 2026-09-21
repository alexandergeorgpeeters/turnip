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
