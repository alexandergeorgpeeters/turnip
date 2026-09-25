# Roadmap

What is open and next. What shipped, what was tried and rejected, and why: the [decision log](docs/decisions/README.md). How it works: [README](README.md) and [docs/](docs/README.md).

## Status

- **Shipped:** the unified graph and generalized cost model (six product classes), road rest time, air per-flight cost, role points from rasters, minutes-scale runs, the point snap onto the road network and hub connector caps ([0016](docs/decisions/0016-point-snap-and-connector-caps.md)), the navigable-river whitelist ([0017](docs/decisions/0017-navigable-river-whitelist.md)). Centroid coverage: Canada (498 km from a road) enters at a sea node 164 km away, an unrealistic centroid route; its role points route properly.
- **Committed outputs are stale relative to the model:** `data/output/transport_distances_by_class.csv` (the 2026-09-24 rerun) predates the point snap, the connector caps and the waterway whitelist; `transport_distances_by_role.csv` also predates the road rest-time rule, the air per-flight cost and the cost column. Regenerate (delete the per-class checkpoints first; the graph cache rebuilds itself, about 10-12 minutes). See [outputs](docs/reference/outputs.md).
- **Built, never run on real data:** per-crop cultivation (173 crops x 246 countries), all three phases ([decision 0014](docs/decisions/0014-per-crop-cultivation.md), [design and estimates](docs/explanation/role-legs.md)). Next steps in order: `spike_cultivation_by_crop_diagnostic.py` (minutes; gives `R`), `compute_cultivation_by_crop.py` (hours), a `--crops coffee` smoke run, then the full sharded run.

## Open findings (from the cost-model work)

- **Trucks still beat sea on some lanes under `normal`.** Nigeria -> UAE is one 8,255 km truck run (~1,443 EUR/t) against ~1,968 by sea. Sea at 26 km/h is time-dominated, needs a ~2x detour and pays 96 h port holds. Levers: the sea side (speed, port hold, network detours) or a stronger `ROAD_LONG_HAUL_SPEED_FACTOR` (~0.25 flips it). [decision 0012](docs/decisions/0012-road-rest-time.md), [0013](docs/decisions/0013-air-per-flight-cost.md).
- **No ferry / short-sea mode.** Bridging a strait by sea costs two 96 h port holds, so cheap short crossings are not representable (air per-flight cost removed the air workaround).
- **Rail can beat a short sea leg** (Rotterdam -> Genoa): a cost-calibration item.
- **Very long rail and road hauls under `normal`** (rerun 2026-09-24, before the snap fix): road over 5,000 km in 5.4% of journeys (up to 13,979 km, China -> Togo), rail over 5,000 km in 4.1% (Belgium -> China 10,036 km by rail). A sweep on 28 origins: cutting the port hold 96 -> 24 h fixes trucks (6.2% -> 2.1% over 5,000 km) but not rail (6.7% -> 6.1%); only with sea at 40 km/h as well does Belgium -> China go by ship (24 h + 40 km/h: road 0.8%, rail 1.1%, median cost -32%). The binding lever is sea speed / the sea time cost (sourced at 26 km/h, slow steaming), or a rail long-haul penalty like the road rest rule. After the snap fix, connector caps and whitelist the same 28-origin sample shows road over 5,000 km in 10.3% of journeys (the flights and river runs moved onto the road network; Mali -> China 13,314 km, CAR -> China 12,281 km), so the sea-side lever is now the main open item - decide it on clean routes.
- **Short air bridges over closed borders and network gaps**: Morocco-Algeria (52 km) and Armenia-Azerbaijan (85 km) get a flight; fixed links may be missing from the road/rail data (Denmark -> Sweden goes by sea to the Oslofjord, Sweden -> Poland 4,400 km of rail round the Gulf of Bothnia, so the Oresund and Great Belt look absent); South Korea -> China (`normal`) is a 2,700 km road run, presumably through North Korea. Needs a short manual closed-border list.
- **Fresh VOT (50 EUR/tonne-hour) is the most judgment-heavy parameter** ([cost model](docs/explanation/generalized-cost.md) section 4).

## Future work

- **Product classes x role legs.** Role legs use the default class's cost factors. Combining both is 3 role legs x 6 classes = 18 journey computations instead of 4; do it after a full real run has sanity-checked the parameters. `CROP_PRODUCT_CLASSES` maps only 4 of 173 crops.
- **More than one representative point per country and role (K>1).** Spike first: K=1 vs K=5 on the ~20 largest countries, adopt only where distances move (the US, Russia, Brazil, Australia have medoids 400-3,200 km from the centroid).
- **Nearest-match (earth mover's) within-country distance** as the lower bound next to the independent-pairing mean.
- **A better processing proxy.** Non-residential built-up correlates strongly with population and includes retail and offices; an industrial food-processing proxy would be an upgrade.
- **Faster shortest paths for the per-crop scale**, if the run proves too slow: an on-demand path, a handful of crop groups, or a compiled implementation (Contraction Hierarchies in `scgraph` does not scale here, [decision 0004](docs/decisions/0004-contraction-hierarchies-and-tnr-rejected.md)).
- **Webapp: done as a local app** ([guide](docs/guides/webapp.md), [decision 0018](docs/decisions/0018-webapp-and-vectorised-engine.md)). Open: arbitrary point pairs (click two points instead of countries), per-crop cultivation points in the picker, a hosted or static version for people who will not install anything (needs a runtime data bundle and a licence check), and a LICENSE file before the repository is promoted.
- **Use the vectorised engine in the pipeline.** `routing_engine` searches from a new origin in 0.15-0.3 s against 2-5 s on `scgraph` ([decision 0018](docs/decisions/0018-webapp-and-vectorised-engine.md)); wiring it into `compute_all_journeys` could remove the run-time worry for per-crop scale. Needs the parity check on a full class run first.

## Housekeeping

- Untagged legacy paths in `config.py` (`journeys_pairs.jsonl`, `journeys_raw.json`, `transport_distances.csv`) are still defaults of low-level functions but no documented command produces them; remove or repoint.
- `journey.py`'s module docstring still says never to surface `result["length"]`; it is now the reported cost (see [routing](docs/explanation/routing.md)).
