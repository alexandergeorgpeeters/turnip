"""Per-pair journey computation over the unified multi-modal graph.

build_combined_graph() does the one-time, expensive construction: loads
scaled copies of the road/rail/sea/air networks and merges them into one
GeoGraph, connected only at real port coordinates (bridging road<->sea and
rail<->sea) and airport coordinates (bridging road<->air and rail<->air) -
see the implementation plan for the full topology rationale. Road and rail
are never merged with each other directly; they only meet transitively
through a shared port/airport hub node.

journey_for_pair() then runs a single cheapest-path search for any two
coordinates and decomposes the result back into real km per mode (the
combined graph's edges are weighted by cost, not real distance, so this
requires knowing which original sub-network each traversed edge came from -
see node_to_mode/ModeRange).

IMPORTANT: get_shortest_path's own `result["length"]` is a COST, not a real
km figure, once edges are cost-scaled - never surface it directly (confirmed
during S3 integration testing: a raw `length` of 4360 for one real pair
decomposed to a real total_km of 3570.5 - same path, cost != distance).
Always go through decompose_path_km/journey_for_pair for real km.
"""

import json
import pickle
from collections import deque
from dataclasses import dataclass

import geopy.distance
from geokdtree import GeoKDTree
from scgraph.geograph import GeoGraph
from tqdm import tqdm

from transport import config, network_graph

_NOT_CONNECTED_MARKER = "not connected"

COST_FACTORS = {
    "road": config.ROAD_COST_FACTOR,
    "rail": config.RAIL_COST_FACTOR,
    "sea": config.SEA_COST_FACTOR,
    "air": config.AIR_COST_FACTOR,
}

_UNDECIDABLE_FIELDS = {
    "mode_sequence": None,
    "road_km": None,
    "rail_km": None,
    "sea_km": None,
    "air_km": None,
    "transfer_km": None,
    "total_km": None,
}


@dataclass
class ModeRange:
    start: int  # inclusive
    end: int  # exclusive
    mode: str  # "sea" | "road" | "rail" | "air" | "connector"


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


def build_combined_graph(ports_list, airports_list):
    """One-time, expensive construction. Returns (combined_geograph,
    mode_ranges, component_of) - component_of is a list mapping each node
    index to a connected-component id, precomputed once so journey_for_pair
    can check reachability WITHOUT ever calling get_shortest_path on a pair
    it already knows is unreachable (see journey_for_pair's docstring for
    why this matters beyond performance - it's a required workaround for a
    real scgraph bug).

    Seeded with sea (smallest network); road and rail merged in via the
    same port coordinates (so they join the same physical port hub); air
    merged in via airport coordinates (disjoint from ports - air never
    bridges directly to sea)."""
    sea = network_graph.scale_geograph_weights(network_graph.load_sea_geograph(), config.SEA_COST_FACTOR)
    road = network_graph.scale_geograph_weights(network_graph.load_road_geograph(), config.ROAD_COST_FACTOR)
    rail = network_graph.scale_geograph_weights(network_graph.load_rail_geograph(), config.RAIL_COST_FACTOR)
    air = network_graph.scale_geograph_weights(
        network_graph.build_air_geograph(airports_list), config.AIR_COST_FACTOR
    )

    port_coords = [[p["lat"], p["lon"]] for p in ports_list]
    airport_coords = [[a["lat"], a["lon"]] for a in airports_list]

    mode_ranges = [ModeRange(0, len(sea.nodes), "sea")]
    combined = sea
    _do_merge(combined, road, port_coords, "road", mode_ranges)
    _do_merge(combined, rail, port_coords, "rail", mode_ranges)
    _do_merge(combined, air, airport_coords, "air", mode_ranges)

    component_of = compute_components(combined.graph_object.graph)
    return combined, mode_ranges, component_of


def load_or_build_combined_graph(ports_list, airports_list, cache_path=config.COMBINED_GRAPH_CACHE_PKL, use_cache=True):
    """Like build_combined_graph, but reads/writes a pickle cache of its
    result at cache_path - turns the ~400s cold build into ~3s on every
    later invocation (measured in scripts/spike_journey_efficiency.py).

    Caches all four pieces (graph, nodes, mode_ranges, component_of)
    together, not just the graph - mode_ranges/component_of are cheap to
    pickle but expensive to recompute (component_of needs a full BFS over
    ~850k nodes). GeoGraph(graph=..., nodes=...) already rebuilds
    .geokdtree from nodes on construction, so it doesn't need caching too.

    The cache is unversioned, same as JOURNEYS_PAIRS_JSONL - delete
    cache_path manually (or pass use_cache=False) after changing a
    *_COST_FACTOR in config.py or a scgraph dataset version, since neither
    is auto-detected."""
    if use_cache and cache_path.exists():
        with open(cache_path, "rb") as f:
            cached = pickle.load(f)
        combined = GeoGraph(graph=cached["graph"], nodes=cached["nodes"])
        return combined, cached["mode_ranges"], cached["component_of"]

    combined, mode_ranges, component_of = build_combined_graph(ports_list, airports_list)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with open(cache_path, "wb") as f:
        pickle.dump(
            {
                "graph": combined.graph_object.graph,
                "nodes": combined.nodes,
                "mode_ranges": mode_ranges,
                "component_of": component_of,
            },
            f,
            protocol=pickle.HIGHEST_PROTOCOL,
        )
    return combined, mode_ranges, component_of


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


def _edge_modes_and_km(combined, path, mode_ranges):
    """List of (mode, real_km) per traversed edge in `path` (a node-index
    list from get_shortest_path(output_path=True)). mode is one of
    "road"/"rail"/"sea"/"air"/"transfer". Real km is recovered by dividing
    the stored (cost-scaled) weight back by that mode's cost factor - except
    connector snap edges (one endpoint is a hub node just added by a merge),
    which merge_with_other_geograph computes fresh from haversine distance
    and are therefore already real km, needing no division."""
    edges = []
    for u, v in zip(path, path[1:]):
        weight = combined.graph_object.graph[u][v]
        mode_u = node_to_mode(u, mode_ranges)
        mode_v = node_to_mode(v, mode_ranges)
        if mode_u == mode_v and mode_u != "connector":
            edges.append((mode_u, weight / COST_FACTORS[mode_u]))
        elif "connector" in (mode_u, mode_v) and mode_u != mode_v:
            edge_mode = mode_v if mode_u == "connector" else mode_u
            edges.append((edge_mode, weight))
        else:
            # both endpoints are connector nodes - a later merge's connector
            # snapping onto an earlier merge's connector for the same
            # physical hub. Expected near-zero length; not attributed to
            # any single mode.
            edges.append(("transfer", weight))
    return edges


def decompose_path_km(combined, path, mode_ranges):
    totals = {"road": 0.0, "rail": 0.0, "sea": 0.0, "air": 0.0, "transfer": 0.0}
    for mode, km in _edge_modes_and_km(combined, path, mode_ranges):
        totals[mode] += km
    return totals


def _mode_sequence(combined, path, mode_ranges):
    """Compact ordered list of modes actually traversed, e.g. "road,sea,road" -
    collapses consecutive edges of the same mode, drops the transfer bucket."""
    sequence = []
    for mode, _km in _edge_modes_and_km(combined, path, mode_ranges):
        if mode != "transfer" and (not sequence or sequence[-1] != mode):
            sequence.append(mode)
    return ",".join(sequence) if sequence else None


def journey_for_pair(combined, mode_ranges, component_of, lat_a, lon_a, lat_b, lon_b):
    """Cheapest multi-modal route between two coordinates. Returns a dict
    with mode_sequence, {road,rail,sea,air,transfer,total}_km, and
    undecidable_reason (None on success).

    Checks origin/destination component membership BEFORE calling
    get_shortest_path, and returns "no_path" immediately if they differ,
    WITHOUT ever calling get_shortest_path. This isn't just a performance
    optimization: scgraph has a confirmed bug where get_shortest_path's
    exception handler unconditionally calls __cleanup_temp_nodes__() even
    when kdclosest snapping (the default, used here) never added a temp
    node in the first place - that cleanup then removes an unrelated real
    node from the graph, corrupting it for every subsequent query. Letting
    a "not connected" exception ever reach that handler on our shared,
    reused `combined` object is unsafe across the full pair-by-pair run."""
    origin_idx = combined.geokdtree.closest_idx(point=(lat_a, lon_a))
    destination_idx = combined.geokdtree.closest_idx(point=(lat_b, lon_b))
    if component_of[origin_idx] != component_of[destination_idx]:
        return {**_UNDECIDABLE_FIELDS, "undecidable_reason": "no_path"}

    try:
        # Deliberately left on the implicit bidirectional_dijkstra default
        # rather than switching to algorithm_fn="cached_shortest_path":
        # scripts/spike_journey_efficiency.py's isolated microbenchmark
        # measured cached_shortest_path at ~18-20x bidirectional_dijkstra for
        # this one-origin-many-destinations access pattern, but attempting
        # to validate that against real off-graph country-centroid queries
        # (rather than the benchmark's on-graph combined.nodes[idx] points)
        # hit wildly inconsistent per-query timing on the dev machine used
        # (44ms to 1100+s for the SAME query, reproduced with both
        # algorithms and with both a fresh and a cached-and-reloaded graph)
        # - i.e. environment noise, not a defect traced to either algorithm
        # or to load_or_build_combined_graph. Kept on the pre-existing,
        # already-proven default rather than shipping an algorithm change
        # that couldn't be reliably validated. See README roadmap item 2 -
        # re-benchmark on a stable/target machine before revisiting this.
        result = combined.get_shortest_path(
            origin_node={"latitude": lat_a, "longitude": lon_a},
            destination_node={"latitude": lat_b, "longitude": lon_b},
            output_units="km",
            output_path=True,
            silent=True,
        )
    except Exception as e:  # noqa: BLE001 - deliberately broad, same posture as scgraph's own error handling
        return {**_UNDECIDABLE_FIELDS, "undecidable_reason": f"{type(e).__name__}: {e}"}

    path = result["path"]
    totals = decompose_path_km(combined, path, mode_ranges)
    return {
        "mode_sequence": _mode_sequence(combined, path, mode_ranges),
        "road_km": round(totals["road"], 1),
        "rail_km": round(totals["rail"], 1),
        "sea_km": round(totals["sea"], 1),
        "air_km": round(totals["air"], 1),
        "transfer_km": round(totals["transfer"], 1),
        "total_km": round(sum(totals.values()), 1),
        "undecidable_reason": None,
    }


def build_mode_kdtree(combined, mode_ranges, mode):
    """A GeoKDTree scoped to just one mode's node range - lets a caller find
    "the nearest ROAD node" specifically, rather than the nearest node
    across all modes (what combined.geokdtree gives). Build once (a scan of
    ~560k road nodes) and reuse across many calls, not per-call."""
    for r in mode_ranges:
        if r.mode == mode:
            return GeoKDTree(points=combined.nodes[r.start : r.end]), r.start
    raise ValueError(f"no {mode!r} range found in mode_ranges")


def journey_for_pair_with_road_fallback(combined, mode_ranges, component_of, road_kdtree, lat_a, lon_a, lat_b, lon_b):
    """Like journey_for_pair, but if the primary attempt (nearest node
    across ALL modes) comes back undecidable with "no_path", retries by
    forcing both endpoints onto their nearest ROAD node specifically.

    This catches a real gap in pure any-mode-nearest snapping: the single
    geometrically-closest node can land on an isolated fragment of a
    sparser network (rail especially, since it's less densely/reliably
    connected than road - see the known road_connected-but-not-rail_connected
    asymmetry noted for Feature 2) even when a well-connected road option
    sits right next to it. Confirmed on a real pair: Australia<->New
    Zealand both centroids' single nearest-any-mode node was an isolated
    rail fragment, despite both countries having real, well-connected ports.

    Adds the haversine "approach" distance from the true coordinate to the
    forced road node (the primary attempt's own get_shortest_path call
    handles this automatically via its snap-edge circuity; here we compute
    it ourselves since we're pre-selecting the node rather than letting
    kdclosest choose it) - using the same 1.2 default circuity
    merge_with_other_geograph itself uses for its connector snap edges, for
    consistency."""
    primary = journey_for_pair(combined, mode_ranges, component_of, lat_a, lon_a, lat_b, lon_b)
    if primary["undecidable_reason"] != "no_path":
        return primary

    tree, offset = road_kdtree
    road_origin_idx = offset + tree.closest_idx(point=(lat_a, lon_a))
    road_dest_idx = offset + tree.closest_idx(point=(lat_b, lon_b))
    if component_of[road_origin_idx] != component_of[road_dest_idx]:
        return primary  # still no path even forced onto road - keep the original result

    road_origin_coord = combined.nodes[road_origin_idx]
    road_dest_coord = combined.nodes[road_dest_idx]
    approach_km = geopy.distance.distance((lat_a, lon_a), tuple(road_origin_coord)).km * 1.2
    approach_km += geopy.distance.distance((lat_b, lon_b), tuple(road_dest_coord)).km * 1.2

    result = journey_for_pair(
        combined, mode_ranges, component_of,
        road_origin_coord[0], road_origin_coord[1], road_dest_coord[0], road_dest_coord[1],
    )
    if result["undecidable_reason"] is not None:
        return primary  # forced-road retry still failed - keep the original result

    result = dict(result)
    result["road_km"] = round(result["road_km"] + approach_km, 1)
    result["total_km"] = round(result["total_km"] + approach_km, 1)
    seq = result["mode_sequence"] or ""
    if not seq.startswith("road"):
        seq = "road," + seq if seq else "road"
    if not seq.endswith("road"):
        seq = seq + ",road"
    result["mode_sequence"] = seq
    return result


def _load_existing_keys(path):
    keys = set()
    if path.exists():
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    rec = json.loads(line)
                    keys.add((rec["from"], rec["to"]))
    return keys


def compute_all_journeys(countries, ports_list, airports_list, resume=True, use_graph_cache=True):
    """Compute journeys for all UNORDERED country pairs, checkpointing each
    result to journeys_pairs.jsonl as it's produced (resumable). Only one
    direction is stored per unordered pair - the combined graph is
    undirected/symmetric (confirmed empirically: A->B and
    B->A give identical road/rail/sea/air/total km, differing only in
    mode_sequence's traversal order, which postprocess.py's lookup reverses
    for the flipped direction), so computing both directions would be
    wasted work."""
    jsonl_path = config.JOURNEYS_PAIRS_JSONL
    jsonl_path.parent.mkdir(parents=True, exist_ok=True)

    existing_keys = _load_existing_keys(jsonl_path) if resume else set()

    countries_sorted = sorted(countries, key=lambda c: c["alpha_2"])
    pairs = [
        (a, b)
        for i, a in enumerate(countries_sorted)
        for b in countries_sorted[i + 1 :]
        if (a["alpha_2"], b["alpha_2"]) not in existing_keys
    ]
    print(f"{len(existing_keys)} pairs already computed, {len(pairs)} remaining")

    print("building combined multi-modal graph (loads world_highways, world_railways, marnet - may take a few minutes)...")
    combined, mode_ranges, component_of = load_or_build_combined_graph(
        ports_list, airports_list, use_cache=use_graph_cache
    )
    print(f"combined graph built: {len(combined.nodes)} nodes")
    road_kdtree = build_mode_kdtree(combined, mode_ranges, "road")

    failed = []
    with open(jsonl_path, "a", encoding="utf-8") as out:
        for a, b in tqdm(pairs, total=len(pairs)):
            result = journey_for_pair_with_road_fallback(
                combined, mode_ranges, component_of, road_kdtree, a["lat"], a["lon"], b["lat"], b["lon"]
            )
            record = {"from": a["alpha_2"], "to": b["alpha_2"], **result}
            # "no_path" is the routine, expected outcome for most pairs
            # (most of the world isn't cheaply connected) - only log
            # genuinely unexpected failures.
            if result["undecidable_reason"] and result["undecidable_reason"] != "no_path":
                failed.append(record)
            out.write(json.dumps(record) + "\n")
            out.flush()

    if failed:
        with open(config.FAILED_JOURNEY_PAIRS_LOG, "a", encoding="utf-8") as log:
            for r in failed:
                log.write(f"{r['from']}-{r['to']}: {r['undecidable_reason']}\n")
    print(f"{len(failed)} journey failures this run (see {config.FAILED_JOURNEY_PAIRS_LOG})")


def retry_undecidable_journeys(
    countries, ports_list, airports_list, jsonl_path=config.JOURNEYS_PAIRS_JSONL, use_graph_cache=True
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
    combined, mode_ranges, component_of = load_or_build_combined_graph(
        ports_list, airports_list, use_cache=use_graph_cache
    )
    print(f"combined graph built: {len(combined.nodes)} nodes")
    road_kdtree = build_mode_kdtree(combined, mode_ranges, "road")

    resolved = 0
    with open(jsonl_path, "a", encoding="utf-8") as out:
        for from_a2, to_a2 in tqdm(no_path_pairs):
            a, b = countries_by_a2[from_a2], countries_by_a2[to_a2]
            result = journey_for_pair_with_road_fallback(
                combined, mode_ranges, component_of, road_kdtree, a["lat"], a["lon"], b["lat"], b["lon"]
            )
            if result["undecidable_reason"] == "no_path":
                continue  # unchanged - leave the original record as the only entry
            resolved += 1
            record = {"from": from_a2, "to": to_a2, **result}
            out.write(json.dumps(record) + "\n")
            out.flush()

    print(f"resolved {resolved} of {len(no_path_pairs)} previously-undecidable pairs")


def fold_journeys_to_nested(jsonl_path=config.JOURNEYS_PAIRS_JSONL):
    """{from: {to: {mode_sequence, road_km, rail_km, sea_km, air_km,
    transfer_km, total_km, undecidable_reason}}} - one direction stored per
    unordered pair (see compute_all_journeys)."""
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
