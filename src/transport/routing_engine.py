"""Vectorised routing engine: the combined real-km graph as CSR arrays, priced by
one numpy expression and searched with scipy's Dijkstra.

The scgraph engine (journey.scale_combined_graph + get_shortest_path) needs ~10 s
and ~1.4 GB to price the graph for one class, and holds shared mutable state. Here
the graph is classified ONCE (which mode each edge is, which hub type it touches,
whether it is a flight); pricing a class is then a handful of array operations
(tens of ms, ~40 MB), and searching never mutates anything.

The pricing rules mirror journey.scale_combined_graph exactly (the only other place
they exist): same-mode edge = km x per-km rate (+ per-flight cost for air), approach
edge (one connector end) = km x that mode's rate + half the hub's transfer fee,
connector-to-connector edge = km, untouched. Any change to one must be made in both;
tests/test_routing_engine.py holds them to the same numbers.
"""
import itertools
from collections import OrderedDict

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

from transport import journey
from transport.cost_model import MODES  # one tuple for both engines: a mode added there is priced here

_CONNECTOR = len(MODES)
_NO_PREDECESSOR = -9999  # scipy's marker


class FastGraph:
    """Immutable, class-independent structure of the combined graph. Build once
    per process from the real-km GeoGraph (~5 s)."""

    def __init__(self, combined_km, mode_ranges, hub_type_ranges):
        graph = combined_km.graph_object.graph
        n = len(graph)
        self.n = n
        self.nodes = combined_km.nodes
        degree = np.fromiter((len(edges) for edges in graph), dtype=np.int64, count=n)
        self.indptr = np.concatenate([[0], np.cumsum(degree)])
        total = int(self.indptr[-1])
        self.indices = np.fromiter(itertools.chain.from_iterable(graph), dtype=np.int32, count=total)
        self.km = np.fromiter(itertools.chain.from_iterable(e.values() for e in graph), dtype=np.float64, count=total)

        node_mode = np.full(n, -1, dtype=np.int8)
        for r in mode_ranges:
            node_mode[r.start:r.end] = _CONNECTOR if r.mode == "connector" else MODES.index(r.mode)
        if (node_mode < 0).any():
            raise ValueError("some nodes are in no mode range")
        self.hub_names = sorted({r.hub_type for r in hub_type_ranges})
        node_hub = np.full(n, -1, dtype=np.int8)
        for r in hub_type_ranges:
            node_hub[r.start:r.end] = self.hub_names.index(r.hub_type)

        src = np.repeat(np.arange(n, dtype=np.int32), degree)
        mu, mv = node_mode[src], node_mode[self.indices]
        real_pair = (mu == mv) & (mu != _CONNECTOR)
        approach = ((mu == _CONNECTOR) | (mv == _CONNECTOR)) & (mu != mv)
        self.edge_mode = np.full(total, -1, dtype=np.int8)  # -1: connector<->connector transfer edge, priced as plain km
        self.edge_mode[real_pair] = mu[real_pair]
        self.edge_mode[approach] = np.where(mu == _CONNECTOR, mv, mu)[approach]
        self.edge_hub = np.full(total, -1, dtype=np.int8)
        self.edge_hub[approach] = np.where(mu == _CONNECTOR, node_hub[src], node_hub[self.indices])[approach]
        self.is_flight = real_pair & (mu == MODES.index("air"))
        self.node_mode = node_mode

    def weights(self, cost_factors):
        """Edge weights (float64, aligned with .indices) under one cost bundle."""
        rate = np.array([cost_factors["road_long"] if m == "road" else cost_factors[m] for m in MODES] + [0.0])
        fee_by_hub = np.array([cost_factors.get("half_transfer_cost", {}).get(h, 0.0) for h in self.hub_names] + [0.0])
        priced = self.edge_mode >= 0
        w = self.km.copy()
        w[priced] = (
            self.km[priced] * rate[self.edge_mode[priced]]
            + fee_by_hub[self.edge_hub[priced]]  # edge_hub -1 indexes the trailing 0.0
            + np.where(self.is_flight[priced], cost_factors.get("air_fixed", 0.0), 0.0)
        )
        return w


class PricedGraph:
    """A FastGraph priced under one cost bundle, with a small memory of
    shortest-path trees (12 MB each) so several destinations from one origin cost
    one search."""

    def __init__(self, fast, cost_factors, tree_memory=8):
        self.fast = fast
        self.cost_factors = cost_factors
        self.weight = fast.weights(cost_factors)
        self.matrix = csr_matrix((self.weight, fast.indices, fast.indptr), shape=(fast.n, fast.n))
        self._trees = OrderedDict()
        self._tree_memory = tree_memory

    def tree(self, origin_idx):
        if origin_idx in self._trees:
            self._trees.move_to_end(origin_idx)
            return self._trees[origin_idx]
        dist, pred = dijkstra(self.matrix, directed=True, indices=origin_idx, return_predecessors=True)
        self._trees[origin_idx] = (dist, pred.astype(np.int32))
        while len(self._trees) > self._tree_memory:
            self._trees.popitem(last=False)
        return self._trees[origin_idx]

    def path_and_cost(self, origin_idx, destination_idx):
        """(node path, generalized cost with road at the long-haul rate) or None if unreachable."""
        dist, pred = self.tree(origin_idx)
        if not np.isfinite(dist[destination_idx]):
            return None
        path = [destination_idx]
        while path[-1] != origin_idx:
            path.append(int(pred[path[-1]]))
        path.reverse()
        return path, float(dist[destination_idx])

    def edges(self, path):
        """[(mode, real_km)] per edge of `path`, as journey._edge_modes_and_km returns them
        ("transfer" for connector<->connector edges) - but read from the stored real km,
        not recovered by un-scaling."""
        f = self.fast
        out = []
        for u, v in zip(path, path[1:]):
            lo, hi = f.indptr[u], f.indptr[u + 1]
            k = lo + int(np.flatnonzero(f.indices[lo:hi] == v)[0])
            mode = int(f.edge_mode[k])
            out.append(("transfer" if mode < 0 else MODES[mode], float(f.km[k])))
        return out


def journey_fn(priced, component_of, with_path=True):
    """Drop-in for journey._journey_for_indices(combined, mode_ranges, component_of, ...)
    used by journey_for_pair_with_road_fallback(journey_fn=...): same result dict
    (plus "route" with_path), computed on `priced`."""
    factors = priced.cost_factors

    def run(origin_idx, destination_idx, *_coordinates):
        if component_of[origin_idx] != component_of[destination_idx]:
            return {**journey._UNDECIDABLE_FIELDS, "undecidable_reason": "no_path"}
        found = priced.path_and_cost(origin_idx, destination_idx)
        if found is None:
            return {**journey._UNDECIDABLE_FIELDS, "undecidable_reason": "no_path"}
        path, length = found
        edges = priced.edges(path)
        out = journey._result_from_edges(edges, length, factors)
        if with_path:
            out["route"] = {"path": path, "coordinate_path": [priced.fast.nodes[i] for i in path], "edges": edges}
        return out

    return run
