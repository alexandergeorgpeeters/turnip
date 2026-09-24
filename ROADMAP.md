# Roadmap

What is open and next. What shipped, what was tried and rejected, and why: the [decision log](docs/decisions/README.md). How it works: [README](README.md) and [docs/](docs/README.md).

## Status

- **Shipped:** the unified graph and generalized cost model (six product classes), road rest time, air per-flight cost, role points from rasters, 100% pair coverage, minutes-scale runs.
- **Committed outputs are stale relative to the model:** `data/output/transport_distances_by_class.csv` and `transport_distances_by_role.csv` were produced before the road rest-time rule and the air per-flight cost; the role file also predates the cost column. Regenerate when convenient (delete the per-class checkpoints first; no graph-cache rebuild needed). See [outputs](docs/reference/outputs.md).
- **Built, never run on real data:** per-crop cultivation (173 crops x 246 countries), all three phases ([decision 0014](docs/decisions/0014-per-crop-cultivation.md), [design and estimates](docs/explanation/role-legs.md)). Next steps in order: `spike_cultivation_by_crop_diagnostic.py` (minutes; gives `R`), `compute_cultivation_by_crop.py` (hours), a `--crops coffee` smoke run, then the full sharded run.

## Open findings (from the cost-model work)

- **Trucks still beat sea on some lanes under `normal`.** Nigeria -> UAE is one 8,255 km truck run (~1,443 EUR/t) against ~1,968 by sea. Sea at 26 km/h is time-dominated, needs a ~2x detour and pays 96 h port holds. Levers: the sea side (speed, port hold, network detours) or a stronger `ROAD_LONG_HAUL_SPEED_FACTOR` (~0.25 flips it). [decision 0012](docs/decisions/0012-road-rest-time.md), [0013](docs/decisions/0013-air-per-flight-cost.md).
- **Role points snap to the nearest node of any mode.** Turkey's cultivation point lands on an isolated inland-waterway fragment reachable only through an 87 km air leg, so every Turkey-origin route starts with that hop (~+400 EUR). Snap role points to the road/rail network instead.
- **Reported cost includes the off-graph snap distance at 1 EUR/km** (`scgraph` `length`): 13-34 EUR on the Nigeria pairs, 1-3% of a `normal` cost. Price the snap as road, or exclude it.
- **No ferry / short-sea mode.** Bridging a strait by sea costs two 96 h port holds, so cheap short crossings are not representable (air per-flight cost removed the air workaround).
- **Rail can beat a short sea leg** (Rotterdam -> Genoa): a cost-calibration item.
- **Fresh VOT (50 EUR/tonne-hour) is the most judgment-heavy parameter** ([cost model](docs/explanation/generalized-cost.md) section 4).

## Future work

- **Product classes x role legs.** Role legs use the default class's cost factors. Combining both is 3 role legs x 6 classes = 18 journey computations instead of 4; do it after a full real run has sanity-checked the parameters. `CROP_PRODUCT_CLASSES` maps only 4 of 173 crops.
- **More than one representative point per country and role (K>1).** Spike first: K=1 vs K=5 on the ~20 largest countries, adopt only where distances move (the US, Russia, Brazil, Australia have medoids 400-3,200 km from the centroid).
- **Nearest-match (earth mover's) within-country distance** as the lower bound next to the independent-pairing mean.
- **A better processing proxy.** Non-residential built-up correlates strongly with population and includes retail and offices; an industrial food-processing proxy would be an upgrade.
- **Faster shortest paths for the per-crop scale**, if the run proves too slow: an on-demand path, a handful of crop groups, or a compiled implementation (Contraction Hierarchies in `scgraph` does not scale here, [decision 0004](docs/decisions/0004-contraction-hierarchies-and-tnr-rejected.md)).
- **A small webapp to visualize a chosen route.** Given a country pair (or an arbitrary point pair now that role points exist), show the route on a map with the port/airport used and the leg-by-leg mode breakdown. Compute on demand rather than storing the matrix. Needs one addition to `journey.py`: `journey_for_pair` returns only aggregated km per mode, not the `coordinate_path` polyline `get_shortest_path` already produces. Optional, lower priority.

## Housekeeping

- Untagged legacy paths in `config.py` (`journeys_pairs.jsonl`, `journeys_raw.json`, `transport_distances.csv`) are still defaults of low-level functions but no documented command produces them; remove or repoint.
- `journey.py`'s module docstring still says never to surface `result["length"]`; it is now the reported cost (see [routing](docs/explanation/routing.md)).
