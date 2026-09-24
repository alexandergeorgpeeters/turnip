"""Validation spike for Contraction Hierarchies (CH) and Transit Node
Routing (TNR) - two algorithms already bundled in the installed scgraph
library (contraction_hierarchies.py, transit_node_routing.py) but never
evaluated in this codebase. NOT a production change - this script doesn't
touch journey.py's real call paths at all, it just measures whether CH/TNR
would be worth adopting for a future huge-origin-count scenario (e.g. a
per-crop cultivation split: up to ~173 crops x 246 countries = ~42k
distinct origins - see docs/decisions/0014-per-crop-cultivation.md).

Why this matters: today's journey engine builds one full shortest-path TREE
per distinct origin (algorithm_fn="cached_shortest_path" - see
journey._journey_for_indices), at a documented ~2-3s each
(docs/guides/running.md "Runtime and memory"). That's fine for ~245-500 origins (a few minutes) but
would take ~35h for ~42k origins in ONE product class alone (config.py's own
PRODUCT_CLASSES has 6). CH/TNR instead do ONE preprocessing pass over the
whole graph (per product class, since scgraph still bakes weights in at
construction time - no per-query custom weight hook exists in ANY scgraph
algorithm), then answer arbitrary point-to-point queries via fast
bidirectional/lookup search - cost stops scaling with ORIGIN COUNT and
starts scaling with QUERY count instead. This script measures whether that
tradeoff is actually worth it in real numbers, and checks correctness
(confirmed by reading contraction_hierarchies.py directly: CH's search
result unpacks shortcuts back to real graph edges before returning the
path - journey._edge_modes_and_km should decompose it identically to a
cached_shortest_path result, but this script verifies that empirically
rather than just trusting the source read).

Usage: python scripts/spike_ch_tnr_routing.py
(uses the existing combined_graph_cache.pkl if present - loads in seconds;
builds it cold, ~10-12 min, one time, if missing)
"""

import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from transport import airports, config, country_list, country_points, journey, ports  # noqa: E402

SCRIPT_START = time.time()


def log(msg):
    # flush=True: this script's own earlier run sat with ZERO visible
    # output for 10+ minutes because Python fully buffers stdout when it's
    # not a terminal (piped to a file/background task) - not a terminal-only
    # quirk, print() alone silently hides progress in exactly that situation.
    print(f"[+{time.time() - SCRIPT_START:7.1f}s] {msg}", flush=True)


def rss_mb():
    """Current process working-set size, Windows-native (no psutil
    dependency) - copied from scripts/spike_graph_scale_check.py."""
    try:
        import ctypes
        from ctypes import wintypes

        class PMC(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        ctypes.windll.kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        ctypes.windll.psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
        c = PMC()
        c.cb = ctypes.sizeof(PMC)
        ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(c), c.cb)
        return c.WorkingSetSize / 1024 / 1024
    except Exception:
        return -1.0


N_SYNTHETIC_ORIGINS = 20000  # stand-in for a future per-crop-cultivation-sized origin set
# The cached_shortest_path BASELINE pays a fresh ~2-3s tree build per
# distinct origin (that's the whole thing being measured) - 300 origins
# would be ~12-15 min for that one algorithm alone with zero visibility
# into whether it's working. 30 is still a representative sample (the point
# is the PER-QUERY ms/query rate, which stabilizes fast) and keeps a first
# pass under ~2 min so something is clearly re-runnable/adjustable.
N_QUERY_ORIGINS_SAMPLED = 30
N_DESTINATIONS_PER_ORIGIN = 5
JITTER_DEG = 0.15  # ~15-17km at mid-latitudes - simulates crop-specific medoids clustering near an existing point, not identical to it
SEED = 20260923


def build_synthetic_origin_set(countries, rng):
    """Real country centroids + real committed role points
    (data/raw/country_role_points.csv), jittered and replicated up to
    N_SYNTHETIC_ORIGINS - a realistic geographic stand-in for a future
    per-crop cultivation point set (which doesn't exist yet - this script
    doesn't implement that feature, see the implementation plan). Weighted
    toward real graph coverage (country locations), not uniform-random over
    the globe, which would be mostly ocean and unrepresentative."""
    base_points = [(c["lat"], c["lon"]) for c in countries]
    try:
        role_points = country_points.load_role_points()
        base_points += [(p["lat"], p["lon"]) for p in role_points.values()]
    except FileNotFoundError:
        log("data/raw/country_role_points.csv not found - synthetic set uses country centroids only")

    synthetic = []
    while len(synthetic) < N_SYNTHETIC_ORIGINS:
        lat, lon = rng.choice(base_points)
        synthetic.append((lat + rng.uniform(-JITTER_DEG, JITTER_DEG), lon + rng.uniform(-JITTER_DEG, JITTER_DEG)))
    return synthetic


def decompose(combined, mode_ranges, hub_type_ranges, cost_factors, path):
    totals = journey.decompose_path_km(combined, path, mode_ranges, cost_factors, hub_type_ranges)
    return {
        "total_km": round(sum(totals.values()), 1),
        "mode_sequence": journey._mode_sequence(combined, path, mode_ranges, cost_factors, hub_type_ranges),
    }


def main():
    log("loading countries/ports/airports...")
    countries = country_list.load_countries()
    port_list = ports.load_ports(countries=countries)
    airport_list = airports.load_airports()

    cost_factors = config.PRODUCT_CLASSES[config.DEFAULT_PRODUCT_CLASS]
    log(f"loading/building combined graph for {config.DEFAULT_PRODUCT_CLASS}...")
    t0 = time.time()
    combined, mode_ranges, component_of, hub_type_ranges = journey.load_or_build_combined_graph(
        port_list, airport_list, cost_factors=cost_factors
    )
    log(f"graph ready in {time.time() - t0:.1f}s: {len(combined.nodes)} nodes, RSS {rss_mb():.0f} MB")

    graph_obj = combined.graph_object

    log("building Contraction Hierarchy (one-time preprocessing)...")
    t0 = time.time()
    graph_obj.create_contraction_hierarchy()
    ch_build_s = time.time() - t0
    log(f"CH built in {ch_build_s:.1f}s, RSS {rss_mb():.0f} MB")

    log("building Transit Node Routing hierarchy (one-time preprocessing)...")
    t0 = time.time()
    graph_obj.create_tnr_hierarchy()
    tnr_build_s = time.time() - t0
    log(f"TNR built in {tnr_build_s:.1f}s, RSS {rss_mb():.0f} MB")

    try:
        t0 = time.time()
        ch_path = str(Path(config.RAW_DIR) / "spike_ch_hierarchy.chjson")
        graph_obj.__ch_graph__.save_as_chjson(ch_path)
        size_mb = Path(ch_path).stat().st_size / 1e6
        log(f"CH serialized to {ch_path} in {time.time() - t0:.1f}s ({size_mb:.0f} MB) - "
            f"a real cache candidate alongside combined_graph_cache.pkl, one file per product class")
    except Exception as e:  # noqa: BLE001 - exploratory script, report and move on
        log(f"CH serialization failed (not fatal to this spike): {type(e).__name__}: {e}")

    rng = random.Random(SEED)
    log(f"building a {N_SYNTHETIC_ORIGINS}-point synthetic origin set (jittered real centroids/role points)...")
    synthetic_origins = build_synthetic_origin_set(countries, rng)
    query_origins = rng.sample(synthetic_origins, N_QUERY_ORIGINS_SAMPLED)
    destination_points = [(c["lat"], c["lon"]) for c in rng.sample(countries, N_DESTINATIONS_PER_ORIGIN * 4)]

    algorithms = ["cached_shortest_path", "contraction_hierarchy", "tnr"]
    timings = {a: [] for a in algorithms}
    decomposed = {a: {} for a in algorithms}  # (origin, dest) -> decompose() result
    errors = {a: 0 for a in algorithms}

    for algo in algorithms:
        log(f"querying {N_QUERY_ORIGINS_SAMPLED} origins x {N_DESTINATIONS_PER_ORIGIN} destinations via {algo}...")
        t0 = time.time()
        for i, (lat_a, lon_a) in enumerate(query_origins):
            dests = rng.sample(destination_points, N_DESTINATIONS_PER_ORIGIN)
            for lat_b, lon_b in dests:
                try:
                    r = combined.get_shortest_path(
                        origin_node={"latitude": lat_a, "longitude": lon_a},
                        destination_node={"latitude": lat_b, "longitude": lon_b},
                        output_units="km", algorithm_fn=algo, output_path=True, silent=True,
                    )
                    decomposed[algo][(lat_a, lon_a, lat_b, lon_b)] = decompose(
                        combined, mode_ranges, hub_type_ranges, cost_factors, r["path"]
                    )
                except Exception:
                    errors[algo] += 1
            if (i + 1) % 10 == 0 or i + 1 == len(query_origins):
                log(f"  {algo}: {i + 1}/{len(query_origins)} origins queried ({time.time() - t0:.1f}s elapsed)")
        timings[algo] = time.time() - t0
        log(f"{algo}: {timings[algo]:.1f}s total, {len(decomposed[algo])} decided, {errors[algo]} errors, RSS {rss_mb():.0f} MB")

    log("=== correctness: CH/TNR vs cached_shortest_path baseline ===")
    baseline = decomposed["cached_shortest_path"]
    for algo in ("contraction_hierarchy", "tnr"):
        mismatches = []
        compared = 0
        for key, base_result in baseline.items():
            if key not in decomposed[algo]:
                continue
            compared += 1
            other = decomposed[algo][key]
            if abs(other["total_km"] - base_result["total_km"]) > 0.5 or other["mode_sequence"] != base_result["mode_sequence"]:
                mismatches.append((key, base_result, other))
        log(f"{algo}: compared {compared} queries, {len(mismatches)} mismatches (>0.5km total_km or different mode_sequence)")
        for key, base_result, other in mismatches[:10]:
            log(f"  MISMATCH {key}: baseline={base_result} {algo}={other}")

    log("=== summary ===")
    n_queries = sum(len(d) for d in decomposed.values()) // len(algorithms)
    for algo in algorithms:
        per_query_ms = 1000 * timings[algo] / max(len(decomposed[algo]), 1)
        log(f"{algo}: {timings[algo]:.1f}s / {len(decomposed[algo])} queries = {per_query_ms:.2f}ms/query")

    log("=== extrapolation to a future ~42k-origin, 6-product-class scenario ===")
    target_origins = 42000
    target_classes = 6
    baseline_tree_s = 2.5  # documented per-origin tree-build cost, docs/guides/running.md "Runtime and memory"
    baseline_estimate_h = target_origins * target_classes * baseline_tree_s / 3600
    log(f"cached_shortest_path (current, with node-dedup): ~{target_origins} distinct origins x {target_classes} "
        f"classes x ~{baseline_tree_s}s/tree = ~{baseline_estimate_h:.1f}h serial "
        f"(node-dedup's real win depends on how many origins collapse onto shared nodes - not measured by this script)")
    ch_per_query_s = timings["contraction_hierarchy"] / max(len(decomposed["contraction_hierarchy"]), 1)
    # role legs: ~2 destination "roles" per cultivation-origin on average (processing + consumption)
    ch_estimate_h = target_classes * (ch_build_s + target_origins * 2 * ch_per_query_s) / 3600
    log(f"contraction_hierarchy: {target_classes} classes x (build ~{ch_build_s:.0f}s + {target_origins} origins x "
        f"~2 destinations x {ch_per_query_s*1000:.2f}ms/query) = ~{ch_estimate_h:.2f}h serial")
    tnr_per_query_s = timings["tnr"] / max(len(decomposed["tnr"]), 1)
    tnr_estimate_h = target_classes * (tnr_build_s + target_origins * 2 * tnr_per_query_s) / 3600
    log(f"tnr: {target_classes} classes x (build ~{tnr_build_s:.0f}s + {target_origins} origins x ~2 destinations x "
        f"{tnr_per_query_s*1000:.2f}ms/query) = ~{tnr_estimate_h:.2f}h serial")
    log("(both CH/TNR estimates parallelize further with --workers, same as today; the baseline's ~35h figure "
        "does too - compare the SHAPE of the estimates, not just raw hours, before deciding)")


if __name__ == "__main__":
    main()
