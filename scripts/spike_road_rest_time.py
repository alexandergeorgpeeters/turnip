"""Spike: what the road rest-time rule (config.ROAD_FREE_HOURS, ROAD_LONG_HAUL_SPEED_FACTOR)
and the air per-flight cost (config.AIR_FIXED_COST_EUR_PER_TONNE) do to a few routes.

Routes each pair (origin cultivation point -> destination consumption point, the
committed role points) under the chosen product classes with the real journey
code, and prints mode sequence, km, each continuous road run and the cost. Set
config.ROAD_LONG_HAUL_SPEED_FACTOR = 1.0 (rule off) in a scratch copy to compare.

Usage: python scripts/spike_road_rest_time.py [--classes medium_ambient,medium_refrigerated]
                                              [--pairs NG-AE,NG-SA,FR-AE]
Needs the cached graph (data/raw/combined_graph_cache.pkl); no rasters.
"""

import argparse
import gc
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR.parent / "src"))
sys.path.insert(0, str(SCRIPTS_DIR))

import plot_product_class_comparison_figure as cmp_fig  # noqa: E402  (load_context)
import plot_product_journey_figure as pjf  # noqa: E402  (route_leg)
from transport import config, journey  # noqa: E402


def main(classes, pairs):
    ctx = cmp_fig.load_context()
    rp = ctx["role_points"]
    print(f"rule: {config.ROAD_FREE_HOURS} h free, then x{config.ROAD_LONG_HAUL_SPEED_FACTOR} speed "
          f"({config.ROAD_FREE_HOURS * config.MODE_SPEED_KMH['road']:.0f} km per road run at full speed)")
    for cls in classes:
        factors = config.PRODUCT_CLASSES[cls]
        graph = journey.load_or_build_combined_graph(
            ctx["port_list"], ctx["airport_list"], ctx["inland_port_list"], cost_factors=factors
        )
        print(f"\n{cls}")
        for a, b in pairs:
            leg = pjf.route_leg(
                *graph[:3], (rp[(a, "cultivation")]["lat"], rp[(a, "cultivation")]["lon"]),
                (rp[(b, "consumption")]["lat"], rp[(b, "consumption")]["lon"]), graph[3], factors,
            )
            r = leg["result"]
            runs = [round(s["km"]) for s in leg["segments"] if s["mode"] == "road"]
            print(f"  {a}->{b}: {r['mode_sequence']:28s} {r['total_km']:>8,.0f} km  ~{r['total_cost_eur_per_tonne']:>7,.0f} EUR/t  road runs {runs}")
        del graph
        gc.collect()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Effect of the road rest-time rule on a few routes")
    parser.add_argument("--classes", default="medium_ambient,medium_refrigerated")
    parser.add_argument("--pairs", default="NG-AE,NG-SA,FR-AE,IN-FR,NG-CN")
    args = parser.parse_args()
    main(args.classes.split(","), [tuple(p.split("-")) for p in args.pairs.split(",")])
