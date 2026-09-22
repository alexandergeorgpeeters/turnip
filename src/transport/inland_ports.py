"""Inland (river/canal) port connection points for the waterway mode, from
UN/LOCODE (UNECE) - see network_graph.load_waterway_geograph and
journey.build_combined_graph for how these plug into the combined graph.

Unlike World Port Index (ports.py's source - a maritime navigational index
that structurally excludes real inland river ports: confirmed Basel,
Duisburg, Mannheim, Strasbourg, Cologne, Vienna, Budapest and Belgrade are
absent from it entirely, not merely filtered out), UN/LOCODE assigns codes
to trade locations generally and carries an explicit per-location "port"
function flag. That flag alone does not distinguish a sea port from a river
port (confirmed on real data), so this module adds that distinction itself:
a candidate only counts as "inland" if it snaps within config.INLAND_PORT_SNAP_KM
of a node in the already-filtered (config.WATERWAY_MAX_ORD_FLOW) waterway
network - reusing geo.nearest_km exactly as ports._dedup_minor_ports_near_major
already does for its own proximity check.

Known real limitation, not worked around here (kept honest rather than
hand-patched - see the implementation plan): about a third of UN/LOCODE's
port-flagged locations have no Coordinates value at all (17,596 port-flagged
rows globally, only 11,829 with coordinates - checked directly on the
downloaded data). Basel itself (CH BSL) is one of them: flagged as a port,
but blank coordinates, and no other Basel-area UN/LOCODE entry (Basel
Schweizerhalle, Birsfelden, Muttenz) carries both a port flag and
coordinates - so Basel is silently absent from this module's output despite
being the textbook Rhine-corridor example. Vienna resolves correctly: its
real port entry is a separate location, "AT FNA" (Freudenau - Vienna's
actual Danube harbour), not the generic "AT VIE" city code, and it does
carry both the port flag and coordinates.

Source: https://raw.githubusercontent.com/datasets/un-locode/master/data/code-list.csv
(a maintained CSV mirror of UNECE's UN/LOCODE, PDDL/public domain).
"""

import csv

from transport import config, geo


def parse_unlocode_coordinates(raw):
    """'4230N 00131E' -> (lat, lon) in decimal degrees, or None if blank or
    unparseable. Format confirmed on real rows: DD+MM+hemisphere for
    latitude (5 chars), DDD+MM+hemisphere for longitude (6 chars), space-
    separated - UN/LOCODE's own minute-level precision (~1-2 km)."""
    if not raw:
        return None
    raw = raw.strip()
    if not raw:
        return None
    parts = raw.split()
    if len(parts) != 2:
        return None
    lat_raw, lon_raw = parts
    if len(lat_raw) != 5 or len(lon_raw) != 6:
        return None
    try:
        lat = int(lat_raw[:2]) + int(lat_raw[2:4]) / 60.0
        lon = int(lon_raw[:3]) + int(lon_raw[3:5]) / 60.0
    except ValueError:
        return None
    if lat_raw[4] == "S":
        lat = -lat
    elif lat_raw[4] != "N":
        return None
    if lon_raw[5] == "W":
        lon = -lon
    elif lon_raw[5] != "E":
        return None
    return (lat, lon)


def load_inland_port_candidates(path=config.UNLOCODE_CSV):
    """Every UN/LOCODE row whose Function flag has "port" (position 0 == "1")
    and a parseable Coordinates value - {locode, name, alpha_2, lat, lon}.
    Not yet filtered by waterway proximity; see load_inland_ports. `alpha_2`
    comes straight from UN/LOCODE's own ISO 3166-1 Country column - no fuzzy
    name matching needed here, unlike ports.py's WPI country reconciliation."""
    candidates = []
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            function = row.get("Function") or ""
            if not function or function[0] != "1":
                continue
            coords = parse_unlocode_coordinates(row.get("Coordinates"))
            if coords is None:
                continue
            lat, lon = coords
            candidates.append(
                {
                    "locode": (row.get("Country") or "") + (row.get("Location") or ""),
                    "name": row.get("Name"),
                    "alpha_2": row.get("Country") or None,
                    "lat": lat,
                    "lon": lon,
                }
            )
    return candidates


def load_inland_ports(waterway_geograph=None, existing_ports=None, snap_km=None, path=config.UNLOCODE_CSV):
    """load_inland_port_candidates(), kept only where genuinely
    river/canal-connected: within snap_km of a node in the (already
    ORD_FLOW-filtered) waterway network. Also drops a candidate essentially
    coincident (within the same snap_km) with an existing kept port
    (`existing_ports`, e.g. ports.load_ports()'s output) - it would bridge to
    the same physical hub node anyway, so keeping both just adds a redundant
    connector.

    The waterway network has 500k+ nodes, so an all-pairs distance matrix
    (geo.nearest_km's approach, fine for ports.py's much smaller candidate
    sets) would be tens of GB - a GeoKDTree nearest-node lookup per candidate
    (same tool journey.py already uses for large-scale snapping) plus
    geo.haversine_km_pairs for just the matched distances keeps this to a
    fraction of a second.

    `waterway_geograph` defaults to network_graph.load_waterway_geograph()
    (loaded lazily so importing this module doesn't require geopandas -
    same posture as network_graph.load_waterway_geograph itself)."""
    from geokdtree import GeoKDTree

    if snap_km is None:
        snap_km = config.INLAND_PORT_SNAP_KM
    if waterway_geograph is None:
        from transport import network_graph

        waterway_geograph = network_graph.load_waterway_geograph()

    candidates = load_inland_port_candidates(path)
    if not candidates:
        return []

    candidate_coords = [[c["lat"], c["lon"]] for c in candidates]
    waterway_tree = GeoKDTree(points=waterway_geograph.nodes)
    nearest_waterway = [waterway_geograph.nodes[waterway_tree.closest_idx(pt)] for pt in candidate_coords]
    dist_to_waterway = geo.haversine_km_pairs(candidate_coords, nearest_waterway)
    kept = [c for c, d in zip(candidates, dist_to_waterway) if d <= snap_km]

    if existing_ports:
        existing_coords = [[p["lat"], p["lon"]] for p in existing_ports]
        dist_to_existing = geo.nearest_km([[c["lat"], c["lon"]] for c in kept], existing_coords)
        kept = [c for c, d in zip(kept, dist_to_existing) if d > snap_km]

    return kept
