"""Ro-Ro ferry network: curated freight links (config.FERRY_ROUTES_CSV) turned into
terminals and sailing edges for the ferry mode (docs/decisions/0021-ro-ro-ferry-mode.md).

A truck drives onto the ship, so a crossing costs hours of check-in instead of the
96 h a seaport hold charges; that is what makes a strait crossing cheap enough to
beat two port holds. journey.add_ferry_network adds each terminal to the combined
graph as its own hub (never the WPI port hub, which would charge the port hold) and
joins it to the nearest road node.

Pure helpers, no scgraph import: journey.py does the graph work (route_links_over_sea takes
the sea network as a plain adjacency list, so each link follows the water). The link list is a
judgment-based curation like data/raw/navigable_rivers.csv (there is no open global
Ro-Ro route dataset); tier 1 is the essential freight links, tier 2 the secondary ones.
"""

import csv
import hashlib
import heapq

from transport import config, geo

REQUIRED_COLUMNS = ("id", "tier", "from_name", "from_lat", "from_lon", "to_name", "to_lat", "to_lon", "km")
# A stated sailing km below this share of the great circle is a typo, not a shortcut.
MIN_KM_SHARE_OF_GREAT_CIRCLE = 0.95


def load_ferry_routes(path=None, tiers=None):
    """One dict per CSV row of the selected tiers: {id, tier (int), sea, from_name,
    from_lat, from_lon, to_name, to_lat, to_lon (floats), km (float, or None when the
    cell is empty), operators, note}. tiers=None means config.FERRY_TIERS. Raises
    ValueError for a missing column, a duplicate id, a bad tier or coordinate, a link
    from a terminal to itself, or a stated km below the great circle: a silently
    wrong link would put a phantom shortcut in the graph."""
    path = config.FERRY_ROUTES_CSV if path is None else path
    tiers = config.FERRY_TIERS if tiers is None else tiers
    routes, seen = [], set()
    with open(path, encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        missing = [c for c in REQUIRED_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path} lacks columns {missing}")
        for row in reader:
            if not row["id"] or row["id"].lstrip().startswith("#"):
                continue
            route = _parse_route(row)
            if route["id"] in seen:
                raise ValueError(f"duplicate ferry route id {route['id']!r}")
            seen.add(route["id"])
            if route["tier"] in tiers:
                routes.append(route)
    return routes


def _parse_route(row):
    rid = row["id"].strip()
    try:
        tier = int(row["tier"])
    except ValueError:
        raise ValueError(f"ferry route {rid!r}: tier must be an integer, got {row['tier']!r}") from None
    if tier not in (1, 2):
        raise ValueError(f"ferry route {rid!r}: tier must be 1 or 2, got {tier}")
    route = {
        "id": rid, "tier": tier, "sea": (row.get("sea") or "").strip(),
        "from_name": row["from_name"].strip(), "to_name": row["to_name"].strip(),
        "operators": (row.get("operators") or "").strip(), "note": (row.get("note") or "").strip(),
    }
    for key in ("from_lat", "from_lon", "to_lat", "to_lon"):
        route[key] = float(row[key])
    for key in ("from_lat", "to_lat"):
        if not -90 <= route[key] <= 90:
            raise ValueError(f"ferry route {rid!r}: {key} out of range")
    for key in ("from_lon", "to_lon"):
        if not -180 <= route[key] <= 180:
            raise ValueError(f"ferry route {rid!r}: {key} out of range")
    if route["from_name"] == route["to_name"]:
        raise ValueError(f"ferry route {rid!r} goes from a terminal to itself")
    km = (row["km"] or "").strip()
    route["km"] = float(km) if km else None
    if route["km"] is not None:
        gc = _great_circle_km(route["from_lat"], route["from_lon"], route["to_lat"], route["to_lon"])
        if route["km"] < MIN_KM_SHARE_OF_GREAT_CIRCLE * gc:
            raise ValueError(f"ferry route {rid!r}: km {route['km']:.0f} is below the great circle {gc:.0f}")
    return route


def _great_circle_km(lat_a, lon_a, lat_b, lon_b):
    return float(geo.haversine_km_matrix([[lat_a, lon_a]], [[lat_b, lon_b]])[0, 0])


def build_network(routes, circuity=None):
    """(terminals, links) for a route list. terminals: [{name, lat, lon}] in first-seen
    order, one per terminal NAME (a terminal used by several routes is one node; two
    coordinates for one name raise). links: [(i, j, sailing_km)] with i, j indices into
    terminals, i < j; sailing km is the CSV km, else great circle x circuity
    (config.FERRY_CIRCUITY). Two routes between the same terminals keep the shorter."""
    circuity = config.FERRY_CIRCUITY if circuity is None else circuity
    index, terminals = {}, []

    def terminal(name, lat, lon):
        if name in index:
            known = terminals[index[name]]
            if (known["lat"], known["lon"]) != (lat, lon):
                raise ValueError(f"ferry terminal {name!r} has two coordinates: {(known['lat'], known['lon'])} and {(lat, lon)}")
        else:
            index[name] = len(terminals)
            terminals.append({"name": name, "lat": lat, "lon": lon})
        return index[name]

    best = {}
    for r in routes:
        i = terminal(r["from_name"], r["from_lat"], r["from_lon"])
        j = terminal(r["to_name"], r["to_lat"], r["to_lon"])
        km = r["km"]
        if km is None:
            km = _great_circle_km(r["from_lat"], r["from_lon"], r["to_lat"], r["to_lon"]) * circuity
        key = (min(i, j), max(i, j))
        best[key] = min(km, best.get(key, km))
    links = [(i, j, km) for (i, j), km in best.items()]
    return terminals, links


def load_ferry_network(path=None, tiers=None, circuity=None):
    """(terminals, links) from the CSV - see load_ferry_routes and build_network."""
    return build_network(load_ferry_routes(path, tiers), circuity)


def route_links_over_sea(terminals, links, sea_graph, sea_nodes, max_snap_km=None, max_detour=None):
    """Sail every link over the sea network instead of along a straight chord.

    sea_graph/sea_nodes are the sea network's adjacency list ({neighbour: real km}) and
    [lat, lon] nodes. Each terminal snaps to its nearest sea node that has an edge (an
    Arctic-excluded node has none), the link is the shortest path between the two snapped
    nodes, and the sailing km is the snap-in leg + path + snap-out leg (snaps x
    config.CONNECTOR_CIRCUITY, like every other off-network leg).

    Returns ({(a, b): {"waypoints": [[lat, lon], ...], "edge_km": [km, ...]}}, problems).
    Keys are the link's terminal indices (a < b); edge_km has len(waypoints) + 1 entries,
    the chain terminal a -> waypoints -> terminal b. A link missing from the dict could not
    be routed (a terminal beyond max_snap_km, no path, or a path over max_detour x the great
    circle); problems names each one so the caller can warn and keep the straight edge.
    Own Dijkstra on the plain adjacency list: scgraph's get_shortest_path deletes a real
    node when a query fails (docs/explanation/routing.md)."""
    max_snap_km = config.FERRY_SEA_SNAP_MAX_KM if max_snap_km is None else max_snap_km
    max_detour = config.FERRY_SEA_MAX_DETOUR if max_detour is None else max_detour
    usable = [i for i, edges in enumerate(sea_graph) if edges]
    if not usable or not terminals:
        return {}, [f"{t['name']}: no sea network" for t in terminals]
    dist = geo.haversine_km_matrix([[t["lat"], t["lon"]] for t in terminals], [sea_nodes[i] for i in usable])
    snap = {}
    for k in range(len(terminals)):
        nearest = int(dist[k].argmin())
        snap[k] = (usable[nearest], float(dist[k, nearest]))
    routes, problems, paths = {}, [], {}
    for a, b, _km in links:
        (na, da), (nb, db) = snap[a], snap[b]
        label = f"{terminals[a]['name']} - {terminals[b]['name']}"
        if max(da, db) > max_snap_km:
            problems.append(f"{label}: terminal {max(da, db):.0f} km from the sea network")
            continue
        if (na, nb) not in paths:
            paths[(na, nb)] = _shortest_path(sea_graph, na, nb)
        path = paths[(na, nb)]
        if path is None:
            problems.append(f"{label}: no sea path")
            continue
        waypoints = [list(sea_nodes[n]) for n in path]
        edge_km = [da * config.CONNECTOR_CIRCUITY] + [
            sea_graph[u][v] for u, v in zip(path, path[1:])
        ] + [db * config.CONNECTOR_CIRCUITY]
        great_circle = _great_circle_km(terminals[a]["lat"], terminals[a]["lon"], terminals[b]["lat"], terminals[b]["lon"])
        if sum(edge_km) > max_detour * max(great_circle, 1.0):
            problems.append(f"{label}: sea path {sum(edge_km):.0f} km against a great circle of {great_circle:.0f} km")
            continue
        routes[(a, b)] = {"waypoints": waypoints, "edge_km": edge_km}
    return routes, problems


def _shortest_path(graph, source, target):
    """Node list of the shortest path source -> target (Dijkstra, early exit), or None."""
    if source == target:
        return [source]
    best, parent, heap = {source: 0.0}, {}, [(0.0, source)]
    while heap:
        d, u = heapq.heappop(heap)
        if u == target:
            path = [u]
            while path[-1] != source:
                path.append(parent[path[-1]])
            return path[::-1]
        if d > best.get(u, float("inf")):
            continue
        for v, w in graph[u].items():
            nd = d + w
            if nd < best.get(v, float("inf")):
                best[v], parent[v] = nd, u
                heapq.heappush(heap, (nd, v))
    return None


def fingerprint(path=None, tiers=None, circuity=None, max_road_km=None, min_road_nodes=None,
                sea_snap_km=None, sea_detour=None):
    """Short string naming WHICH ferry network config selects: the tiers, the sailing
    circuity, the terminal -> road cap and minimum road-network size, the sea-routing
    knobs (snap cap, detour cap, sea dataset) and a hash of the CSV bytes. journey's graph
    cache stores it, so editing the CSV or one of these constants rebuilds the graph
    without a manual delete (the km, the sea paths and the terminal snaps are baked into the cache)."""
    path = config.FERRY_ROUTES_CSV if path is None else path
    tiers = config.FERRY_TIERS if tiers is None else tiers
    circuity = config.FERRY_CIRCUITY if circuity is None else circuity
    max_road_km = config.FERRY_ROAD_CONNECT_MAX_KM if max_road_km is None else max_road_km
    min_road_nodes = config.FERRY_MIN_ROAD_COMPONENT_NODES if min_road_nodes is None else min_road_nodes
    sea_snap_km = config.FERRY_SEA_SNAP_MAX_KM if sea_snap_km is None else sea_snap_km
    sea_detour = config.FERRY_SEA_MAX_DETOUR if sea_detour is None else sea_detour
    try:
        digest = hashlib.sha1(open(path, "rb").read()).hexdigest()[:10]
    except OSError:
        digest = "missing"
    return (
        f"tiers:{','.join(str(t) for t in sorted(tiers))};circuity:{circuity};road:{max_road_km};"
        f"minroad:{min_road_nodes};sea:{config.SEA_JOURNEY_DATASET_NAME},{sea_snap_km},{sea_detour};csv:{digest}"
    )
