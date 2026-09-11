"""Efficiency investigation spike - NOT part of the pipeline, doesn't write
any pipeline data. Measures four things relevant to speeding up the ~3 hour
journey stage (see the README's roadmap):

1. Pickle round-trip of the combined graph (disk caching feasibility).
2. `cached_shortest_path` vs `bidirectional_dijkstra` for a grouped-by-origin
   workload - mirrors how compute_all_journeys actually iterates (same
   origin, many destinations), since cached_shortest_path computes a full
   shortest-path tree once per origin then reuses it for every destination
   from that origin.
3. Contraction hierarchy preprocessing time and query speed.
4. Process memory footprint at each stage (multiprocessing feasibility -
   each worker would need its own full graph copy).

Prints a running elapsed-time-since-start next to every section, plus a
final total, so progress/ETA is visible when watching a long run remotely.

Usage: python scripts/spike_journey_efficiency.py

RESULT (see README roadmap): pickle-caching the combined graph was adopted
(journey.load_or_build_combined_graph) - ~150x faster than a cold build,
reproduced reliably and consistently across many runs.

`cached_shortest_path` was NOT adopted, but NOT because it was shown to be
broken - attempting to validate its ~18-20x number (below) against real
off-graph country-centroid queries (rather than this benchmark's on-graph
combined.nodes[idx] points) hit wildly inconsistent single-query timing on
the dev machine used for this investigation: the SAME query measured
anywhere from 44ms to 1100+s across repeated attempts, reproduced with
BOTH bidirectional_dijkstra and cached_shortest_path and with BOTH a fresh
and a cached-and-reloaded graph. That rules out this benchmark's on-graph
methodology, load_or_build_combined_graph, and either specific algorithm as
the cause - it points to noise in that measurement environment instead.
journey.py was kept on the pre-existing, already-proven bidirectional_dijkstra
default rather than shipping an algorithm change that couldn't be reliably
validated. Re-benchmark both algorithms against real off-graph coordinates
on a stable/target machine before revisiting this choice.

Contraction hierarchy preprocessing (~20 min for this graph) was rejected
regardless of the above - its one-time cost is real and deterministic, and
even its best-case measured query time here didn't beat cached_shortest_path's.
"""

import pickle
import random
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from transport import airports, journey, ports  # noqa: E402

SCRIPT_START = time.time()


def elapsed():
    return time.time() - SCRIPT_START


def log(msg):
    print(f"[+{elapsed():6.1f}s] {msg}")


def rss_mb():
    """Cross-platform current-process memory (working set / RSS) in MB.
    Returns -1.0 if unavailable on this platform."""
    try:
        import resource  # POSIX only

        val = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        # ru_maxrss is KB on Linux, bytes on macOS
        return val / 1024 if val > 10**7 else val / 1024
    except ImportError:
        pass
    try:
        import ctypes
        from ctypes import wintypes

        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        ctypes.windll.kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        ctypes.windll.psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(PROCESS_MEMORY_COUNTERS),
            wintypes.DWORD,
        ]
        counters = PROCESS_MEMORY_COUNTERS()
        counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
        handle = ctypes.windll.kernel32.GetCurrentProcess()
        ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb)
        return counters.WorkingSetSize / (1024 * 1024)
    except Exception:
        return -1.0


def main():
    log(f"baseline RSS: {rss_mb():.0f} MB")

    t0 = time.time()
    port_list = ports.load_ports()
    airport_list = airports.load_airports()
    combined, mode_ranges, component_of = journey.build_combined_graph(port_list, airport_list)
    build_time = time.time() - t0
    log("=== graph build ===")
    log(f"build time: {build_time:.1f}s, nodes: {len(combined.nodes)}")
    log(f"RSS after build: {rss_mb():.0f} MB")

    # --- 1. pickle round-trip (disk caching feasibility) ---
    log("=== pickle round-trip ===")
    cache_path = Path(tempfile.gettempdir()) / "spike_journey_efficiency_cache_test.pkl"
    t0 = time.time()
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
    dump_time = time.time() - t0
    size_mb = cache_path.stat().st_size / (1024 * 1024)
    log(f"pickle dump time: {dump_time:.1f}s, size: {size_mb:.0f} MB")

    t0 = time.time()
    with open(cache_path, "rb") as f:
        loaded = pickle.load(f)
    load_time = time.time() - t0
    log(f"pickle load time: {load_time:.1f}s")

    from scgraph.geograph import GeoGraph

    t0 = time.time()
    GeoGraph(graph=loaded["graph"], nodes=loaded["nodes"])
    reconstruct_time = time.time() - t0
    log(f"GeoGraph reconstruction (incl geokdtree rebuild) time: {reconstruct_time:.1f}s")
    log(f"total cache-load path: {load_time + reconstruct_time:.1f}s vs {build_time:.1f}s cold build")
    cache_path.unlink()

    # --- 2. cached_shortest_path vs bidirectional_dijkstra, grouped-by-origin workload ---
    log("=== cached_shortest_path vs bidirectional_dijkstra (grouped-by-origin) ===")
    random.seed(42)
    sample_node_indices = random.sample(range(len(combined.nodes)), 5)
    n_destinations = 60
    dest_indices = random.sample(range(len(combined.nodes)), n_destinations)

    for origin_idx in sample_node_indices:
        origin_coord = combined.nodes[origin_idx]

        t0 = time.time()
        bd_success = 0
        for dest_idx in dest_indices:
            if component_of[origin_idx] != component_of[dest_idx]:
                continue
            dest_coord = combined.nodes[dest_idx]
            try:
                combined.get_shortest_path(
                    origin_node={"latitude": origin_coord[0], "longitude": origin_coord[1]},
                    destination_node={"latitude": dest_coord[0], "longitude": dest_coord[1]},
                    output_units="km",
                    algorithm_fn="bidirectional_dijkstra",
                    silent=True,
                )
                bd_success += 1
            except Exception:
                pass
        bd_time = time.time() - t0

        t0 = time.time()
        csp_success = 0
        for dest_idx in dest_indices:
            if component_of[origin_idx] != component_of[dest_idx]:
                continue
            dest_coord = combined.nodes[dest_idx]
            try:
                combined.get_shortest_path(
                    origin_node={"latitude": origin_coord[0], "longitude": origin_coord[1]},
                    destination_node={"latitude": dest_coord[0], "longitude": dest_coord[1]},
                    output_units="km",
                    algorithm_fn="cached_shortest_path",
                    silent=True,
                )
                csp_success += 1
            except Exception:
                pass
        csp_time = time.time() - t0

        log(
            f"  origin_idx={origin_idx}: bidirectional_dijkstra {bd_time:.2f}s ({bd_success} reachable), "
            f"cached_shortest_path {csp_time:.2f}s ({csp_success} reachable)"
        )

    log(f"RSS after cached_shortest_path tests: {rss_mb():.0f} MB")

    # --- 3. contraction hierarchy preprocessing time ---
    log("=== contraction hierarchy preprocessing ===")
    t0 = time.time()
    try:
        combined.graph_object.create_contraction_hierarchy()
        ch_time = time.time() - t0
        log(f"CH preprocessing time: {ch_time:.1f}s")
        log(f"RSS after CH preprocessing: {rss_mb():.0f} MB")

        t0 = time.time()
        ch_success = 0
        origin_idx = sample_node_indices[0]
        origin_coord = combined.nodes[origin_idx]
        for dest_idx in dest_indices:
            if component_of[origin_idx] != component_of[dest_idx]:
                continue
            dest_coord = combined.nodes[dest_idx]
            try:
                combined.get_shortest_path(
                    origin_node={"latitude": origin_coord[0], "longitude": origin_coord[1]},
                    destination_node={"latitude": dest_coord[0], "longitude": dest_coord[1]},
                    output_units="km",
                    algorithm_fn="contraction_hierarchy",
                    silent=True,
                )
                ch_success += 1
            except Exception:
                pass
        ch_query_time = time.time() - t0
        log(
            f"CH queries for {len(dest_indices)} destinations from one origin: "
            f"{ch_query_time:.2f}s ({ch_success} reachable)"
        )
    except Exception as e:
        log(f"CH preprocessing FAILED: {type(e).__name__}: {e}")

    log(f"=== final RSS: {rss_mb():.0f} MB ===")
    log(f"=== TOTAL SCRIPT TIME: {elapsed():.1f}s ({elapsed() / 60:.1f} min) ===")


if __name__ == "__main__":
    main()
