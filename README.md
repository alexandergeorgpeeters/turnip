# TURNIP

**TURNIP: Transport Using Rasters, Networks & Intermodal Pathfinding.** For every pair of ISO 3166-1 countries, TURNIP decides one realistic multi-modal **journey** - e.g. "France -> Brazil: 42 km road + 8,400 km sea + 15 km road" - for use in Foodture's food-LCA transport-emission calculations. It runs a single cheapest-*cost* search over one graph that combines real road, rail, sea, inland-waterway and air networks, instead of leaving mode selection to a downstream consumer.

![Journey of a coffee: grown in Brazil, processed in Italy, consumed in Canada](docs/figures/coffee_journey_br_it_ca.png)

*A coffee grown in Brazil, processed in Italy, consumed in Canada: the route the pipeline decides for each leg. More in [worked examples](docs/explanation/worked-examples.md).*

## What you get

`data/output/transport_distances_by_class.csv`: one row per ordered country pair and product class, with the mode sequence, km per mode, total km, and a generalized cost in EUR per tonne:

```
origin_iso2,...,destination_iso2,...,product_class,journey_mode_sequence,journey_road_km,...,journey_total_km,journey_total_cost_eur_per_tonne
AD,...,AE,...,slow_ambient,"road,sea,rail",209.8,...,7905.4,336.86
```

Also role-specific legs (cultivation, processing, consumption points derived from rasters instead of country centroids) and an optional per-crop extension. All files and columns: [outputs reference](docs/reference/outputs.md).

## How it works, in six lines

1. **One graph.** Road, rail, sea, waterway and air networks are merged into one graph, connected only at real ports and airports, so port choice *emerges* from the search. [graph](docs/explanation/graph.md)
2. **Cost, not distance.** Every edge costs `km x [money per km + value of time / speed]`, plus a transfer fee at each mode change; slow, medium and fast, ambient or refrigerated cargo each get their own weights (6 product classes). [cost model](docs/explanation/generalized-cost.md)
3. **Realism rules.** Road rest time after 12 h of driving, a per-flight cost for air, no Northern Sea Route, no arbitrary small-port choice. [decisions](docs/decisions/README.md)
4. **Fast enough to rerun.** One shortest-path tree per origin, a shared cached graph, parallel by origin country: minutes for the centroid matrix. [routing](docs/explanation/routing.md), [running](docs/guides/running.md)
5. **Role points.** Cultivation, processing and consumption rarely sit at a country's centroid; representative points come from harvested-area, built-up and population rasters. [role legs](docs/explanation/role-legs.md)
6. **Honest about limits.** [limitations](docs/explanation/limitations.md), [ROADMAP](ROADMAP.md).

## Quick start

```
python -m venv .venv
.venv/Scripts/activate      # or source .venv/bin/activate
pip install -r requirements-lock.txt
pip install -e .
python -m pytest -q
python scripts/run_pipeline.py --stage journey --product-class all --workers 4   # long; resumable, live progress bar
python scripts/run_pipeline.py --stage postprocess --product-class all
```

Input data to download first: [setup guide](docs/guides/setup.md) (`python scripts/fetch_data.py` fetches it). Every stage, flag and runtime: [running guide](docs/guides/running.md).

**Look at a route, change the parameters:** a local webapp (map, three-country route bar, every cost parameter editable with instant recalculation):

```
pip install -r requirements-web.txt
pip install -e .
python scripts/fetch_data.py
python -m webapp
```

Details and how to share it: [webapp guide](docs/guides/webapp.md).

## Documentation

Full index: [docs/README.md](docs/README.md). Agents: [AGENTS.md](AGENTS.md).

| | |
|---|---|
| **Guides** | [setup](docs/guides/setup.md), [running](docs/guides/running.md), [webapp](docs/guides/webapp.md) |
| **Explanation** | [graph](docs/explanation/graph.md), [routing](docs/explanation/routing.md), [cost model](docs/explanation/generalized-cost.md), [role legs](docs/explanation/role-legs.md), [worked examples](docs/explanation/worked-examples.md), [limitations](docs/explanation/limitations.md) |
| **Reference** | [outputs](docs/reference/outputs.md), [parameters](docs/reference/parameters.md), [scripts](docs/reference/scripts.md) |
| **Why it is the way it is** | [decision log](docs/decisions/README.md) (includes what was tried and rejected) |
| **What is next** | [ROADMAP](ROADMAP.md) |

## Data sources

Road, rail and maritime networks: [`scgraph`](https://pypi.org/project/scgraph/) (OpenStreetMap, marnet). Ports: NGA World Port Index; inland ports: UN/LOCODE (UNECE). Airports: OurAirports. Rivers: HydroRIVERS v1.0. Cropland: CROPGRIDS v1.08 (Tang et al. 2024, CC BY 4.0). Population and non-residential built-up surface: GHS-POP R2023A and EMC/GHS-BUILT-S R2025A - European Commission, Joint Research Centre, reuse authorised with source acknowledgement. Boundaries: Natural Earth. Countries: `pycountry`, `countryinfo`. Download locations and licences: [setup guide](docs/guides/setup.md); what may be redistributed: [data licences](docs/reference/data-licences.md).

## Licence and citation

Funded by the European Union under grant agreement No 101182220 ([FOODTURE](https://cordis.europa.eu/project/id/101182220)).

Code and documentation: [EUPL-1.2](LICENSE). Result files of a release: CC BY 4.0. Please cite the release version you used; [CITATION.cff](CITATION.cff) has the details (GitHub shows it under "Cite this repository"). Releases and how to recalculate one: [releasing](docs/guides/releasing.md), [CHANGELOG](CHANGELOG.md).
