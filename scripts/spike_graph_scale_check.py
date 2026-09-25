"""Scale + connectivity check for the combined journey graph - run this after
ANY change to which ports/airports/inland ports go into the graph (ports.py,
airports.py, inland_ports.py, network_graph.build_air_geograph), the sea
graph's edges (network_graph.exclude_arctic_edges) or the waterway graph
(waterway.py) - BEFORE starting a full run.

Why it exists: adding all Small ports + medium airports as one complete air
graph looked fine on build time and memory, but made every per-origin
shortest-path tree take ~67s instead of ~3s (a ~1.5h full run instead of ~3
min) - a cost nothing measured until the full run was underway. So this
reports, for the current graph:
  - hub counts, cache file size, RSS
  - edge count per mode (a mode that suddenly dominates is the warning sign)
  - first-call tree time for a few real origins (the number that scales the
    full run: ~245 origins x this)
  - whether the countries that used to be fully disconnected are now decided
    (Spain/Andorra/Guadeloupe/DR Congo/Tanzania snapped onto isolated
    fragments; Guatemala had a ~1,400 km road leg to a neighbour's port)

Usage: python scripts/spike_graph_scale_check.py
(builds + caches the graph if data/raw/combined_graph_cache.pkl is missing:
one-time ~7-10 min)
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from transport import airports, config, country_list, inland_ports, journey, ports  # noqa: E402


def rss_mb():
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


def main():
    t0 = time.time()
    countries = country_list.load_countries()
    by_code = {c["alpha_2"]: c for c in countries}
    port_list = ports.load_ports(countries=countries)
    airport_list = airports.load_airports()
    inland_port_list = inland_ports.load_inland_ports(existing_ports=port_list)
    n_hub = sum(1 for a in airport_list if a["role"] == "hub")
    print(f"{len(port_list)} ports; {len(inland_port_list)} inland ports; "
          f"{len(airport_list)} airports ({n_hub} hubs + {len(airport_list) - n_hub} spokes)")

    combined, mode_ranges, component_of, _hub_type_ranges = journey.load_or_build_combined_graph(
        port_list, airport_list, inland_port_list
    )
    cache = config.COMBINED_GRAPH_CACHE_PKL
    print(f"graph ready in {time.time() - t0:.0f}s: {len(combined.nodes)} nodes, "
          f"cache {cache.stat().st_size / 1e6:.0f} MB, RSS {rss_mb():.0f} MB")

    graph = combined.graph_object.unreduced_graph
    total = 0
    for r in mode_ranges:
        edges = sum(len(graph[i]) for i in range(r.start, r.end))
        total += edges
        print(f"  {r.mode:9s} nodes {r.end - r.start:8d}  edges {edges:10d}")
    print(f"  total edges {total}")

    road_kdtree = journey.build_mode_kdtree(combined, mode_ranges, "road", component_of)
    node_index = journey._build_country_node_index(combined, mode_ranges, component_of, road_kdtree, countries)

    print("\nfirst-call (tree build) time per origin - target ~3-5s, NOT tens of seconds:")
    for origin in ("FR", "BR", "JP"):
        o, d = by_code[origin], by_code["DE" if origin != "FR" else "CN"]
        snap = node_index[origin]
        oi, ri = snap.node_idx, snap.road_idx
        t = time.time()
        journey.journey_for_pair_with_road_fallback(
            combined, mode_ranges, component_of, road_kdtree, o["lat"], o["lon"], d["lat"], d["lon"]
        )
        print(f"  {origin}: {time.time() - t:.1f}s")
        journey._evict_origin_cache(combined, oi, ri)

    print("\ncountries that used to be fully undecidable, vs a fixed set of partners:")
    partners = ["DE", "US", "CN", "BR", "AU", "NZ", "ZA", "IN"]
    for code in ["ES", "AD", "GP", "CD", "TZ", "HT", "TL", "AX", "AI", "DM", "GG", "JE", "PM", "GT"]:
        o = by_code[code]
        snap = node_index[code]
        oi, ri = snap.node_idx, snap.road_idx
        row = []
        for p in partners:
            if p == code:
                continue
            d = by_code[p]
            r = journey.journey_for_pair_with_road_fallback(
                combined, mode_ranges, component_of, road_kdtree, o["lat"], o["lon"], d["lat"], d["lon"]
            )
            row.append(f"{p}:{r['total_km']:.0f}" if r["total_km"] is not None else f"{p}:--")
        journey._evict_origin_cache(combined, oi, ri)
        print(f"  {code}: " + " ".join(row))
    print(f"\ntotal {time.time() - t0:.0f}s, final RSS {rss_mb():.0f} MB")


if __name__ == "__main__":
    main()
