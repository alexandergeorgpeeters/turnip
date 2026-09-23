"""How does scgraph's Contraction Hierarchies preprocessing time scale with
graph size? A full run against the real combined graph (~1.4M nodes)
stalled past 25 minutes with no completion (memory still climbing past
~4.5GB) - rather than wait out an unknown, possibly multi-hour full-graph
build blind, this measures CH build time on synthetic grid graphs of
increasing size (a standard stand-in for a sparse, roughly-planar road-like
network - each node has ~2-4 neighbors, similar sparsity to a real road
graph) to see the actual growth curve and extrapolate to the real graph's
scale, WITHOUT needing the real build to finish first.

Not a production change - this doesn't touch journey.py. See the
implementation plan (node-index dedup + CH/TNR validation) for context.

Usage: python scripts/spike_ch_scaling.py
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from scgraph.graph import Graph  # noqa: E402

SCRIPT_START = time.time()


def log(msg):
    print(f"[+{time.time() - SCRIPT_START:7.1f}s] {msg}", flush=True)


def build_grid_graph(side):
    """side x side grid, each node connected to its right/down neighbor
    (undirected via Graph's symmetric add) - N = side*side nodes, ~2N edges,
    avg degree ~4 in the interior - road-network-like sparsity, not a
    complete/dense graph."""
    n = side * side
    graph = [{} for _ in range(n)]

    def idx(r, c):
        return r * side + c

    for r in range(side):
        for c in range(side):
            i = idx(r, c)
            if c + 1 < side:
                j = idx(r, c + 1)
                w = 1.0 + (i % 7) * 0.1  # mild weight variation, not uniform
                graph[i][j] = w
                graph[j][i] = w
            if r + 1 < side:
                j = idx(r + 1, c)
                w = 1.0 + (i % 5) * 0.1
                graph[i][j] = w
                graph[j][i] = w
    return graph


SIZES = [10, 30, 60, 100, 160, 250]  # -> 100, 900, 3600, 10000, 25600, 62500 nodes
TIME_BUDGET_S = 180  # stop escalating sizes once one build alone exceeds this


def main():
    log("measuring CH build time vs synthetic grid-graph size (road-like sparsity)...")
    results = []
    for side in SIZES:
        graph = build_grid_graph(side)
        n = len(graph)
        g = Graph(graph=graph)
        t0 = time.time()
        g.create_contraction_hierarchy()
        elapsed = time.time() - t0
        results.append((n, elapsed))
        log(f"N={n:>7,} nodes ({2 * n:>7,} directed edges): CH build = {elapsed:7.2f}s "
            f"({elapsed / n * 1e6:.2f}us/node)")
        if elapsed > TIME_BUDGET_S:
            log(f"stopping early - this size alone exceeded the {TIME_BUDGET_S}s budget")
            break

    log("=== growth rate between consecutive sizes ===")
    for (n1, t1), (n2, t2) in zip(results, results[1:]):
        if t1 <= 0:
            continue
        node_ratio = n2 / n1
        time_ratio = t2 / t1
        # if CH build were O(N), time_ratio ~= node_ratio; O(N log N) somewhat
        # above that; O(N^1.5) or worse grows much faster than node_ratio.
        log(f"N x{node_ratio:.1f} ({n1:,}->{n2:,}): time x{time_ratio:.1f} "
            f"({'roughly linear' if time_ratio < node_ratio * 1.5 else 'SUPER-LINEAR - scales worse than N'})")

    log("=== extrapolation to the real combined graph (~1,400,245 nodes) ===")
    if len(results) >= 2:
        n1, t1 = results[-2]
        n2, t2 = results[-1]
        import math
        # fit time = a * n^b from the last two measured points
        b = math.log(t2 / t1) / math.log(n2 / n1) if t1 > 0 else 1.0
        a = t2 / (n2**b)
        real_n = 1_400_245
        estimate_s = a * (real_n**b)
        log(f"fitted time ~ N^{b:.2f} from the last two sizes measured")
        log(f"extrapolated CH build time at N={real_n:,}: ~{estimate_s:.0f}s (~{estimate_s / 3600:.1f}h) - "
            f"EXTRAPOLATION ONLY, real road networks are not perfect grids and scgraph's witness-search "
            f"heuristic cost depends on actual local connectivity, not just node count - treat this as an "
            f"order-of-magnitude signal, not a precise prediction")
        if estimate_s / 3600 > 1:
            log("this alone is enough signal that a full-graph CH build is NOT a cheap one-time cost in this "
                "implementation - matches the real stalled run (25+ min, not yet done, memory still growing)")
    else:
        log("not enough data points collected to fit a growth curve")


if __name__ == "__main__":
    main()
