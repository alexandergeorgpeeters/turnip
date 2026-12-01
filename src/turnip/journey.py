"""Per-pair journey computation over the unified multi-modal graph.

build_combined_graph() does the one-time, expensive construction: loads
scaled copies of the road/rail/sea/waterway/air networks and merges them
into one GeoGraph, connected only at real port coordinates (bridging
road<->sea, rail<->sea and waterway<->sea) and airport coordinates
(bridging road<->air and rail<->air) - see the implementation plan for the
full topology rationale. Road, rail and waterway are never merged with each
other directly; they only meet transitively through a shared port/airport
hub node.

journey_for_pair() then runs a single cheapest-path search for any two
coordinates and decomposes the result back into real km per mode (the
combined graph's edges are weighted by cost, not real distance, so this
requires knowing which original sub-network each traversed edge came from -
see node_to_mode/ModeRange).

NOTE: get_shortest_path's own `result["length"]` is the generalized COST (EUR per
tonne, road km at the long-haul rate) of the returned path, not a distance. It is
reported as total_cost_eur_per_tonne after road_free_rebate; real km per mode always
comes from decompose_path_km / journey_for_pair, never from `length`.
"""

import copy
import hashlib
import json
import math
import multiprocessing
import pickle
import time
import warnings
from collections import Counter, deque
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import geopy.distance
from geokdtree import GeoKDTree
from scgraph.geograph import GeoGraph
from tqdm import tqdm

from turnip import config, ferry, network_graph, waterway

_NOT_CONNECTED_MARKER = "not connected"

# The default cost-factor bundle used whenever cost_factors=None - the
# generalized-cost successor to "general": ordinary urgency, no refrigeration.
COST_FACTORS = config.PRODUCT_CLASSES[config.DEFAULT_PRODUCT_CLASS]

_UNDECIDABLE_FIELDS = {
    "mode_sequence": None,
    "road_km": None,
    "rail_km": None,
    "sea_km": None,
    "air_km": None,
    "waterway_km": None,
    "ferry_km": None,
    "transfer_km": None,
    "total_km": None,
    "total_cost_eur_per_tonne": None,
}


@dataclass
class ModeRange:
    start: int  # inclusive
    end: int  # exclusive
    mode: str  # "sea" | "road" | "rail" | "air" | "waterway" | "ferry" | "connector"


@dataclass
class HubTypeRange:
    start: int  # inclusive
    end: int  # exclusive
    hub_type: str  # "sea_port" | "hub" | "ferry_terminal"


def _compute_hub_type_ranges(mode_ranges, n_port_coords):
    """One or more HubTypeRange per "connector" ModeRange, derived
    positionally: _do_merge always appends [connector_range, other_mode_range]
    in that order, so the range immediately after a connector range tells you
    which merge created it. Road-merge and rail-merge connectors are ALWAYS
    "sea_port" (their connection_nodes was port_coords - genuine sea ports,
    100%). The waterway-merge connector range is "sea_port" for its first
    n_port_coords entries (waterway_coords = port_coords + inland_port_coords,
    see build_combined_graph - the port_coords PREFIX) and "hub" for the
    remainder (the appended inland-only points, no sea access). The air-merge
    connector range is always "hub" (airport_coords never coincides with a
    seaport). The ferry connector range (add_ferry_network) is always
    "ferry_terminal": a Ro-Ro terminal with its own hub fee, never a WPI port hub.
    n_port_coords must be len(port_coords) at graph-build time."""
    out = []
    for i, r in enumerate(mode_ranges):
        if r.mode != "connector":
            continue
        created_by = mode_ranges[i + 1].mode
        if created_by in ("road", "rail"):
            out.append(HubTypeRange(r.start, r.end, "sea_port"))
        elif created_by == "air":
            out.append(HubTypeRange(r.start, r.end, "hub"))
        elif created_by == "ferry":
            out.append(HubTypeRange(r.start, r.end, "ferry_terminal"))
        elif created_by == "waterway":
            n_sea = min(n_port_coords, r.end - r.start)
            if n_sea:
                out.append(HubTypeRange(r.start, r.start + n_sea, "sea_port"))
            if r.start + n_sea < r.end:
                out.append(HubTypeRange(r.start + n_sea, r.end, "hub"))
    return out


def _flatten_hub_types(hub_type_ranges, n_nodes):
    hub_of = [None] * n_nodes
    for r in hub_type_ranges:
        for i in range(r.start, r.end):
            hub_of[i] = r.hub_type
    return hub_of


def _do_merge(combined, other, connection_nodes, other_mode, ranges, **kwargs):
    """Merge `other` into `combined` in place, record the resulting node-
    index ranges, and rebuild combined.geokdtree (stale after every merge -
    see spike_merge_mechanics.py / the implementation plan for why this is
    required, not optional, including after the LAST merge before any
    per-pair queries run)."""
    n_self_before = len(combined.nodes)
    n_other_before = len(other.nodes)
    k = len(connection_nodes)
    combined.merge_with_other_geograph(other, connection_nodes=connection_nodes, **kwargs)
    ranges.append(ModeRange(n_self_before, n_self_before + k, "connector"))
    ranges.append(ModeRange(n_self_before + k, n_self_before + k + n_other_before, other_mode))
    combined.geokdtree = GeoKDTree(points=combined.nodes)
    return ranges


def prune_long_connector_edges(graph, mode_ranges, caps=None):
    """Deletes, in place, every hub connector <-> network edge longer than that
    network's cap, and returns {mode: n_edges_removed}.

    graph is the combined graph's adjacency list in REAL km (before any cost
    scaling): a connector edge's weight is straight-line km x CONNECTOR_CIRCUITY
    (scgraph's merge circuity), so an edge is over the cap when weight exceeds
    caps[mode] x CONNECTOR_CIRCUITY. Only edges with one connector endpoint and
    one endpoint of a capped mode are touched: connector<->connector transfer
    edges, air edges and same-mode network edges are never pruned. scgraph's
    merge has no distance limit, so an island or inland hub was otherwise joined
    to the nearest rail/road/waterway/sea node however far - a phantom ferry
    priced at a land rate (see config.HUB_CONNECT_MAX_KM). caps=None uses
    config.HUB_CONNECT_MAX_KM; a mode missing from caps is not capped."""
    caps = config.HUB_CONNECT_MAX_KM if caps is None else caps
    mode_of = [None] * len(graph)
    for r in mode_ranges:
        for i in range(r.start, r.end):
            mode_of[i] = r.mode
    removed = Counter()
    for r in mode_ranges:
        if r.mode != "connector":
            continue
        for u in range(r.start, r.end):
            for v, weight in list(graph[u].items()):
                mode_v = mode_of[v]
                if mode_v == "connector" or mode_v not in caps:
                    continue
                if weight > caps[mode_v] * config.CONNECTOR_CIRCUITY:
                    del graph[u][v]
                    graph[v].pop(u, None)
                    removed[mode_v] += 1
    return dict(removed)


def _road_component_of(graph, road_range):
    """{road node index: size of its road-only connected component} - a BFS over the
    edges that stay inside road_range (no connector, sea, rail ...), so a port stub of
    4 road nodes reads 4 even though the port hub joins it to the whole graph."""
    size_of = {}
    for start in range(road_range.start, road_range.end):
        if start in size_of:
            continue
        members, stack = [start], [start]
        size_of[start] = 0
        while stack:
            u = stack.pop()
            for v in graph[u]:
                if road_range.start <= v < road_range.end and v not in size_of:
                    size_of[v] = 0
                    members.append(v)
                    stack.append(v)
        for u in members:
            size_of[u] = len(members)
    return size_of


def add_ferry_network(combined, mode_ranges, terminals, links, max_road_km=None, min_road_nodes=None, sea_routes=None):
    """Append the Ro-Ro ferry network to `combined` (real km) and return the new
    GeoGraph; mode_ranges gets two ranges appended, [connector, ferry], so
    _compute_hub_type_ranges types the connectors "ferry_terminal". terminals/links
    are ferry.build_network's output.

    Each terminal becomes a connector node and a ferry node at its coordinate: connector
    <-> ferry node (0.001 km, an approach edge) and connector <-> the nearest road node of
    a real road network within max_road_km (default config.FERRY_ROAD_CONNECT_MAX_KM;
    straight-line km x config.CONNECTOR_CIRCUITY, an approach edge priced as road). "Real"
    means a road-only component of at least min_road_nodes nodes (default
    config.FERRY_MIN_ROAD_COMPONENT_NODES): the nearest road node of a port is often a
    4-node stub joined to its country only through a port hub, and a truck starting there
    would pay the 96 h port hold before reaching a highway. Each link is a
    ferry <-> ferry edge of its sailing km, both ways - or, when sea_routes (from
    ferry.route_links_over_sea, keyed by the link's terminal indices) has the link, a
    chain of extra ferry-range nodes along its sea path, so the ferry sails over water
    and its km are the sea-path km. The waypoints are NEW ferry nodes, never the sea
    range's own: that would price the sailing at the sea rate. A road -> ferry -> road path
    pays one full ferry_terminal fee per terminal (half on each of its two approach
    edges) and never the sea_port hold, which is why a terminal is NOT merged onto the
    WPI port connector at its coordinates. A terminal with no such road node within reach
    is dropped with its links, with a warning naming it. Rail is not connected (road
    Ro-Ro only, decision 0021)."""
    if not terminals:
        return combined
    max_road_km = config.FERRY_ROAD_CONNECT_MAX_KM if max_road_km is None else max_road_km
    min_road_nodes = config.FERRY_MIN_ROAD_COMPONENT_NODES if min_road_nodes is None else min_road_nodes
    graph, nodes = combined.graph_object.graph, combined.nodes
    road_range = next(r for r in mode_ranges if r.mode == "road")
    size_of = _road_component_of(graph, road_range)
    index_map = [i for i, size in size_of.items() if size >= min_road_nodes]
    if not index_map:
        warnings.warn(f"no road component of {min_road_nodes} nodes or more: no ferry terminal can join the road network", stacklevel=2)
        return combined
    tree = GeoKDTree(points=[nodes[i] for i in index_map])

    kept, dropped = {}, []
    for i, t in enumerate(terminals):
        road_idx = index_map[tree.closest_idx(point=(t["lat"], t["lon"]))]
        km = geopy.distance.distance((t["lat"], t["lon"]), tuple(nodes[road_idx])).km
        if km <= max_road_km:
            kept[i] = (road_idx, km * config.CONNECTOR_CIRCUITY)
        else:
            dropped.append(f"{t['name']} ({km:.0f} km)")
    if dropped:
        warnings.warn(
            f"ferry terminals with no road node of a real road network (>= {min_road_nodes} nodes) within {max_road_km} km, "
            "dropped with their links: "
            + ", ".join(dropped),
            stacklevel=2,
        )
    if not kept:
        return combined

    order = sorted(kept)
    position = {i: k for k, i in enumerate(order)}
    connector_start = len(nodes)
    ferry_start = connector_start + len(order)
    for _ in range(2):  # connector nodes, then ferry nodes, same order
        nodes.extend([terminals[i]["lat"], terminals[i]["lon"]] for i in order)
    graph.extend({} for _ in range(2 * len(order)))
    for i in order:
        connector, ferry_node = connector_start + position[i], ferry_start + position[i]
        road_idx, road_km = kept[i]
        graph[connector][ferry_node] = graph[ferry_node][connector] = 0.001
        graph[connector][road_idx] = graph[road_idx][connector] = road_km
    for a, b, km in links:
        if a in kept and b in kept:
            fa, fb = ferry_start + position[a], ferry_start + position[b]
            route = (sea_routes or {}).get((min(a, b), max(a, b)))
            if route is None:
                graph[fa][fb] = graph[fb][fa] = km
                continue
            # a chain of ferry nodes along the water; the waypoints run from the lower
            # terminal index to the higher one, so the chain starts at that terminal
            first, last = (fa, fb) if a < b else (fb, fa)
            chain = [first]
            for lat_lon in route["waypoints"]:
                chain.append(len(nodes))
                nodes.append(list(lat_lon))
                graph.append({})
            chain.append(last)
            for u, v, edge_km in zip(chain, chain[1:], route["edge_km"]):
                graph[u][v] = min(edge_km, graph[u].get(v, edge_km))
                graph[v][u] = graph[u][v]
    mode_ranges.append(ModeRange(connector_start, ferry_start, "connector"))
    mode_ranges.append(ModeRange(ferry_start, len(nodes), "ferry"))  # terminals, then the sea-path waypoints
    return GeoGraph(graph=graph, nodes=nodes)


def build_combined_graph(ports_list, airports_list, inland_port_coords=(), connector_caps=None, ferry_network=None):
    """One-time, expensive construction. Returns (combined_geograph,
    mode_ranges, component_of, hub_type_ranges) IN REAL KM - no cost scaling
    at all. See scale_combined_graph for turning this into a product-class-
    specific, cost-weighted graph. hub_type_ranges classifies each connector
    node as "sea_port" or "hub" (see _compute_hub_type_ranges) - used by
    scale_combined_graph to price the one-time hub-transfer fee.

    Building in real km once and scaling afterward (rather than scaling each
    sub-network before merging, then repeating the whole load+merge for
    every product class) is deliberate: confirmed directly against scgraph's
    source that this produces an IDENTICAL combined graph either way -
    GeoGraph.add_coord_node's auto-generated "connector"/last-mile edges are
    always haversine * circuity, independent of whether the graph being
    merged in was pre-scaled, and merge_with_other_geograph copies the other
    graph's edge weights in verbatim. So scaling can safely happen AFTER
    merging instead of before, and since compute_components/mode_ranges are
    both weight-independent (components only look at which nodes connect,
    not the weight; mode_ranges is index bookkeeping), the one expensive
    part of this function (loading 5 networks, every merge_with_other_geograph
    call, the full BFS) now happens exactly once ever, no matter how many
    product classes exist - see the implementation plan for the full
    reasoning and the measured cost this replaced (~10-12 min PER CLASS,
    repeating this entire function from scratch each time).

    component_of maps each node index to a connected-component id,
    precomputed once so journey_for_pair can check reachability WITHOUT
    ever calling get_shortest_path on a pair it already knows is
    unreachable (see journey_for_pair's docstring for why this matters
    beyond performance - it's a required workaround for a real scgraph bug).

    Seeded with sea (smallest network); road and rail merged in via the
    same port coordinates (a river-mouth port is a real sea/river transfer
    point); waterway merged in via port_coords PLUS inland_port_coords
    (e.g. inland_ports.load_inland_ports() - real river/canal ports the
    World Port Index doesn't cover, like Duisburg/Strasbourg/Mannheim/
    Vienna's Freudenau harbour) concatenated into ONE connection-node list
    for a single merge - merging the same waterway graph twice (once per
    list) would duplicate its nodes/edges in combined, since each
    merge_with_other_geograph call appends its own copy. inland_port_coords
    defaults to empty so existing callers keep working unmodified; air
    merged in via airport coordinates (disjoint from ports - air never
    bridges directly to sea).

    ferry_network: (terminals, links) from ferry.load_ferry_network, added after the
    five merges by add_ferry_network; None (the default) builds a graph without ferries."""
    sea = network_graph.exclude_arctic_edges(network_graph.load_sea_geograph())
    road = network_graph.load_road_geograph()
    rail = network_graph.load_rail_geograph()
    waterway = network_graph.load_waterway_geograph()
    air = network_graph.build_air_geograph(airports_list)

    port_coords = [[p["lat"], p["lon"]] for p in ports_list]
    airport_coords = [[a["lat"], a["lon"]] for a in airports_list]
    waterway_coords = port_coords + [[p["lat"], p["lon"]] for p in inland_port_coords]

    sea_routes = None
    if ferry_network is not None and ferry_network[0]:
        # Before the merges: they extend `sea` in place, and the ferries must follow the
        # bare sea network, not the connectors the port merges hang on it.
        terminals, links = ferry_network
        sea_routes, problems = ferry.route_links_over_sea(terminals, links, sea.graph_object.graph, sea.nodes)
        if problems:
            warnings.warn(
                f"{len(problems)} ferry links keep a straight edge (no usable sea path): " + "; ".join(problems),
                stacklevel=2,
            )

    mode_ranges = [ModeRange(0, len(sea.nodes), "sea")]
    combined = sea
    _do_merge(combined, road, port_coords, "road", mode_ranges)
    _do_merge(combined, rail, port_coords, "rail", mode_ranges)
    _do_merge(combined, waterway, waterway_coords, "waterway", mode_ranges)
    _do_merge(combined, air, airport_coords, "air", mode_ranges)
    if ferry_network is not None:
        combined = add_ferry_network(combined, mode_ranges, *ferry_network, sea_routes=sea_routes)

    # After the merges, before the components: a hub that lost its only link to a
    # network must not keep that network in the same component.
    prune_long_connector_edges(combined.graph_object.graph, mode_ranges, connector_caps)
    component_of = compute_components(combined.graph_object.graph)
    hub_type_ranges = _compute_hub_type_ranges(mode_ranges, len(port_coords))
    return combined, mode_ranges, component_of, hub_type_ranges


def _graph_per_km(cost_factors, mode):
    """Per-real-km weight the combined graph carries for `mode`. Road edges are
    priced at the LONG-haul rate ("road_long", see config.ROAD_FREE_HOURS) so the
    router avoids long truck runs; road_free_rebate hands the difference back
    for the free distance of the chosen route. A bundle without "road_long"
    (e.g. hand-made test factors) prices road at plain cost_factors["road"]."""
    if mode == "road":
        return cost_factors.get("road_long", cost_factors["road"])
    return cost_factors[mode]


def _graph_fixed_cost(cost_factors, mode):
    """Fixed EUR/tonne charged once per same-mode edge of `mode`. Only air has
    one: every air-air edge is one flight leg (config.AIR_FIXED_COST_EUR_PER_TONNE).
    Approach/last-mile edges and connector edges are not flights and never
    carry it. Bundles without "air_fixed" (hand-made test factors) charge 0."""
    return cost_factors.get("air_fixed", 0.0) if mode == "air" else 0.0


def scale_combined_graph(combined_km, mode_ranges, cost_factors=None, hub_type_ranges=()):
    """Return a NEW GeoGraph, same nodes (deep-copied, per
    network_graph.scale_geograph_weights's existing convention) as
    combined_km, with every edge priced under generalized cost - the cheap
    per-product-class step that replaces rebuilding the whole graph. Mirrors
    _edge_modes_and_km's own mode/hub classification exactly (the only other
    place this logic exists, kept consistent on purpose):

    - same real mode on both endpoints (not "connector"): weight * _graph_per_km(mode)
      (the long-haul rate for road) + _graph_fixed_cost(mode) (per-flight cost for air).
    - exactly one endpoint is "connector" (an "approach"/last-mile edge -
      the hub's own snap into its real network): weight * cost_factors[edge_mode]
      PLUS half of that hub's one-time transfer fee
      (cost_factors["half_transfer_cost"][hub_type]). Every genuine physical
      hub-crossing always consumes exactly two approach edges, however many
      zero-weight connector<->connector edges lie topologically between them
      (see _compute_hub_type_ranges / the implementation plan's "star
      topology" finding) - so splitting the fee 50/50 across approach edges
      collects exactly one full fee per crossing, regardless of hop count.
    - both endpoints "connector" (a hub-to-hub transfer edge between two
      merges' connector nodes for the same physical hub): left untouched,
      fee 0 - these are already real km via haversine*circuity, and pricing
      them too would double-count the transfer fee already on the approach
      edges either side.

    hub_type_ranges=() (default, matching cost_factors lacking
    "half_transfer_cost") makes every hub_type resolve to None and every fee
    lookup return 0.0 - reproducing the pre-generalized-cost "connector edges
    untouched" behaviour exactly, so callers that don't pass it are unaffected.

    cost_factors=None (default) resolves to config.PRODUCT_CLASSES[config.DEFAULT_PRODUCT_CLASS]."""
    cost_factors = cost_factors or config.PRODUCT_CLASSES[config.DEFAULT_PRODUCT_CLASS]
    half_fee = cost_factors.get("half_transfer_cost", {})
    mode_of = [None] * len(combined_km.nodes)
    for r in mode_ranges:
        for i in range(r.start, r.end):
            mode_of[i] = r.mode
    hub_of = _flatten_hub_types(hub_type_ranges, len(combined_km.nodes))

    scaled_graph = []
    for u, edges in enumerate(combined_km.graph_object.graph):
        mode_u = mode_of[u]
        new_edges = {}
        for v, weight in edges.items():
            mode_v = mode_of[v]
            if mode_u == mode_v and mode_u != "connector":
                new_edges[v] = weight * _graph_per_km(cost_factors, mode_u) + _graph_fixed_cost(cost_factors, mode_u)
            elif "connector" in (mode_u, mode_v) and mode_u != mode_v:
                edge_mode = mode_v if mode_u == "connector" else mode_u
                hub_type = hub_of[u] if mode_u == "connector" else hub_of[v]
                new_edges[v] = weight * _graph_per_km(cost_factors, edge_mode) + half_fee.get(hub_type, 0.0)
            else:
                new_edges[v] = weight  # connector<->connector transfer edge: untouched, fee already on the approach edges
        scaled_graph.append(new_edges)
    return GeoGraph(graph=scaled_graph, nodes=copy.deepcopy(combined_km.nodes))


def load_or_build_combined_graph(
    ports_list, airports_list, inland_port_coords=(), cost_factors=None,
    cache_path=config.COMBINED_GRAPH_CACHE_PKL, use_cache=True,
):
    """load_or_build_km_graph, then scale_combined_graph(..., cost_factors) in
    memory - see load_or_build_km_graph for the cache rules. Returns (scaled
    combined, mode_ranges, component_of, hub_type_ranges)."""
    combined_km, mode_ranges, component_of, hub_type_ranges = load_or_build_km_graph(
        ports_list, airports_list, inland_port_coords, cache_path, use_cache
    )
    combined = scale_combined_graph(combined_km, mode_ranges, cost_factors, hub_type_ranges)
    return combined, mode_ranges, component_of, hub_type_ranges


def load_or_build_km_graph(
    ports_list, airports_list, inland_port_coords=(), cache_path=config.COMBINED_GRAPH_CACHE_PKL, use_cache=True,
):
    """Like build_combined_graph, but reads/writes a pickle cache of its
    (real-km) result at cache_path - turns the ~10-12 min cold build into
    ~3-5s on every later invocation. Returns the unscaled real-km graph,
    (combined_km, mode_ranges, component_of, hub_type_ranges); the cache is
    shared across every product class, since scaling
    (scale_combined_graph) happens after the cache read, not before.

    Caches four pieces (graph, nodes, mode_ranges, component_of,
    hub_type_ranges) together, not just the graph - mode_ranges/component_of/
    hub_type_ranges are cheap to pickle but expensive (component_of) or
    fiddly (hub_type_ranges) to recompute. GeoGraph(graph=..., nodes=...)
    already rebuilds .geokdtree from nodes on construction, so it doesn't
    need caching too.

    The cache is unversioned, same as JOURNEYS_PAIRS_JSONL - delete
    cache_path manually (or pass use_cache=False) after changing a scgraph
    dataset version or inland_port_coords, since neither is auto-detected.
    Changing a MODE_*/URGENCY_*/config.PRODUCT_CLASSES value does NOT require
    deleting this cache - cost factors are no longer baked into it, only
    applied afterward. A cache written before hub_type_ranges existed is
    missing that key and is treated as a cache miss (silent rebuild), not a
    crash - so no manual deletion is required for THIS specific change,
    though doing it once is still recommended for a clean first run.

    The cache also records a network fingerprint - the hub connector caps it was
    pruned with (config.HUB_CONNECT_MAX_KM) and which waterway network it was built
    from (waterway.selection_fingerprint: the discharge threshold, or a hash of the
    navigable-rivers whitelist) and which ferry network (ferry.fingerprint: tiers, a
    hash of the routes CSV, the sailing circuity and the terminal road cap). A cache without it, or with a different one, is a
    miss and is rebuilt: pruned edges cannot be restored and the merged waterway
    nodes cannot be swapped, so there is no in-place upgrade."""
    fingerprint = _network_fingerprint()
    cached = None
    if use_cache and cache_path.exists():
        with open(cache_path, "rb") as f:
            cached = _CacheUnpickler(f).load()
        if "hub_type_ranges" not in cached:
            cached = None  # pre-generalized-cost cache format - treat as a miss
        elif cached.get("network_fingerprint") != fingerprint:
            cached = None  # built with other caps / another waterway network

    if cached is not None:
        combined_km = GeoGraph(graph=cached["graph"], nodes=cached["nodes"])
        mode_ranges, component_of = cached["mode_ranges"], cached["component_of"]
        hub_type_ranges = cached["hub_type_ranges"]
    else:
        combined_km, mode_ranges, component_of, hub_type_ranges = build_combined_graph(
            ports_list, airports_list, inland_port_coords, fingerprint["connector_caps"], ferry.load_ferry_network()
        )
        _write_graph_cache(cache_path, combined_km, mode_ranges, component_of, hub_type_ranges, fingerprint)

    return combined_km, mode_ranges, component_of, hub_type_ranges


def _network_fingerprint():
    """What the cached graph's topology depends on besides the port/airport/rail/
    road/sea inputs: the hub connector caps, the selected waterway network and the
    selected ferry network."""
    return {
        "connector_caps": dict(config.HUB_CONNECT_MAX_KM),
        "waterway": waterway.selection_fingerprint(),
        "ferry": ferry.fingerprint(),
    }


class _CacheUnpickler(pickle.Unpickler):
    """Reads caches written before the package was renamed transport -> turnip (v1.1.0):
    their ModeRange / HubTypeRange tuples point at `transport.journey`."""

    def find_class(self, module, name):
        if module == "transport" or module.startswith("transport."):
            module = "turnip" + module[len("transport"):]
        return super().find_class(module, name)


def _write_graph_cache(cache_path, combined_km, mode_ranges, component_of, hub_type_ranges, fingerprint):
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with open(cache_path, "wb") as f:
        pickle.dump(
            {
                "graph": combined_km.graph_object.graph,
                "nodes": combined_km.nodes,
                "mode_ranges": mode_ranges,
                "component_of": component_of,
                "hub_type_ranges": hub_type_ranges,
                "network_fingerprint": fingerprint,
            },
            f,
            protocol=pickle.HIGHEST_PROTOCOL,
        )


def compute_components(graph):
    """BFS over the adjacency list (list of {neighbor_idx: weight} dicts) ->
    list mapping each node index to a component id."""
    n = len(graph)
    component_of = [-1] * n
    next_component_id = 0
    for start in range(n):
        if component_of[start] != -1:
            continue
        q = deque([start])
        component_of[start] = next_component_id
        while q:
            node = q.popleft()
            for neighbor in graph[node]:
                if neighbor != node and component_of[neighbor] == -1:
                    component_of[neighbor] = next_component_id
                    q.append(neighbor)
        next_component_id += 1
    return component_of


def node_to_mode(idx, mode_ranges):
    for r in mode_ranges:
        if r.start <= idx < r.end:
            return r.mode
    raise ValueError(f"node index {idx} not in any known mode range")


def _edge_modes_and_km(combined, path, mode_ranges, cost_factors=None, hub_type_ranges=()):
    """List of (mode, real_km) per traversed edge in `path` (a node-index
    list from get_shortest_path(output_path=True)). mode is one of
    "road"/"rail"/"sea"/"air"/"waterway"/"ferry"/"transfer". Real km is recovered by dividing
    the stored (cost-scaled) weight back by that mode's cost factor - except:
    an approach/last-mile edge (exactly one endpoint is "connector") first
    has half its hub's transfer fee (cost_factors["half_transfer_cost"][hub_type])
    subtracted before dividing, mirroring scale_combined_graph's addition of
    that same amount; a hub-to-hub transfer edge (both endpoints "connector")
    is already real km (haversine*circuity, never cost-scaled), needing
    neither subtraction nor division.

    cost_factors=None (default) uses the module-level COST_FACTORS dict
    (today's single global set) - pass the SAME cost_factors bundle that
    built `combined` (e.g. one of config.PRODUCT_CLASSES's entries) when
    `combined` is a product-class graph, or this will un-scale with the
    wrong factors and silently produce wrong real-km figures. Likewise pass
    the SAME hub_type_ranges `combined` was scaled with.

    Uses combined.graph_object.unreduced_graph, NOT .graph, for the [u][v]
    lookup - deliberately. `.graph` is a property: before combined.reduce()
    is ever called it points at the real adjacency list (same as
    .unreduced_graph), but once reduce() has been called anywhere on this
    object, `.graph` silently starts returning the sparser reduced_graph
    instead (only shortcut edges between boundary nodes - most fine-grained
    [u][v] lookups on it raise KeyError). get_shortest_path's returned path
    is expanded back to real, fine-grained original node ids regardless of
    reduction, so unreduced_graph is the correct - and only correct -
    source for their edge weights. unreduced_graph == graph when reduce()
    was never called, so this is a no-op change until reduction is used."""
    cost_factors = cost_factors or COST_FACTORS
    half_fee = cost_factors.get("half_transfer_cost", {})
    hub_of = _flatten_hub_types(hub_type_ranges, len(combined.nodes))
    edges = []
    for u, v in zip(path, path[1:]):
        weight = combined.graph_object.unreduced_graph[u][v]
        mode_u = node_to_mode(u, mode_ranges)
        mode_v = node_to_mode(v, mode_ranges)
        if mode_u == mode_v and mode_u != "connector":
            edges.append((mode_u, (weight - _graph_fixed_cost(cost_factors, mode_u)) / _graph_per_km(cost_factors, mode_u)))
        elif "connector" in (mode_u, mode_v) and mode_u != mode_v:
            edge_mode = mode_v if mode_u == "connector" else mode_u
            hub_type = hub_of[u] if mode_u == "connector" else hub_of[v]
            fee = half_fee.get(hub_type, 0.0)
            edges.append((edge_mode, (weight - fee) / _graph_per_km(cost_factors, edge_mode)))
        else:
            # both endpoints are connector nodes - a later merge's connector
            # snapping onto an earlier merge's connector for the same
            # physical hub. Expected near-zero length; not attributed to
            # any single mode.
            edges.append(("transfer", weight))
    return edges


def _totals_from_edges(edges):
    totals = {"road": 0.0, "rail": 0.0, "sea": 0.0, "air": 0.0, "waterway": 0.0, "ferry": 0.0, "transfer": 0.0}
    for mode, km in edges:
        totals[mode] += km
    return totals


def _sequence_from_edges(edges):
    """Compact ordered list of modes actually traversed, e.g. "road,sea,road" -
    collapses consecutive edges of the same mode, drops the transfer bucket."""
    sequence = []
    for mode, _km in edges:
        if mode != "transfer" and (not sequence or sequence[-1] != mode):
            sequence.append(mode)
    return ",".join(sequence) if sequence else None


def decompose_path_km(combined, path, mode_ranges, cost_factors=None, hub_type_ranges=()):
    return _totals_from_edges(_edge_modes_and_km(combined, path, mode_ranges, cost_factors, hub_type_ranges))


def _mode_sequence(combined, path, mode_ranges, cost_factors=None, hub_type_ranges=()):
    return _sequence_from_edges(_edge_modes_and_km(combined, path, mode_ranges, cost_factors, hub_type_ranges))


def road_runs(edges):
    """Km of each continuous road run in a path's [(mode, km)] edge list: a
    maximal stretch of road edges, ended by any other mode. "transfer" edges
    (two connector nodes of one hub, ~0 km) neither add to nor end a run."""
    runs, current = [], 0.0
    for mode, km in edges:
        if mode == "road":
            current += km
        elif mode != "transfer" and current:
            runs.append(current)
            current = 0.0
    if current:
        runs.append(current)
    return runs


def road_free_rebate(edges, cost_factors):
    """EUR/tonne to subtract from a path's graph cost: the graph prices every
    road km at the long-haul rate, but the first road_free_km of each
    continuous road run is driven at full speed (config.ROAD_FREE_HOURS).
    0.0 for factor bundles without the rule."""
    free_km = cost_factors.get("road_free_km", 0.0)
    rebate = cost_factors.get("road_rebate_per_km", 0.0)
    return rebate * sum(min(run, free_km) for run in road_runs(edges))


def _journey_for_indices(
    combined, mode_ranges, component_of, origin_idx, destination_idx, lat_a, lon_a, lat_b, lon_b,
    cost_factors=None, hub_type_ranges=(), with_path=False,
):
    """Does the actual work for journey_for_pair, given already-resolved
    origin/destination node indices - see journey_for_pair for the full
    docstring. Split out so compute_all_journeys can reuse the SAME
    origin/destination indices it already resolved once per country
    (via _build_country_node_index) instead of re-running
    combined.geokdtree.closest_idx() on every pair - that lookup is
    deterministic for a fixed graph, so re-deriving it ~30k times for
    ~245 distinct coordinates was pure waste. lat/lon are still needed
    here because get_shortest_path's own coordinate-based API performs
    its own internal snap regardless (see the roadmap for why bypassing
    that too wasn't judged worth the added complexity)."""
    if component_of[origin_idx] != component_of[destination_idx]:
        return {**_UNDECIDABLE_FIELDS, "undecidable_reason": "no_path"}

    try:
        # algorithm_fn="cached_shortest_path": computes the full shortest-
        # path tree from the origin on first use, then reuses it for every
        # later call with the same origin - matches compute_all_journeys'
        # actual iteration order exactly (fixed origin, ~122 destinations on
        # average). An earlier attempt to validate this (see README roadmap
        # item 2) hit wildly inconsistent timing on a different dev machine
        # and was shelved as inconclusive; re-validated on this machine via
        # scripts/spike_cached_shortest_path_validation.py using real
        # off-graph country-centroid queries (not synthetic on-graph
        # points), multiple repeated trials, and an explicit correctness
        # check: clean, reproducible ~17.8x mean speedup (first call per
        # origin ~3-4s builds the tree, every later call from that origin
        # ~0.01-0.09s), 0 mismatches across 293 compared distances. The
        # earlier noise did not reproduce here - see the roadmap for the
        # full writeup.
        result = combined.get_shortest_path(
            origin_node={"latitude": lat_a, "longitude": lon_a},
            destination_node={"latitude": lat_b, "longitude": lon_b},
            output_units="km",
            algorithm_fn="cached_shortest_path",
            output_path=True,
            silent=True,
        )
    except Exception as e:  # noqa: BLE001 - deliberately broad, same posture as scgraph's own error handling
        return {**_UNDECIDABLE_FIELDS, "undecidable_reason": f"{type(e).__name__}: {e}"}

    path = result["path"]
    factors = cost_factors or COST_FACTORS
    edges = _edge_modes_and_km(combined, path, mode_ranges, factors, hub_type_ranges)
    out = _result_from_edges(edges, result["length"], factors)
    if with_path:
        # Opt-in (the webapp's route geometry); the pipeline's checkpoint rows never carry it.
        out["route"] = {"path": path, "coordinate_path": result["coordinate_path"], "edges": edges}
    return out


def _result_from_edges(edges, length, factors):
    """The journey dict for a path's [(mode, real_km)] edges and its graph cost
    `length` (EUR per tonne, every road km at the long-haul rate)."""
    totals = _totals_from_edges(edges)
    return {
        "mode_sequence": _sequence_from_edges(edges),
        "road_km": round(totals["road"], 1),
        "rail_km": round(totals["rail"], 1),
        "sea_km": round(totals["sea"], 1),
        "air_km": round(totals["air"], 1),
        "waterway_km": round(totals["waterway"], 1),
        "ferry_km": round(totals["ferry"], 1),
        "transfer_km": round(totals["transfer"], 1),
        "total_km": round(sum(totals.values()), 1),
        # length is the total generalized cost of the path (EUR per tonne - see
        # config.py's generalized-cost section) with every road km at the
        # long-haul rate; road_free_rebate hands back the free 12 h of each
        # continuous road run, so this is the exact rule cost of the chosen route.
        "total_cost_eur_per_tonne": round(length - road_free_rebate(edges, factors), 2),
        "undecidable_reason": None,
    }


def journey_for_pair(
    combined, mode_ranges, component_of, lat_a, lon_a, lat_b, lon_b, cost_factors=None, hub_type_ranges=()
):
    """Cheapest multi-modal route between two coordinates. Returns a dict
    with mode_sequence, {road,rail,sea,air,waterway,transfer,total}_km,
    total_cost_eur_per_tonne, and undecidable_reason (None on success).

    cost_factors=None (default) un-scales with the module-level COST_FACTORS
    dict - pass the SAME cost_factors bundle (and hub_type_ranges) `combined`
    was built with (see build_combined_graph) when `combined` is a
    product-class graph.

    Checks origin/destination component membership BEFORE calling
    get_shortest_path, and returns "no_path" immediately if they differ,
    WITHOUT ever calling get_shortest_path. This isn't just a performance
    optimization: scgraph has a confirmed bug where get_shortest_path's
    exception handler unconditionally calls __cleanup_temp_nodes__() even
    when kdclosest snapping (the default, used here) never added a temp
    node in the first place - that cleanup then removes an unrelated real
    node from the graph, corrupting it for every subsequent query. Letting
    a "not connected" exception ever reach that handler on our shared,
    reused `combined` object is unsafe across the full pair-by-pair run.

    Thin wrapper around _journey_for_indices that resolves origin/
    destination node indices via a fresh KD-tree lookup - the right choice
    for one-off callers (tests, a future point-to-point webapp). The hot
    loop in compute_all_journeys instead calls _journey_for_indices
    directly with indices it already resolved once per country."""
    origin_idx = combined.geokdtree.closest_idx(point=(lat_a, lon_a))
    destination_idx = combined.geokdtree.closest_idx(point=(lat_b, lon_b))
    return _journey_for_indices(
        combined, mode_ranges, component_of, origin_idx, destination_idx, lat_a, lon_a, lat_b, lon_b,
        cost_factors, hub_type_ranges,
    )


def build_mode_kdtree(combined, mode_ranges, mode, component_of=None):
    """(GeoKDTree, index_map) scoped to just one mode's nodes - lets a caller
    find "the nearest ROAD node" specifically, rather than the nearest node
    across all modes (what combined.geokdtree gives). index_map[k] is the
    global node index of the tree's k-th point. Build once (a scan of ~560k
    road nodes) and reuse across many calls, not per-call.

    If component_of is given, the tree only contains nodes of the LARGEST
    connected component (the sea + ports network that everything overseas
    must reach). Without this, a country whose centroid sits next to a tiny
    isolated road fragment (real cases: Spain -> a 4-node fragment, Andorra
    41, Guadeloupe 52, DR Congo 12) would keep snapping onto that fragment
    and stay undecidable for every pair, even though the main network is only
    4-60 km away."""
    for r in mode_ranges:
        if r.mode == mode:
            ids = range(r.start, r.end)
            if component_of is not None:
                main = Counter(component_of).most_common(1)[0][0]
                ids = [i for i in ids if component_of[i] == main]
            else:
                ids = list(ids)
            return GeoKDTree(points=[combined.nodes[i] for i in ids]), ids
    raise ValueError(f"no {mode!r} range found in mode_ranges")


class PointSnap(NamedTuple):
    """Where a point enters the graph (see snap_point). node_idx is the node the
    search starts or ends on and (lat, lon) its coordinate - the coordinate handed
    to get_shortest_path, which then adds no off-graph km of its own. road_idx is
    the nearest main-network ROAD node, kept for the no_path retry. approach_km is
    the point -> node distance already inflated by config.CONNECTOR_CIRCUITY, priced
    as short-haul road and counted in road_km."""

    node_idx: int
    road_idx: int
    lat: float
    lon: float
    approach_km: float


def snap_cap_km(area_km2=None):
    """Longest point -> road-node snap allowed for a point of a country of this
    area: config.MAX_SNAP_APPROACH_KM, lowered to SNAP_AREA_FACTOR x sqrt(area)
    (never below SNAP_MIN_KM) so a tiny island cannot snap across the water.
    area_km2 None/0 (unknown) means no area guard."""
    cap = config.MAX_SNAP_APPROACH_KM
    if area_km2:
        cap = min(cap, max(config.SNAP_MIN_KM, config.SNAP_AREA_FACTOR * math.sqrt(area_km2)))
    return cap


def snap_point(combined, mode_ranges, component_of, road_kdtree, lat, lon, area_km2=None):
    """PointSnap for a point. The nearest node of ANY mode used to be the entry,
    so a point beside an isolated rail or river fragment started on that
    fragment and escaped it by a short flight or a thousands-of-km river run. The
    rule now:

    1. the nearest any-mode node is a main-network road node: keep it;
    2. else, if the nearest main-network road node is within snap_cap_km(area_km2):
       snap to it;
    3. else keep the any-mode node (islands and remote points - the road retry in
       journey_for_pair_with_road_fallback still catches a no_path).

    "Main network" is road_kdtree's own filter (build_mode_kdtree with
    component_of). Whatever the node, the approach leg is priced as road."""
    any_idx = combined.geokdtree.closest_idx(point=(lat, lon))
    tree, index_map = road_kdtree
    road_idx = index_map[tree.closest_idx(point=(lat, lon))]
    any_is_main_road = node_to_mode(any_idx, mode_ranges) == "road" and component_of[any_idx] == component_of[road_idx]
    node_idx = any_idx
    if not any_is_main_road:
        road_km = geopy.distance.distance((lat, lon), tuple(combined.nodes[road_idx])).km
        if road_km <= snap_cap_km(area_km2):
            node_idx = road_idx
    node_lat, node_lon = combined.nodes[node_idx]
    km = geopy.distance.distance((lat, lon), (node_lat, node_lon)).km * config.CONNECTOR_CIRCUITY
    return PointSnap(node_idx, road_idx, node_lat, node_lon, km)


def _with_approach(result, start_km, end_km, cost_factors):
    """result plus the two approach legs (point -> entry node at each end): their
    km go into road_km and total_km, their cost at the short-haul road rate into
    total_cost_eur_per_tonne, and "road" is written at the matching end of the mode
    sequence when the leg is at least config.APPROACH_SEQUENCE_MIN_KM and the
    sequence does not already start/end on road."""
    approach = start_km + end_km
    if result["undecidable_reason"] is not None or approach <= 0:
        return result
    result = dict(result)
    result["road_km"] = round(result["road_km"] + approach, 1)
    result["total_km"] = round(result["total_km"] + approach, 1)
    result["total_cost_eur_per_tonne"] = round(
        result["total_cost_eur_per_tonne"] + approach * (cost_factors or COST_FACTORS)["road"], 2
    )
    seq = result["mode_sequence"] or ""
    if start_km >= config.APPROACH_SEQUENCE_MIN_KM and not seq.startswith("road"):
        seq = "road," + seq if seq else "road"
    if end_km >= config.APPROACH_SEQUENCE_MIN_KM and not seq.endswith("road"):
        seq = seq + ",road"
    result["mode_sequence"] = seq
    return result


def _with_snaps(result, start_snap, end_snap):
    """result with the entry/exit PointSnaps added to its "route" (only present
    when the search ran with_path=True); unchanged otherwise."""
    if "route" in result:
        result["route"] = {**result["route"], "start_snap": start_snap, "end_snap": end_snap}
    return result


def journey_for_pair_with_road_fallback(
    combined, mode_ranges, component_of, road_kdtree, lat_a, lon_a, lat_b, lon_b,
    origin_snap=None, dest_snap=None, cost_factors=None, hub_type_ranges=(),
    area_a=None, area_b=None, with_path=False, journey_fn=None,
):
    """The pipeline's journey for one pair of points: both endpoints enter the
    graph where snap_point puts them (pass origin_snap/dest_snap to reuse a snap
    already resolved once per point, as compute_all_journeys does; None derives it
    here, with area_a/area_b for the area guard), the search runs between those
    nodes, and the two approach legs are priced as road and added
    (_with_approach).

    If that comes back undecidable with "no_path", retries with every endpoint
    whose snapped node is NOT in the same component as its nearest main-network
    road node forced onto that road node. This catches a point whose any-mode
    snap landed on an isolated fragment with the main network out of the road
    snap's reach (Spain -> a 4-node road fragment, Andorra 41, Guadeloupe 52, DR
    Congo 12, Australia and New Zealand rail fragments). A forced endpoint further
    than config.MAX_SNAP_APPROACH_KM from the main network is refused (the
    original no_path stands): a genuinely remote point must not be teleported onto
    the network. The retry's approach leg is priced like any other.

    with_path=True adds result["route"] = {"path", "coordinate_path", "edges",
    "start_snap", "end_snap"} to a decided result (the graph path and the
    PointSnaps it entered and left through - the retry's forced ones when it
    was needed); the default leaves the result's fields exactly as before.

    journey_fn(origin_idx, destination_idx, lat_a, lon_a, lat_b, lon_b) -> result
    replaces the scgraph search (routing_engine.journey_fn); the snapping, retry
    and approach pricing around it stay this function's."""
    if journey_fn is None:
        def journey_fn(o_idx, d_idx, lat_o, lon_o, lat_d, lon_d):
            return _journey_for_indices(
                combined, mode_ranges, component_of, o_idx, d_idx, lat_o, lon_o, lat_d, lon_d,
                cost_factors, hub_type_ranges, with_path,
            )
    if origin_snap is None:
        origin_snap = snap_point(combined, mode_ranges, component_of, road_kdtree, lat_a, lon_a, area_a)
    if dest_snap is None:
        dest_snap = snap_point(combined, mode_ranges, component_of, road_kdtree, lat_b, lon_b, area_b)
    primary = journey_fn(
        origin_snap.node_idx, dest_snap.node_idx, origin_snap.lat, origin_snap.lon, dest_snap.lat, dest_snap.lon
    )
    if primary["undecidable_reason"] != "no_path":
        return _with_snaps(
            _with_approach(primary, origin_snap.approach_km, dest_snap.approach_km, cost_factors), origin_snap, dest_snap
        )

    forced = []
    for (lat, lon), snap in (((lat_a, lon_a), origin_snap), ((lat_b, lon_b), dest_snap)):
        if component_of[snap.node_idx] == component_of[snap.road_idx]:
            forced.append(snap)
            continue
        road_lat, road_lon = combined.nodes[snap.road_idx]
        straight_km = geopy.distance.distance((lat, lon), (road_lat, road_lon)).km
        if straight_km > config.MAX_SNAP_APPROACH_KM:
            return primary  # too remote to force onto the network - keep the original result
        forced.append(PointSnap(snap.road_idx, snap.road_idx, road_lat, road_lon, straight_km * config.CONNECTOR_CIRCUITY))

    result = journey_fn(
        forced[0].node_idx, forced[1].node_idx, forced[0].lat, forced[0].lon, forced[1].lat, forced[1].lon
    )
    if result["undecidable_reason"] is not None:
        return primary  # forced-road retry still failed - keep the original result
    return _with_snaps(_with_approach(result, forced[0].approach_km, forced[1].approach_km, cost_factors), *forced)


ROLE_KEY_SEP = "|"


def role_point_key(alpha_2, role, crop=None):
    """"FR|cultivation" - or, for a crop-specific cultivation point,
    "BR|cultivation|coffee". Crop names are CROPGRIDS filename stems
    (lowercase alphanumeric), so they can never contain ROLE_KEY_SEP."""
    key = f"{alpha_2}{ROLE_KEY_SEP}{role}"
    return f"{key}{ROLE_KEY_SEP}{crop}" if crop else key


def split_role_key(key):
    """(alpha_2, role, crop) - ("FR", "cultivation", None) from
    "FR|cultivation", ("BR", "cultivation", "coffee") from
    "BR|cultivation|coffee". Always a 3-tuple so callers never have to
    branch on key shape."""
    parts = key.split(ROLE_KEY_SEP, 2)
    return parts[0], parts[1], (parts[2] if len(parts) == 3 else None)


def build_role_points(countries, role_points, cultivation_by_crop=None):
    """One point dict per (country, role) in `role_points`
    ({(alpha_2, role): {"lat", "lon", "source"}}, from
    country_points.load_role_points): alpha_2 = the unique "XX|role" key the
    engine keys everything by, plus country/role/crop/source for later
    stages (crop is None except for crop-specific cultivation points).

    cultivation_by_crop: optional {(alpha_2, crop): {"lat", "lon", "source"}}
    (country_points.load_cultivation_by_crop_points). When given, it REPLACES
    role_points' single all-crops cultivation point per country with one
    point per (country, crop), keyed "XX|cultivation|crop" - processing and
    consumption are untouched (their rasters aren't crop-specific). Only
    cultivation-involving legs need the crop dimension; role_leg_pairs then
    multiplies out naturally, since it groups strictly on each point's
    `role` field, which is still literally "cultivation" for every crop
    point. Crops within a country are ordered alphabetically, so point
    order (and therefore checkpoint/run order) stays deterministic."""
    crops_by_country = {}
    if cultivation_by_crop is not None:
        for alpha_2, crop in sorted(cultivation_by_crop):
            crops_by_country.setdefault(alpha_2, []).append(crop)
    roles = {r for (_, r) in role_points}
    if cultivation_by_crop is not None:
        roles.add("cultivation")

    points = []
    for c in countries:
        alpha_2 = c["alpha_2"]
        for role in sorted(roles):
            if role == "cultivation" and cultivation_by_crop is not None:
                entries = [(crop, cultivation_by_crop[(alpha_2, crop)]) for crop in crops_by_country.get(alpha_2, [])]
            elif (alpha_2, role) in role_points:
                entries = [(None, role_points[(alpha_2, role)])]
            else:
                continue
            for crop, p in entries:
                points.append(
                    {
                        "alpha_2": role_point_key(alpha_2, role, crop),
                        "country": alpha_2,
                        "role": role,
                        "crop": crop,
                        "lat": p["lat"],
                        "lon": p["lon"],
                        "source": p["source"],
                        "area_km2": c.get("area_km2"),
                    }
                )
    return points


def role_leg_pairs(points, legs=None):
    """Ordered (origin_point, destination_point) pairs for each (role_from,
    role_to) leg in `legs` (default config.ROLE_LEGS), across DIFFERENT
    countries only - a leg inside one country is not routed on the network but
    taken from the within-country table. A same-role leg (P->P) keeps one
    direction only (a["country"] < b["country"]): the graph is undirected and
    postprocess.get_journey reads the pair either way. Origins of a leg (and,
    across legs, the same origin point) are contiguous, so _group_pairs_by_origin
    builds one task, hence one shortest-path tree, per origin point."""
    legs = config.ROLE_LEGS if legs is None else legs
    by_role = {}
    for p in points:
        by_role.setdefault(p["role"], []).append(p)
    return [
        (a, b)
        for role_from, role_to in legs
        for a in by_role.get(role_from, [])
        for b in by_role.get(role_to, [])
        if (a["country"] < b["country"] if role_from == role_to else a["country"] != b["country"])
    ]


def expected_role_pair_count(n_countries, legs=None):
    """Number of between-country journeys role_leg_pairs yields for
    n_countries countries with one point per role: n(n-1) per leg between two
    different roles, n(n-1)/2 per same-role leg."""
    legs = config.ROLE_LEGS if legs is None else legs
    n = n_countries
    return sum(n * (n - 1) // 2 if a == b else n * (n - 1) for a, b in legs)


def replace_unroutable_points(points, countries, combined, mode_ranges, road_kdtree, component_of):
    """Returns (points, replaced_keys). A raster-derived point that snap_point
    leaves off the main network (no road node of it within the snap cap) AND whose
    nearest main-network road node is further than config.MAX_SNAP_APPROACH_KM
    would make every one of its ~490 journeys undecidable (the road fallback
    refuses it), so it is replaced by its country centroid - which the centroid
    run already routes - and flagged source="centroid_fallback_network". Real
    case: DR Congo's cultivation point. Deterministic for a fixed graph, and run
    once in the main process before workers start, so every worker sees the same
    points."""
    centroids = {c["alpha_2"]: (c["lat"], c["lon"]) for c in countries}
    node_index = _build_country_node_index(combined, mode_ranges, component_of, road_kdtree, points)
    main = Counter(component_of).most_common(1)[0][0]
    out, replaced = [], []
    for p in points:
        snap = node_index[p["alpha_2"]]
        if p["source"] == "raster_medoid" and component_of[snap.node_idx] != main:
            approach_km = geopy.distance.distance((p["lat"], p["lon"]), tuple(combined.nodes[snap.road_idx])).km
            if approach_km > config.MAX_SNAP_APPROACH_KM:
                p = {**p, "lat": centroids[p["country"]][0], "lon": centroids[p["country"]][1],
                     "source": "centroid_fallback_network"}
                replaced.append(p["alpha_2"])
        out.append(p)
    return out, replaced


def prepare_role_run(
    countries, role_points, ports_list, airports_list, inland_port_coords=(), use_graph_cache=True,
    cultivation_by_crop=None,
):
    """(points, pairs, replaced_keys) for a role-legs run: builds the role
    points, replaces any that cannot reach the network (replace_unroutable_points,
    needs the graph, ~10 s from the cache), and generates the ordered leg pairs.

    cultivation_by_crop (optional, see build_role_points): route one
    cultivation point per (country, crop) instead of one all-crops point per
    country. Leaves the number of legs unchanged but multiplies the
    cultivation-origin count (and so the pair count) by up to ~173 - see the
    "Per-crop cultivation legs" plan for what that does to runtime and to
    the memory of the pair list / checkpoint-key set at that scale."""
    combined, mode_ranges, component_of, _hub_type_ranges = load_or_build_combined_graph(
        ports_list, airports_list, inland_port_coords, use_cache=use_graph_cache
    )
    road_kdtree = build_mode_kdtree(combined, mode_ranges, "road", component_of)
    points = build_role_points(countries, role_points, cultivation_by_crop)
    points, replaced = replace_unroutable_points(points, countries, combined, mode_ranges, road_kdtree, component_of)
    return points, role_leg_pairs(points), replaced


def dedupe_points_by_coordinates(points):
    """(unique_points, alias): points with the same (country, role, lat, lon)
    - rounded to 6 decimals, ~0.1 m - collapse onto the FIRST one seen.
    alias = {point_key: canonical_key} for every collapsed point (canonical
    ones are not in it: look up with alias.get(key, key)).

    A journey depends only on the origin COORDINATE (snapped to a graph
    node), never on which crop it stands for, so crops that fell back to
    their country's centroid (config.POINT_MIN_WEIGHTED_CELLS) have
    identical results and only need routing and checkpointing once. Run it
    AFTER replace_unroutable_points, so points replaced by their centroid
    collapse too. Country and role are part of the identity: two countries
    (or a cultivation and a processing point) that happen to share a
    coordinate must stay separate, since shards and pair exclusion are
    per-country. Real crop medoids are all distinct, so this removes
    exactly the fallback share, nothing more."""
    seen, unique, alias = {}, [], {}
    for p in points:
        ident = (p["country"], p["role"], round(p["lat"], 6), round(p["lon"], 6))
        canonical = seen.get(ident)
        if canonical is None:
            seen[ident] = p["alpha_2"]
            unique.append(p)
        else:
            alias[p["alpha_2"]] = canonical
    return unique, alias


def prepare_role_crop_run(
    countries, role_points, cultivation_by_crop, ports_list, airports_list, inland_port_coords=(),
    use_graph_cache=True, crops=None,
):
    """(cultivation_origins, destinations, alias, replaced_keys) for the
    per-crop role run - deliberately NO pair list (see crop_role_shards):
    ~21M pairs must never exist as one list. cultivation_origins are the
    deduplicated crop-specific cultivation points (dedupe_points_by_coordinates);
    destinations are every processing and consumption point. Only the
    cultivation-origin legs (config.CROP_ROLE_LEGS) are routed: processing ->
    consumption doesn't involve a crop and is already covered by the classic
    role run, and P->C is C->P read backwards.

    crops: optional list of crop names to restrict the run to (smoke-test one
    crop); an unknown name raises rather than silently routing nothing."""
    if crops is not None:
        wanted = set(crops)
        unknown = wanted - {crop for (_, crop) in cultivation_by_crop}
        if unknown:
            raise ValueError(f"unknown crop(s) {sorted(unknown)} - not in the cultivation-by-crop table")
        cultivation_by_crop = {k: v for k, v in cultivation_by_crop.items() if k[1] in wanted}

    combined, mode_ranges, component_of, _hub_type_ranges = load_or_build_combined_graph(
        ports_list, airports_list, inland_port_coords, use_cache=use_graph_cache
    )
    road_kdtree = build_mode_kdtree(combined, mode_ranges, "road", component_of)
    points = build_role_points(countries, role_points, cultivation_by_crop)
    points, replaced = replace_unroutable_points(points, countries, combined, mode_ranges, road_kdtree, component_of)
    origins, alias = dedupe_points_by_coordinates([p for p in points if p["role"] == "cultivation"])
    destinations = [p for p in points if p["role"] in ("processing", "consumption")]
    return origins, destinations, alias, replaced


def crop_role_shards(origins, destinations, shard_dir):
    """(shards, total_pairs) for compute_all_journeys's sharded mode: one
    shard per ORIGIN COUNTRY, each a (checkpoint_path, pairs_fn) whose
    pairs_fn builds only that country's pairs (role_leg_pairs restricted to
    config.CROP_ROLE_LEGS) when called - a shard is ~173 origins x ~490
    destinations, never the whole run. total_pairs is the analytic pair
    count (each origin against every destination in OTHER countries)."""
    by_country = {}
    for p in origins:
        by_country.setdefault(p["country"], []).append(p)
    dests_per_country = Counter(d["country"] for d in destinations)

    shards, total = [], 0
    for country in sorted(by_country):
        shard_origins = by_country[country]
        total += len(shard_origins) * (len(destinations) - dests_per_country[country])
        shards.append((
            Path(shard_dir) / f"{country}.jsonl",
            lambda o=shard_origins: role_leg_pairs(o + destinations, legs=config.CROP_ROLE_LEGS),
        ))
    return shards, total


def crop_shard_path(shard_dir, record):
    """Checkpoint file of a journey record of the per-crop run: the ORIGIN
    country's shard ("BR|cultivation|coffee" -> BR.jsonl)."""
    return Path(shard_dir) / f"{split_role_key(record['from'])[0]}.jsonl"


ALIASES_FILENAME = "_point_aliases.json"


def write_point_aliases(shard_dir, alias, replaced):
    """Persists dedupe_points_by_coordinates' alias map (and the points
    replace_unroutable_points swapped for their centroid) next to the
    shards: postprocess cannot recompute either - replacing unroutable
    points needs the graph. MERGES into any existing file (this run's
    entries win), so a later run over a different --crops subset doesn't
    erase the aliases an earlier one wrote."""
    path = Path(shard_dir) / ALIASES_FILENAME
    path.parent.mkdir(parents=True, exist_ok=True)
    merged = {"alias": {}, "replaced": []}
    if path.exists():
        with open(path, encoding="utf-8") as f:
            merged = json.load(f)
    merged["alias"].update(alias)
    merged["replaced"] = sorted(set(merged["replaced"]) | set(replaced))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(merged, f)


def load_point_aliases(shard_dir):
    """(alias, replaced) written by write_point_aliases; empty if the file
    doesn't exist yet."""
    path = Path(shard_dir) / ALIASES_FILENAME
    if not path.exists():
        return {}, []
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return data["alias"], data["replaced"]


class _BatchedJsonlWriter:
    """Buffers records and writes+flushes them config.CHECKPOINT_BATCH_SIZE
    at a time instead of once per record - this repo lives in a OneDrive-
    synced folder, which can add real per-write latency beyond a plain
    local disk. Always flushes any remaining buffered records on exit
    (including via an exception) so nothing computed is lost on a clean
    or crashing exit beyond the current, still-filling batch - the same
    "at most one batch of already-computed work redone on --resume" risk
    the old per-record flush already accepted at the single-record level."""

    def __init__(self, path, batch_size=None):
        self._file = open(path, "a", encoding="utf-8")
        self._batch_size = batch_size or config.CHECKPOINT_BATCH_SIZE
        self._buffer = []
        self.n_written = 0

    def write(self, record):
        self._buffer.append(json.dumps(record) + "\n")
        self.n_written += 1
        if len(self._buffer) >= self._batch_size:
            self._flush()

    def _flush(self):
        if self._buffer:
            self._file.writelines(self._buffer)
            self._file.flush()
            self._buffer = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self._flush()
        self._file.close()
        return False


class _ShardedJsonlWriter:
    """Same interface as _BatchedJsonlWriter, but routes every record to its
    own checkpoint file via path_for_record(record) -> Path (one file per
    origin country for the per-crop role run, so no single checkpoint - and
    no single resume-key set - ever has to hold the whole run). Files are
    opened lazily on first use and each keeps its own batch buffer, so up to
    one open handle per shard (~246) - well under Windows' 512-handle
    limit. Everything is flushed and closed on exit, including a crashing
    one."""

    def __init__(self, path_for_record, batch_size=None):
        self._path_for_record = path_for_record
        self._batch_size = batch_size
        self._writers = {}
        self.n_written = 0

    def write(self, record):
        path = self._path_for_record(record)
        writer = self._writers.get(path)
        if writer is None:
            path.parent.mkdir(parents=True, exist_ok=True)
            writer = self._writers[path] = _BatchedJsonlWriter(path, self._batch_size)
        writer.write(record)
        self.n_written += 1

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        for writer in self._writers.values():
            writer.__exit__(exc_type, exc, tb)
        return False


def _load_existing_keys(path):
    keys = set()
    if path.exists():
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    rec = json.loads(line)
                    keys.add((rec["from"], rec["to"]))
    return keys


COST_META_SUFFIX = ".meta.json"  # sidecar of a checkpoint file: <name>.jsonl.meta.json
SHARD_COST_META_FILENAME = "_cost.meta.json"  # one for a whole shard directory


def cost_factors_fingerprint(cost_factors=None):
    """Short hash of a class's cost bundle: everything a journey record depends on
    besides the graph, so two checkpoints with the same fingerprint can be mixed."""
    cost_factors = cost_factors or config.PRODUCT_CLASSES[config.DEFAULT_PRODUCT_CLASS]
    return hashlib.sha1(json.dumps(cost_factors, sort_keys=True).encode()).hexdigest()[:10]


def run_provenance():
    """What a run was built with besides the cost numbers: model version, the network
    fingerprint (connector caps, waterway and ferry selection) and the package/Python
    versions. Written next to the cost fingerprint in checkpoint sidecars and run stats,
    so a checkpoint from before a graph change can be told from one after it (release
    check in scripts/build_release.py). The network part is best-effort: it must never
    fail a run that has already computed for hours."""
    import sys
    from importlib import metadata

    from turnip import __version__

    try:
        network = _network_fingerprint()
    except Exception as exc:  # noqa: BLE001 - provenance only
        network = {"error": repr(exc)}
    try:
        scgraph_version = metadata.version("scgraph")
    except metadata.PackageNotFoundError:
        scgraph_version = None
    return {
        "model_version": __version__,
        "network_fingerprint": network,
        "scgraph_version": scgraph_version,
        "python_version": sys.version.split()[0],
    }


def checkpoint_meta_path(jsonl_path):
    return Path(jsonl_path).with_name(Path(jsonl_path).name + COST_META_SUFFIX)


def _check_checkpoint_cost(meta_path, has_records, cost_factors, resume=True):
    """Stops a run from appending journeys priced with one set of cost numbers to a
    checkpoint built with another. The sidecar `meta_path` records the fingerprint of
    the cost bundle; it is written when a checkpoint starts (or restarts with
    resume=False). Resuming with another fingerprint raises. A checkpoint that
    predates the sidecar cannot be verified: a warning, and no sidecar is written for
    it (that would assert numbers nobody checked)."""
    fingerprint = cost_factors_fingerprint(cost_factors)
    meta_path = Path(meta_path)
    if resume and has_records:
        if not meta_path.exists():
            print(f"WARNING: {meta_path.parent.name}/{meta_path.name} not found - this checkpoint predates the cost "
                  f"fingerprint, so it cannot be checked against the current cost parameters ({fingerprint}). "
                  f"If the parameters changed since it was written, it is stale: move it aside and rerun.", flush=True)
            return fingerprint
        recorded = json.loads(meta_path.read_text(encoding="utf-8")).get("cost_fingerprint")
        if recorded != fingerprint:
            raise RuntimeError(
                f"the checkpoint next to {meta_path} was built with cost fingerprint {recorded}, this run has "
                f"{fingerprint} (different cost parameters or product class). Resuming would mix the two: move or "
                f"delete the checkpoint and its {COST_META_SUFFIX} file, or rerun with the parameters it was built with."
            )
        return fingerprint
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    meta = {
        "cost_fingerprint": fingerprint,
        "params_fingerprint": config.DEFAULT_COST_PARAMS.fingerprint(),
        "params_file": str(config.COST_PARAMS_FILE or config.COST_PARAMETERS_CSV),
        "written_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        **run_provenance(),
    }
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return fingerprint


def _count_lines(path):
    """Non-empty lines in a checkpoint file - a cheap stand-in for "pairs
    already done" (no JSON parse), used for progress bars over many shards."""
    if not path.exists():
        return 0
    with open(path, "rb") as f:
        return sum(1 for line in f if line.strip())


def _shard_remaining(path, pairs_fn, resume):
    """(n_already_done, remaining_pairs) for ONE shard: loads only this
    shard's resume keys (never the whole run's) and materialises only this
    shard's pairs - the two structures that don't survive ~21M pairs when
    held for the whole run at once."""
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = _load_existing_keys(path) if resume else set()
    remaining = [(a, b) for a, b in pairs_fn() if (a["alpha_2"], b["alpha_2"]) not in existing]
    return len(existing), remaining


def _shard_task_stream(shards, node_index, resume, counters):
    """Lazily yields node-cluster tasks (see _cluster_origin_groups_by_node)
    for every shard in turn, shard by shard - each shard's pairs and resume
    keys exist only while that shard's tasks are being produced. With a
    multiprocessing.Pool this generator is consumed by the pool's task
    handler as workers free up (the task pipe blocks when full), so the
    number of pending tasks stays small too."""
    for path, pairs_fn in shards:
        n_existing, remaining = _shard_remaining(path, pairs_fn, resume)
        counters["existing"] += n_existing
        counters["remaining"] += len(remaining)
        yield from _cluster_origin_groups_by_node(_group_pairs_by_origin(remaining), node_index)


def _build_country_node_index(combined, mode_ranges, component_of, road_kdtree, countries):
    """{alpha_2: PointSnap} for every point, resolved once each - a point always
    snaps to the same node regardless of which pair it's being computed for, so
    compute_all_journeys/retry_undecidable_journeys resolve this ONCE per point up
    front (O(points) snap_point calls) instead of once per PAIR each endpoint
    appears in (O(pairs)*2 ~= 60k calls, almost all repeating a lookup already
    done for an earlier pair). A point dict may carry "area_km2" (country points
    and build_role_points' role points do) for snap_point's area guard."""
    return {
        c["alpha_2"]: snap_point(
            combined, mode_ranges, component_of, road_kdtree, c["lat"], c["lon"], c.get("area_km2")
        )
        for c in countries
    }


_worker_state = {}


def _init_worker(ports_list, airports_list, countries, inland_port_coords=(), cost_factors=None, cache_path=None):
    """Pool(initializer=...) target - runs ONCE per worker process, not per
    task, and populates module-level _worker_state so _compute_journeys_for_node_cluster
    doesn't need to re-load anything per call. Always reads the on-disk
    cache (use_cache=True): the caller (compute_all_journeys) is
    responsible for making sure that cache is already warm/fresh in the
    main process BEFORE the pool is created, so every worker just does a
    fast (~3-5s) cache load rather than each redundantly repeating a
    ~10-12 min cold build (and risking several processes writing the same
    cache file at once). cache_path=None uses the default cache - every
    product class shares this same cache now (it holds the real-km graph;
    cost_factors is applied per worker in-memory by
    load_or_build_combined_graph, not baked into the cached file), so
    cache_path only needs overriding for something like an isolated test
    fixture, not for routine product-class runs."""
    kwargs = {"use_cache": True}
    if cache_path is not None:
        kwargs["cache_path"] = cache_path
    combined, mode_ranges, component_of, hub_type_ranges = load_or_build_combined_graph(
        ports_list, airports_list, inland_port_coords, cost_factors, **kwargs
    )
    road_kdtree = build_mode_kdtree(combined, mode_ranges, "road", component_of)
    node_index = _build_country_node_index(combined, mode_ranges, component_of, road_kdtree, countries)
    _worker_state.update(
        combined=combined,
        mode_ranges=mode_ranges,
        component_of=component_of,
        road_kdtree=road_kdtree,
        node_index=node_index,
        cost_factors=cost_factors,
        hub_type_ranges=hub_type_ranges,
    )


def _evict_origin_cache(combined, *origin_indices):
    """Evict one or more origins' cached_shortest_path trees (each a full
    distance/predecessor array over every node in the graph - ~33MB
    measured on this ~850k-node graph) once we're done querying that
    origin. Safe by construction: compute_all_journeys always groups ALL
    of an origin's destinations together before moving on (see
    _group_pairs_by_origin), and unordered pairs mean an origin, once
    finished, is never queried as an origin again for the rest of the run
    - so its tree can never be reused. Without this, scgraph's cache
    (self.__cache__ in the underlying Graph) grows WITHOUT BOUND - one
    tree kept forever per distinct origin ever queried, no built-in
    eviction. This went unnoticed through every small-sample validation
    in this project (a handful of origins each) but caused a real full
    run to fail: measured ~1.1GB baseline (graph + kdtrees) growing by
    ~33MB per additional origin, reaching ~2.1GB after just 30 origins in
    one process - and MULTIPLIED by worker count when running in
    parallel (8 workers x the growing per-worker footprint exhausted a
    16GB machine's RAM well before finishing all ~245 origins, causing
    ~45% of pairs to fail with MemoryError - see the roadmap for the
    full post-mortem). get_cache()/set_cache() are scgraph's own public
    accessors for this list - get_cache() returns the live list (not a
    copy), so mutating an entry here does evict it. Both the primary
    any-mode origin index and the road-fallback origin index are cleared
    since either can end up with its own cached tree (the fallback re-
    roots the search at the snap's road_idx when it triggers)."""
    cache = combined.graph_object.get_cache()
    for idx in origin_indices:
        cache[idx] = 0


def _compute_journeys_for_node_cluster(task):
    """Pool worker function: task is (origin_node_idx,
    [(origin_dict, [destination_dict, ...]), ...]) - one call per CLUSTER of
    origin points that all snap to the SAME graph node (see
    _cluster_origin_groups_by_node), computing journeys against every
    destination of every origin point in the cluster. Clustering by node
    (not just grouping by origin point identity) is what lets
    cached_shortest_path's tree, once built for origin_node_idx by the
    FIRST origin point in the cluster, be reused for free by every later
    point sharing that node - get_shortest_path re-resolves its own nearest
    node from raw lat/lon on every call (see _journey_for_indices), so any
    later point that snaps to the identical node hits the still-warm cache
    automatically, as long as nothing evicts it in between. Since a worker
    process stays alive across many cluster tasks, evicting the SHARED tree
    once at the end of the whole cluster (not per origin point) is what
    keeps that reuse from turning into unbounded memory growth over the
    life of the worker (see _evict_origin_cache). Each origin point's own
    road-fallback tree (snap.road_idx, which can differ per point even
    within one node cluster) is still evicted per origin point, same as
    before clustering existed - the fallback-triggered tree is comparatively
    rare, not worth the added complexity of clustering it too."""
    origin_node_idx, origin_subgroups = task
    combined = _worker_state["combined"]
    mode_ranges = _worker_state["mode_ranges"]
    component_of = _worker_state["component_of"]
    road_kdtree = _worker_state["road_kdtree"]
    node_index = _worker_state["node_index"]
    cost_factors = _worker_state["cost_factors"]
    hub_type_ranges = _worker_state["hub_type_ranges"]

    records = []
    for origin, destinations in origin_subgroups:
        origin_snap = node_index[origin["alpha_2"]]
        for dest in destinations:
            result = journey_for_pair_with_road_fallback(
                combined, mode_ranges, component_of, road_kdtree,
                origin["lat"], origin["lon"], dest["lat"], dest["lon"],
                origin_snap=origin_snap, dest_snap=node_index[dest["alpha_2"]],
                cost_factors=cost_factors, hub_type_ranges=hub_type_ranges,
            )
            records.append({"from": origin["alpha_2"], "to": dest["alpha_2"], **result})
        _evict_origin_cache(combined, origin_snap.road_idx)
    _evict_origin_cache(combined, origin_node_idx)
    return records


def _group_pairs_by_origin(pairs):
    """[(origin_dict, [destination_dict, ...]), ...], preserving first-seen
    origin order. Pairs are always (a, b) with a's alpha_2 <= b's (see the
    unordered-pair generation in compute_all_journeys), so grouping by a
    naturally collects every destination for a given "from" country."""
    groups = {}
    for a, b in pairs:
        groups.setdefault(a["alpha_2"], (a, []))[1].append(b)
    return list(groups.values())


def _cluster_origin_groups_by_node(origin_groups, node_index):
    """Re-groups _group_pairs_by_origin's output
    ([(origin_dict, [destination_dict, ...]), ...]) by each origin's
    snapped graph node (node_index[alpha_2].node_idx, see snap_point), returning
    [(origin_node_idx, [(origin_dict, destinations), ...]), ...] - a list of
    node-clusters, each possibly containing more than one distinct point
    identity that happens to share a node.

    Why this matters: cached_shortest_path's tree cache (scgraph's
    self.__cache__) is keyed by graph NODE INDEX, not by point identity -
    but the code used to evict a tree the moment one origin point's
    destinations finished, before a LATER point sharing the same node ever
    got a chance to reuse it (see _compute_journeys_for_node_cluster's
    docstring). This matters far more than it sounds for role points: many
    role points that fall back to their country's centroid (too few
    weighted raster cells - config.POINT_MIN_WEIGHTED_CELLS) produce the
    EXACT SAME coordinate, hence the exact same node, as every other
    fallback point (and often the centroid run's own point) for that
    country - a currently-unexploited collision this clustering now catches
    for free, on top of any incidental collisions between "real" medoids.

    Preserves first-seen node order, so a cluster's iteration order (and
    therefore run output/checkpoint content) stays deterministic, same as
    _group_pairs_by_origin's own first-seen order."""
    clusters = {}
    for origin_dict, destinations in origin_groups:
        node_idx = node_index[origin_dict["alpha_2"]].node_idx
        clusters.setdefault(node_idx, []).append((origin_dict, destinations))
    return list(clusters.items())


def _run_journeys_parallel(
    tasks, out, n_pairs, ports_list, airports_list, countries_sorted, workers,
    inland_port_coords=(), cost_factors=None, cache_path=None, initial=0,
):
    """The workers>1 path for compute_all_journeys - see that function's
    docstring for the overall contract. Returns the list of failed
    (non-"no_path") records, same as the sequential path.

    tasks: an iterable of node-cluster tasks (see
    _cluster_origin_groups_by_node) - a plain list for the classic
    single-checkpoint run, a lazy per-shard generator (_shard_task_stream)
    for the sharded one. out: an already-open writer (_BatchedJsonlWriter or
    _ShardedJsonlWriter) the caller owns and closes.

    The progress bar tracks PAIRS completed (not cluster-tasks completed) -
    task sizes are wildly uneven (the first, alphabetically-earliest origin
    alone has ~244 destinations, before even accounting for node-sharing
    clusters merging several origins into one task), so a task-count bar
    would jump in a confusing, non-proportional way. Updating by
    len(records) per completed task keeps the percentage/ETA meaningful.
    n_pairs/initial: bar total and pairs already checkpointed by an earlier
    run (0 for the classic path, which only counts what it still has to do).

    Clustering same-node origins into ONE task has to happen at
    task-construction time (the caller's job, with a resolved node_index):
    imap_unordered's task-to-worker assignment is unordered and can span
    multiple worker processes with entirely separate tree caches, so it
    can't be left to iteration order within a worker."""
    failed = []
    with (
        multiprocessing.Pool(
            processes=workers,
            initializer=_init_worker,
            initargs=(ports_list, airports_list, countries_sorted, inland_port_coords, cost_factors, cache_path),
        ) as pool,
        tqdm(total=n_pairs, initial=initial) as pbar,
    ):
        for records in pool.imap_unordered(_compute_journeys_for_node_cluster, tasks):
            for record in records:
                if record["undecidable_reason"] and record["undecidable_reason"] != "no_path":
                    failed.append(record)
                out.write(record)
            pbar.update(len(records))
    return failed


def compute_all_journeys(
    countries, ports_list, airports_list, inland_port_coords=(), resume=True, use_graph_cache=True,
    workers=1, pairs=None, jsonl_path=None, cost_factors=None, cache_path=None,
    shards=None, shard_path_for=None, total_pairs=None,
):
    """Compute journeys for all UNORDERED country pairs, checkpointing each
    result to journeys_pairs.jsonl as it's produced (resumable). Only one
    direction is stored per unordered pair - the combined graph is
    undirected/symmetric (confirmed empirically: A->B and
    B->A give identical road/rail/sea/air/waterway/total km, differing only
    in mode_sequence's traversal order, which postprocess.py's lookup
    reverses for the flipped direction), so computing both directions would
    be wasted work.

    workers=1 (default) runs sequentially in this process, exactly as
    before. workers>1 dispatches to a multiprocessing.Pool, one task per
    NODE CLUSTER (see _group_pairs_by_origin/_cluster_origin_groups_by_node/
    _compute_journeys_for_node_cluster) - clustering by shared graph node,
    not just by origin point identity, is what keeps each worker's
    cached_shortest_path tree fully reused (including across different
    origin points that happen to snap to the same node) rather than rebuilt
    redundantly. Before spawning any workers,
    this function first loads/builds the combined graph ONCE in the main
    process (always writing/refreshing the on-disk cache if needed) so
    every worker's own load is a fast (~3-5s) cache read - without this,
    N workers could each attempt a ~400s cold build at once, wastefully
    and with a real risk of several processes writing the same cache file
    concurrently.

    `countries` is really "points": any dicts with alpha_2 (used as the point's
    unique id - role points use "XX|role", see build_role_points), lat, lon.
    pairs=None (default) computes every unordered pair of them, the centroid
    run; pass an explicit list of ordered (origin, destination) point pairs
    for the role legs (see role_leg_pairs). jsonl_path=None uses the centroid
    run's checkpoint file.

    cost_factors=None (default) builds/uses config.DEFAULT_PRODUCT_CLASS's
    graph; pass one of config.PRODUCT_CLASSES's other entries for a
    product-class run. cache_path doesn't need to vary by class anymore -
    every class shares config.COMBINED_GRAPH_CACHE_PKL's real-km graph and
    applies its own cost_factors in memory on top of it (see
    load_or_build_combined_graph) - so cache_path is left at its default
    for every class, not selected per class.

    SHARDED MODE (shards=[(jsonl_path, pairs_fn), ...], a LIST): for runs too
    big to hold as one pair list / one resume-key set / one checkpoint
    (the per-crop role run, ~21M pairs - see the "Per-crop cultivation
    legs" plan). Each shard has its own checkpoint file and a zero-argument
    pairs_fn() that builds only that shard's pairs; shards are worked
    through one after another (see _shard_task_stream) inside ONE graph load
    and, for workers>1, ONE Pool, so nothing is reloaded per shard. Records
    are routed to their shard's file by shard_path_for(record) -> Path (the
    two must agree: every pair of a shard has its origin in that shard).
    total_pairs is the analytic pair count for the progress bar; pairs
    already checkpointed are counted from file line counts. `pairs` and
    `jsonl_path` are ignored in this mode. The default (shards=None) is the
    unchanged single-checkpoint run."""
    run_start = time.time()
    countries_sorted = sorted(countries, key=lambda c: c["alpha_2"])
    sharded = shards is not None

    if sharded:
        if shard_path_for is None:
            raise ValueError("shards requires shard_path_for")
        shards = list(shards)
        initial = sum(_count_lines(path) for path, _ in shards) if resume else 0
        if shards:
            _check_checkpoint_cost(
                shards[0][0].parent / SHARD_COST_META_FILENAME, any(path.exists() for path, _ in shards), cost_factors, resume)
        n_pairs = total_pairs
        print(f"sharded run: {len(shards)} shards, {initial} pairs already checkpointed"
              + (f" of ~{total_pairs}" if total_pairs else ""))
    else:
        jsonl_path = jsonl_path or config.JOURNEYS_PAIRS_JSONL
        jsonl_path.parent.mkdir(parents=True, exist_ok=True)
        _check_checkpoint_cost(
            checkpoint_meta_path(jsonl_path), jsonl_path.exists() and jsonl_path.stat().st_size > 0, cost_factors, resume)
        existing_keys = _load_existing_keys(jsonl_path) if resume else set()
        if pairs is None:
            pairs = [(a, b) for i, a in enumerate(countries_sorted) for b in countries_sorted[i + 1 :]]
        pairs = [(a, b) for a, b in pairs if (a["alpha_2"], b["alpha_2"]) not in existing_keys]
        print(f"{len(existing_keys)} pairs already computed, {len(pairs)} remaining")
        initial, n_pairs = 0, len(pairs)

    def make_tasks(node_index):
        if sharded:
            return _shard_task_stream(shards, node_index, resume, shard_counters)

        return _cluster_origin_groups_by_node(_group_pairs_by_origin(pairs), node_index)

    def make_writer():
        return _ShardedJsonlWriter(shard_path_for) if sharded else _BatchedJsonlWriter(jsonl_path)

    shard_counters = {"existing": 0, "remaining": 0}

    graph_kwargs = {"use_cache": use_graph_cache}
    if cache_path is not None:
        graph_kwargs["cache_path"] = cache_path

    if workers <= 1:
        print("building combined multi-modal graph (loads world_highways, world_railways, marnet - may take a few minutes)...")
        combined, mode_ranges, component_of, hub_type_ranges = load_or_build_combined_graph(
            ports_list, airports_list, inland_port_coords, cost_factors, **graph_kwargs
        )
        print(f"combined graph built: {len(combined.nodes)} nodes")
        road_kdtree = build_mode_kdtree(combined, mode_ranges, "road", component_of)
        node_index = _build_country_node_index(combined, mode_ranges, component_of, road_kdtree, countries_sorted)

        failed = []
        # Clustered by NODE (not just by origin point) so any origin points
        # that snap to the same graph node - e.g. every role point that
        # falls back to its country's centroid - share ONE
        # cached_shortest_path tree instead of each paying for their own
        # (see _cluster_origin_groups_by_node). Eviction happens once per
        # cluster, after every origin point sharing that node has finished
        # all its destinations - without this, the tree cache grows without
        # bound over the whole run (~33MB/origin x up to ~245 origins - see
        # _evict_origin_cache's docstring for the real full-run failure this
        # caused).
        with make_writer() as out, tqdm(total=n_pairs, initial=initial) as pbar:
            for origin_node_idx, origin_subgroups in make_tasks(node_index):
                for origin, destinations in origin_subgroups:
                    origin_snap = node_index[origin["alpha_2"]]
                    for dest in destinations:
                        result = journey_for_pair_with_road_fallback(
                            combined, mode_ranges, component_of, road_kdtree,
                            origin["lat"], origin["lon"], dest["lat"], dest["lon"],
                            origin_snap=origin_snap, dest_snap=node_index[dest["alpha_2"]],
                            cost_factors=cost_factors, hub_type_ranges=hub_type_ranges,
                        )
                        record = {"from": origin["alpha_2"], "to": dest["alpha_2"], **result}
                        # "no_path" is the routine, expected outcome for most
                        # pairs (most of the world isn't cheaply connected) -
                        # only log genuinely unexpected failures.
                        if result["undecidable_reason"] and result["undecidable_reason"] != "no_path":
                            failed.append(record)
                        out.write(record)
                        pbar.update(1)
                    _evict_origin_cache(combined, origin_snap.road_idx)
                _evict_origin_cache(combined, origin_node_idx)
    else:
        print(f"warming the combined-graph cache in the main process before spawning {workers} workers...")
        combined, mode_ranges, component_of, _hub_type_ranges = load_or_build_combined_graph(
            ports_list, airports_list, inland_port_coords, cost_factors, **graph_kwargs
        )
        print(f"combined graph ready: {len(combined.nodes)} nodes")
        # road_kdtree/node_index are needed here (not just per-worker) so
        # pairs can be clustered by shared graph node BEFORE dispatch (see
        # _cluster_origin_groups_by_node) - imap_unordered gives no
        # ordering/adjacency guarantee across separate tasks, and different
        # tasks can land on different worker processes with entirely
        # separate tree caches, so same-node origins MUST be merged into one
        # task here, not left to chance during dispatch.
        road_kdtree = build_mode_kdtree(combined, mode_ranges, "road", component_of)
        node_index = _build_country_node_index(combined, mode_ranges, component_of, road_kdtree, countries_sorted)
        del combined, road_kdtree  # only needed here to warm the cache and resolve node_index; each worker loads its own copy
        print(f"dispatching {n_pairs if n_pairs is not None else '?'} pairs across {workers} workers, "
              f"clustered by shared graph node...")
        with make_writer() as out:
            failed = _run_journeys_parallel(
                make_tasks(node_index), out, n_pairs, ports_list, airports_list, countries_sorted, workers,
                inland_port_coords, cost_factors, cache_path, initial,
            )

    n_computed = out.n_written
    if failed:
        with open(config.FAILED_JOURNEY_PAIRS_LOG, "a", encoding="utf-8") as log:
            for r in failed:
                log.write(f"{r['from']}-{r['to']}: {r['undecidable_reason']}\n")
    print(f"{len(failed)} journey failures this run (see {config.FAILED_JOURNEY_PAIRS_LOG})")

    elapsed = time.time() - run_start
    if n_computed:
        print(f"journey stage: {n_computed} pairs computed in {elapsed/60:.1f} min ({elapsed/n_computed:.2f}s/pair avg)")
    else:
        print(f"journey stage: nothing to compute ({elapsed:.1f}s)")
    if sharded:
        _write_run_stats(None, elapsed, n_computed, workers, sum(_count_lines(path) for path, _ in shards), cost_factors)
    else:
        _write_run_stats(jsonl_path, elapsed, n_computed, workers, cost_factors=cost_factors)


def _write_run_stats(
    jsonl_path, elapsed_seconds, pairs_computed_this_run, workers, total_pairs_in_checkpoint=None, cost_factors=None
):
    """Overwrites config.JOURNEY_RUN_STATS_JSON with this run's timing - lets
    you check "how long did the last run take" after the fact (from a
    closed terminal, or scripts/check_journey_progress.py) without having
    watched it live. total_pairs_in_checkpoint is a de-duplicated count
    (same convention as fold_journeys_to_nested - retry_undecidable_journeys
    can leave more than one record for the same (from, to) key, last one
    wins), so it reflects real coverage, not raw line count. A sharded run
    passes it in itself (a summed line count - loading ~21M keys just to
    count them would defeat the point of sharding). The cost fingerprints
    say which numbers the run was priced with (see _check_checkpoint_cost)."""
    if total_pairs_in_checkpoint is None:
        total_pairs_in_checkpoint = len(_load_existing_keys(jsonl_path))
    stats = {
        "completed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_seconds": round(elapsed_seconds, 1),
        "pairs_computed_this_run": pairs_computed_this_run,
        "workers": workers,
        "total_pairs_in_checkpoint": total_pairs_in_checkpoint,
        "cost_fingerprint": cost_factors_fingerprint(cost_factors),
        "params_fingerprint": config.DEFAULT_COST_PARAMS.fingerprint(),
        "params_file": str(config.COST_PARAMS_FILE or config.COST_PARAMETERS_CSV),
        **run_provenance(),
    }
    with open(config.JOURNEY_RUN_STATS_JSON, "w", encoding="utf-8") as f:
        json.dump(stats, f, indent=2)


def retry_undecidable_journeys(
    countries, ports_list, airports_list, inland_port_coords=(), cost_factors=None, cache_path=None,
    jsonl_path=config.JOURNEYS_PAIRS_JSONL, use_graph_cache=True
):
    """Re-process only the pairs already checkpointed as undecidable with
    "no_path", using the road-fallback retry - for retrofitting an existing
    completed run (like the first full journey run, done before this
    fallback existed) without repeating the ~3 hour full compute.

    Appends corrected records to the SAME jsonl file rather than rewriting
    it - fold_journeys_to_nested reads line-by-line and the last occurrence
    of a given (from, to) key wins, so a later correction naturally
    supersedes the earlier "no_path" record. Pairs the retry still can't
    resolve are not re-appended (no change, the original record stands)."""
    countries_by_a2 = {c["alpha_2"]: c for c in countries}
    _check_checkpoint_cost(checkpoint_meta_path(jsonl_path), True, cost_factors)

    no_path_pairs = []
    with open(jsonl_path, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            rec = json.loads(line)
            if rec.get("undecidable_reason") == "no_path":
                no_path_pairs.append((rec["from"], rec["to"]))
    print(f"{len(no_path_pairs)} undecidable pairs to retry")

    print("building combined multi-modal graph...")
    graph_kwargs = {"use_cache": use_graph_cache}
    if cache_path is not None:
        graph_kwargs["cache_path"] = cache_path
    combined, mode_ranges, component_of, hub_type_ranges = load_or_build_combined_graph(
        ports_list, airports_list, inland_port_coords, cost_factors, **graph_kwargs
    )
    print(f"combined graph built: {len(combined.nodes)} nodes")
    road_kdtree = build_mode_kdtree(combined, mode_ranges, "road", component_of)
    node_index = _build_country_node_index(combined, mode_ranges, component_of, road_kdtree, countries_by_a2.values())

    resolved = 0
    with _BatchedJsonlWriter(jsonl_path) as out:
        for from_a2, to_a2 in tqdm(no_path_pairs):
            a, b = countries_by_a2[from_a2], countries_by_a2[to_a2]
            result = journey_for_pair_with_road_fallback(
                combined, mode_ranges, component_of, road_kdtree, a["lat"], a["lon"], b["lat"], b["lon"],
                origin_snap=node_index[from_a2], dest_snap=node_index[to_a2],
                cost_factors=cost_factors, hub_type_ranges=hub_type_ranges,
            )
            if result["undecidable_reason"] == "no_path":
                continue  # unchanged - leave the original record as the only entry
            resolved += 1
            record = {"from": from_a2, "to": to_a2, **result}
            out.write(record)

    print(f"resolved {resolved} of {len(no_path_pairs)} previously-undecidable pairs")


def fold_journeys_to_nested(jsonl_path=config.JOURNEYS_PAIRS_JSONL):
    """{from: {to: {mode_sequence, road_km, rail_km, sea_km, air_km,
    waterway_km, transfer_km, total_km, undecidable_reason}}} - one
    direction stored per unordered pair (see compute_all_journeys)."""
    nested = {}
    with open(jsonl_path, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            rec = json.loads(line)
            nested.setdefault(rec["from"], {})[rec["to"]] = {
                k: v for k, v in rec.items() if k not in ("from", "to")
            }
    return nested


def write_journeys_raw(nested, path=config.JOURNEYS_RAW_JSON):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(nested, f)
