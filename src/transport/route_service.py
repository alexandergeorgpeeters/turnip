"""On-demand routing for the webapp: one journey between two points under any
`CostParams`, with route geometry, hub stops and a cost breakdown.

The pipeline's numbers come from `journey.journey_for_pair_with_road_fallback`;
this module adds what that function throws away (the path) and explains the
cost it returns. The breakdown must add up to the journey's own total - that
is checked on every leg, so a mismatch between the pricing and this
explanation (a changed cost rule, a wrong `cost_factors`) fails loudly instead
of showing a wrong chart.
"""
import json
import threading
from collections import OrderedDict, deque

import numpy as np

from transport import config, cost_model, journey

CHECK_TOLERANCE_EUR = 0.05  # journey totals are rounded to 0.01; a few rounded terms add up
UNSCALED_EDGE_EUR_PER_KM = 1.0  # what an edge no mode scaled costs: its real km (scale_combined_graph, FastGraph.weights)
DEFAULT_SIMPLIFY_TOL_DEG = 0.02  # ~2 km; Leaflet draws the route, not surveys it


# --- pure helpers (no graph needed; see tests/test_route_service.py) ---

def mode_segments(edges, node_coords):
    """Contiguous same-mode runs of a path. edges: [(mode, km)] for each consecutive
    node pair, node_coords: [[lat, lon]] for the len(edges)+1 nodes. Returns
    [{"mode", "km", "coords"}]; a "transfer" edge (two connector nodes for one
    physical hub, ~0 km) never starts a segment and just extends the current one."""
    segments = []
    for i, (mode, km) in enumerate(edges):
        a, b = node_coords[i], node_coords[i + 1]
        if mode == "transfer":
            if segments:
                segments[-1]["coords"].append(b)
            continue
        if segments and segments[-1]["mode"] == mode:
            segments[-1]["km"] += km
            segments[-1]["coords"].append(b)
        else:
            segments.append({"mode": mode, "km": km, "coords": [a, b]})
    return segments


def unwrap_longitudes(segments):
    """Make every longitude continuous along the whole leg (179 -> 181, not 179 ->
    -179), so a Leaflet polyline crossing the antimeridian is not drawn round the
    world. Segments are consecutive and share their end/start node, so the
    previous longitude carries over from one segment to the next."""
    prev = None
    for seg in segments:
        out = []
        for lat, lon in seg["coords"]:
            if prev is not None:
                lon += 360.0 * round((prev - lon) / 360.0)
            prev = lon
            out.append([lat, lon])
        seg["coords"] = out
    return segments


def simplify_polyline(coords, tol_deg=DEFAULT_SIMPLIFY_TOL_DEG):
    """Douglas-Peucker on [[lat, lon]]; distances in degrees with longitude scaled
    by cos(latitude). Keeps the first and last point."""
    pts = np.asarray(coords, dtype=float)
    n = len(pts)
    if n <= 2:
        return [list(p) for p in pts]
    xy = np.column_stack([pts[:, 0], pts[:, 1] * np.cos(np.radians(pts[:, 0]))])
    keep = np.zeros(n, dtype=bool)
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        a, b = stack.pop()
        if b <= a + 1:
            continue
        seg = xy[b] - xy[a]
        rel = xy[a + 1:b] - xy[a]
        length2 = float(seg @ seg)
        if length2 == 0.0:
            dist = np.hypot(rel[:, 0], rel[:, 1])
        else:
            t = np.clip(rel @ seg / length2, 0.0, 1.0)
            dist = np.hypot(*(rel - np.outer(t, seg)).T)
        k = int(np.argmax(dist))
        if dist[k] > tol_deg:
            mid = a + 1 + k
            keep[mid] = True
            stack.extend([(a, mid), (mid, b)])
    return pts[keep].tolist()


def hub_stops(path, mode_ranges, hub_type_ranges, nodes, params, cost_factors):
    """Every place the path changes mode at a hub: a maximal run of connector nodes.
    Each is {"lat", "lon", "hub_type", "from_mode", "to_mode", "hours", "cost"}.
    hours/cost mirror what scale_combined_graph charged: each approach edge (into
    and out of the connector run) carries half the hub type's transfer fee, and a
    run at the very start or end of the path has only one."""
    hub_of = journey._flatten_hub_types(hub_type_ranges, len(nodes))
    half = cost_factors.get("half_transfer_cost", {})
    modes = [journey.node_to_mode(p, mode_ranges) for p in path]
    stops, i = [], 0
    while i < len(path):
        if modes[i] != "connector":
            i += 1
            continue
        j = i
        while j + 1 < len(path) and modes[j + 1] == "connector":
            j += 1
        hours = cost = 0.0
        for has_edge, node in ((i > 0, path[i]), (j + 1 < len(path), path[j])):
            if has_edge:
                hours += params.transfer_hours.get(hub_of[node], 0.0) / 2
                cost += half.get(hub_of[node], 0.0)
        lat, lon = nodes[path[i]]
        stops.append({
            "lat": lat, "lon": lon, "hub_type": hub_of[path[i]],
            "from_mode": modes[i - 1] if i > 0 else None,
            "to_mode": modes[j + 1] if j + 1 < len(path) else None,
            "hours": hours, "cost": cost,
        })
        i = j + 1
    return stops


def count_flights(path, mode_ranges):
    """Flight legs on a path: edges whose two ends are both air nodes. The approach
    edges into an airport connector are "air" km too, but not flights, and carry no
    per-flight cost (journey._graph_fixed_cost)."""
    modes = [journey.node_to_mode(p, mode_ranges) for p in path]
    return sum(1 for u, v in zip(modes, modes[1:]) if u == v == "air")


def cost_breakdown(edges, stops, approach_km, flights, params, urgency, temperature, cost_factors):
    """Where a leg's EUR/tonne goes. edges: journey._edge_modes_and_km's [(mode, km)];
    stops: hub_stops; approach_km: point -> graph km at both ends, priced as
    short-haul road; flights: count_flights. Returns {"by_mode": {mode: {"km", "money", "time", "hours"}},
    "transfer": {"hours", "cost"}, "connector": {"km", "cost"}, "flights", "money", "time",
    "hours", "total"}.
    money is the freight rate (plus the per-flight cost for air), time the value
    of the hours in transit (incl. hub waits, and the road rest rule's slower
    second half of each long run). connector is the connector-to-connector
    ("transfer") edges of a hub visited twice, which the graph leaves unscaled,
    i.e. 1 EUR/tonne per km whatever the class (docs/explanation/limitations.md);
    usually ~0 km, but a 6.7 km one on China -> Netherlands cost 6.7 EUR/t and
    made this breakdown fail its own check."""
    vot = params.vot_eur_per_tonne_hour[urgency]
    by_mode = {m: {"km": 0.0, "money": 0.0, "time": 0.0, "hours": 0.0} for m in cost_model.MODES}
    for mode, km in edges:
        if mode in by_mode:
            by_mode[mode]["km"] += km
    by_mode["road"]["km"] += approach_km
    for mode, row in by_mode.items():
        money_rate, time_rate = cost_model.mode_money_and_time_per_km(params, mode, urgency, temperature)
        row["money"] = row["km"] * money_rate
        row["time"] = row["km"] * time_rate
        row["hours"] = row["km"] / params.speed_kmh[mode]
    by_mode["air"]["money"] += flights * params.air_fixed_eur_per_tonne

    # road rest rule: the part of each continuous run beyond the free distance is
    # driven at speed x factor; the point-approach legs sit outside the runs
    road_speed = params.speed_kmh["road"]
    slow_km = sum(max(run - cost_factors["road_free_km"], 0.0) for run in journey.road_runs(edges))
    slow_extra = 1.0 / params.road_long_haul_speed_factor - 1.0
    by_mode["road"]["time"] += slow_km * vot / road_speed * slow_extra
    by_mode["road"]["hours"] += slow_km / road_speed * slow_extra

    transfer = {"hours": sum(s["hours"] for s in stops), "cost": sum(s["cost"] for s in stops)}
    connector_km = sum(km for mode, km in edges if mode == "transfer")
    connector = {"km": connector_km, "cost": connector_km * UNSCALED_EDGE_EUR_PER_KM}
    money = sum(r["money"] for r in by_mode.values())
    time = sum(r["time"] for r in by_mode.values()) + transfer["cost"]
    return {
        "by_mode": by_mode, "transfer": transfer, "connector": connector, "flights": flights,
        "money": money, "time": time, "total": money + time + connector["cost"],
        "hours": sum(r["hours"] for r in by_mode.values()) + transfer["hours"],
    }


# --- the service ---

class RouteService:
    """Routes single legs on one shared real-km graph, pricing it under whatever
    `CostParams` a call brings.

    engine="fast" (default) prices the graph as numpy arrays and searches with scipy
    (routing_engine): ~0.2 s to price a class, ~0.2 s for a search from a new
    origin, ~50 MB per priced class kept. engine="scgraph" is the pipeline's own
    engine (journey.scale_combined_graph, ~10 s and ~1.4 GB per class, a small LRU
    of scaled graphs): the reference the fast one is tested against. Both give the
    same routes and costs (scripts/spike_fast_engine.py, tests/test_route_service.py).
    One lock serialises every query."""

    def __init__(
        self, combined_km, mode_ranges, component_of, hub_type_ranges, road_kdtree=None,
        default_params=None, engine="fast", max_priced=12, tree_memory=4, hub_labeler=None,
    ):
        if engine not in ("fast", "scgraph"):
            raise ValueError(f"unknown engine {engine!r}")
        self.engine = engine
        self.combined_km = combined_km
        self.mode_ranges = mode_ranges
        self.component_of = component_of
        self.hub_type_ranges = hub_type_ranges
        self.road_kdtree = road_kdtree or journey.build_mode_kdtree(combined_km, mode_ranges, "road", component_of)
        self.default_params = default_params or config.DEFAULT_COST_PARAMS
        self.hub_labeler = hub_labeler  # (lat, lon, hub_type) -> display name or None
        self._max_priced = max_priced if engine == "fast" else 2  # scgraph: ~1.4 GB each
        self._tree_memory = tree_memory
        self._priced = OrderedDict()  # bundle key -> routing_engine.PricedGraph, or (scaled graph, origins with a tree)
        self._fast = None
        if engine == "fast":
            from transport import routing_engine  # scipy is only needed by this engine

            self._routing_engine = routing_engine
            self._fast = routing_engine.FastGraph(combined_km, mode_ranges, hub_type_ranges)
        self._lock = threading.Lock()

    def _priced_graph(self, bundle):
        key = json.dumps(bundle, sort_keys=True)
        if key in self._priced:
            self._priced.move_to_end(key)
            return self._priced[key]
        while len(self._priced) >= self._max_priced:
            self._priced.popitem(last=False)
        if self.engine == "fast":
            self._priced[key] = self._routing_engine.PricedGraph(self._fast, bundle, tree_memory=self._tree_memory)
        else:
            graph = journey.scale_combined_graph(self.combined_km, self.mode_ranges, bundle, self.hub_type_ranges)
            self._priced[key] = (graph, deque())
        return self._priced[key]

    def _remember_origin(self, entry, origin_indices):
        """scgraph engine: keep the shortest-path tree of the last few origins (~33 MB
        each) so a new destination from the same origin is instant; evict the oldest
        beyond that. (The fast engine's PricedGraph keeps its own trees.)"""
        graph, origins = entry
        key = tuple(sorted(set(origin_indices)))
        if key in origins:
            origins.remove(key)
        origins.append(key)
        while len(origins) > self._tree_memory:
            journey._evict_origin_cache(graph, *origins.popleft())

    def route_leg(self, a, b, params, urgency, temperature, area_a=None, area_b=None,
                  simplify_tol_deg=DEFAULT_SIMPLIFY_TOL_DEG):
        """One leg between points a and b ((lat, lon) each). Returns
        {"ok": False, "reason"} when undecidable, else the leg: "segments"
        ([{"mode", "km", "coords"}], simplified, longitudes unwrapped),
        "approach_start"/"approach_end" ([[lat, lon], [lat, lon]] point -> graph),
        "stops", "breakdown", "mode_sequence", "total_km",
        "total_cost_eur_per_tonne", "hours"."""
        bundle = cost_model.build_class_bundle(params, urgency, temperature)
        with self._lock:
            entry = self._priced_graph(bundle)
            if self.engine == "fast":
                graph, journey_fn = self.combined_km, self._routing_engine.journey_fn(entry, self.component_of)
            else:
                graph, journey_fn = entry[0], None
            snap_a = journey.snap_point(
                self.combined_km, self.mode_ranges, self.component_of, self.road_kdtree, a[0], a[1], area_a)
            snap_b = journey.snap_point(
                self.combined_km, self.mode_ranges, self.component_of, self.road_kdtree, b[0], b[1], area_b)
            result = journey.journey_for_pair_with_road_fallback(
                graph, self.mode_ranges, self.component_of, self.road_kdtree, a[0], a[1], b[0], b[1],
                origin_snap=snap_a, dest_snap=snap_b, cost_factors=bundle, hub_type_ranges=self.hub_type_ranges,
                with_path=True, journey_fn=journey_fn,
            )
            route = result.get("route")
            if route is not None and self.engine == "scgraph":
                self._remember_origin(entry, [route["start_snap"].node_idx, route["start_snap"].road_idx])
        if result["undecidable_reason"] is not None:
            return {"ok": False, "reason": result["undecidable_reason"]}
        return self._describe(result, route, a, b, params, urgency, temperature, bundle, simplify_tol_deg)

    def _describe(self, result, route, a, b, params, urgency, temperature, bundle, simplify_tol_deg):
        path, edges = route["path"], route["edges"]
        start, end = route["start_snap"], route["end_snap"]
        nodes = self.combined_km.nodes
        segments = mode_segments(edges, [nodes[i] for i in path])
        unwrap_longitudes(segments)
        for seg in segments:
            seg["km"] = round(seg["km"], 1)
            seg["coords"] = simplify_polyline(seg["coords"], simplify_tol_deg)
        stops = hub_stops(path, self.mode_ranges, self.hub_type_ranges, nodes, params, bundle)
        for stop in stops:
            stop["name"] = self.hub_labeler(stop["lat"], stop["lon"], stop["hub_type"]) if self.hub_labeler else None
        breakdown = cost_breakdown(
            edges, stops, start.approach_km + end.approach_km, count_flights(path, self.mode_ranges),
            params, urgency, temperature, bundle,
        )
        delta = abs(breakdown["total"] - result["total_cost_eur_per_tonne"])
        if delta > CHECK_TOLERANCE_EUR:
            raise RuntimeError(
                f"cost breakdown ({breakdown['total']:.2f}) does not add up to the journey cost "
                f"({result['total_cost_eur_per_tonne']:.2f}) for {a} -> {b}"
            )
        first = segments[0]["coords"][0] if segments else [start.lat, start.lon]
        last = segments[-1]["coords"][-1] if segments else [end.lat, end.lon]
        return {
            "ok": True,
            "segments": segments,
            "approach_start": [_near(a, first), first],
            "approach_end": [last, _near(b, last)],
            "stops": stops,
            "breakdown": breakdown,
            "mode_sequence": result["mode_sequence"],
            "total_km": result["total_km"],
            "total_cost_eur_per_tonne": result["total_cost_eur_per_tonne"],
            "hours": breakdown["hours"],
        }


def _near(point, ref):
    """[lat, lon] of `point` with its longitude shifted by whole turns to sit next to
    `ref`'s (both are drawn on the same unwrapped map)."""
    lat, lon = point
    return [lat, lon + 360.0 * round((ref[1] - lon) / 360.0)]
