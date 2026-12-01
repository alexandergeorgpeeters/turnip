# TURNIP

**Transport Using Rasters, Networks & Intermodal Pathfinding**

[![Dataset DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24717010.svg)](https://doi.org/10.5281/zenodo.24717010)

How far does food travel between countries, and by what means: truck, train, ship, barge or plane? TURNIP answers that for every pair of 246 countries. For each pair it picks one realistic freight route and reports the kilometres travelled by each mode. Multiply those kilometres by emission factors and you have the transport part of a food life-cycle assessment (LCA).

![Journey of a coffee: grown in Brazil, processed in Italy, consumed in Canada](docs/figures/coffee_journey_br_it_ca.png)

*Coffee grown in Brazil, roasted in Italy and drunk in Canada. Farm to roaster: 1,309 km by road and 9,572 km by sea. Roaster to consumer: 461 km by road and 9,131 km by sea. More in the [worked examples](docs/explanation/worked-examples.md).*

## The dataset

The results are published on Zenodo: **[doi.org/10.5281/zenodo.24717010](https://doi.org/10.5281/zenodo.24717010)** (CC BY 4.0; this link always opens the latest version, v1.1.0 is [10.5281/zenodo.24717011](https://doi.org/10.5281/zenodo.24717011)). You do not need this code to use them.

- **Every pair of 246 countries, in both directions, including journeys within one country.**
- **Between supply-chain roles:** from where crops are grown, to where food is processed, to where people live. For example, "Brazilian farms -> Italian processing" or "Italian processing -> Canadian consumers".
- **For six kinds of product.** Grain can wait for a ship; cut flowers cannot. The classes combine three levels of urgency (slow, medium, fast) with ambient or refrigerated transport.
- **Per journey:** the modes in order (e.g. road, sea, road) and the km on each.

The two-page README that comes with the dataset explains the columns and the common pitfalls.

## How it works

**One network of all transport modes.** Road and rail (OpenStreetMap), sea lanes, the main inland waterways, ferry links and air routes are joined into a single network. The modes connect only where goods really change mode: at seaports, river ports and airports. [More](docs/explanation/graph.md)

**Realistic start and end points.** A country's geographic centre is often far from its farms, factories or cities. TURNIP therefore picks one representative point per country for each role, from global maps:
- cultivation: harvested area of crops
- processing: built-up industrial and commercial surface
- consumption: population

[More](docs/explanation/role-legs.md)

**The least-cost route.** The route is the cheapest path through that network. Cost includes money and time: a slow ship is cheap, a plane is fast but expensive, and urgent or perishable goods put a higher value on time. Mode and port choice therefore follow from one search; they are not fixed in advance. A few rules keep routes realistic, for example truck drivers' rest and a fixed cost per flight. [More](docs/explanation/generalized-cost.md)

**Checked against real trade.** For EU imports, the mode TURNIP predicts matches the main mode recorded in Eurostat trade statistics for 90% of tonnes. [How it is checked](docs/explanation/validation.md) and [known limitations](docs/explanation/limitations.md).

## For modellers and developers

TURNIP is a Python package (`turnip`). Start here:

| I want to... | Go to |
|---|---|
| Install it and get the input data | [setup guide](docs/guides/setup.md) |
| Rerun the model, or rerun it with other parameters | [running guide](docs/guides/running.md), [parameters](docs/reference/parameters.md) |
| Look at single routes on a map and change costs interactively | [webapp guide](docs/guides/webapp.md) |
| Understand the output files | [outputs reference](docs/reference/outputs.md) |
| Know why something is the way it is | [decision log](docs/decisions/README.md) |
| See every document | [documentation index](docs/README.md) |
| Rebuild a released version | [releasing guide](docs/guides/releasing.md), [CHANGELOG](CHANGELOG.md) |

What is planned next: [ROADMAP](ROADMAP.md). Coding agents start at [AGENTS.md](AGENTS.md).

## How to cite

If you use the **results**, cite the dataset:

> Peeters, A., & Van linden, V. (2026). *TURNIP: multi-modal transport distances between 246 countries, by supply-chain role* (v1.1.0) [Data set]. Zenodo. https://doi.org/10.5281/zenodo.24717011

To cite the dataset without a version, use the concept DOI https://doi.org/10.5281/zenodo.24717010 instead.

If you use or adapt the **model code**, cite the software:

> Peeters, A., & Van linden, V. (2026). *TURNIP: Transport Using Rasters, Networks & Intermodal Pathfinding* (v1.1.0) [Computer software]. https://github.com/alexandergeorgpeeters/turnip

<details>
<summary>BibTeX</summary>

```bibtex
@dataset{peeters_turnip_data_2026,
  author    = {Peeters, Alexander and Van linden, Veerle},
  title     = {{TURNIP}: multi-modal transport distances between 246 countries, by supply-chain role},
  version   = {1.1.0},
  year      = {2026},
  publisher = {Zenodo},
  doi       = {10.5281/zenodo.24717011},
  url       = {https://doi.org/10.5281/zenodo.24717011}
}

@software{peeters_turnip_code_2026,
  author  = {Peeters, Alexander and Van linden, Veerle},
  title   = {{TURNIP}: Transport Using Rasters, Networks \& Intermodal Pathfinding},
  version = {1.1.0},
  year    = {2026},
  url     = {https://github.com/alexandergeorgpeeters/turnip}
}
```

</details>

GitHub's "Cite this repository" button reads [CITATION.cff](CITATION.cff).

## Licence, funding and data sources

Code and documentation: [EUPL-1.2](LICENSE). Results: CC BY 4.0.

Funded by the European Union under grant agreement No 101182220 ([FOODTURE](https://cordis.europa.eu/project/id/101182220)). Views and opinions expressed are those of the authors only and do not necessarily reflect those of the European Union, which cannot be held responsible for them.

Built on open data:
- Road and rail: OpenStreetMap (© OpenStreetMap contributors, ODbL), via [`scgraph`](https://pypi.org/project/scgraph/).
- Sea lanes: marnet.
- Ports: NGA World Port Index and UN/LOCODE (UNECE).
- Airports: OurAirports.
- Rivers: HydroRIVERS.
- Cropland: CROPGRIDS (Tang et al. 2024).
- Population and built-up surface: GHS-POP and GHS-BUILT-S (European Commission, Joint Research Centre).
- Boundaries: Natural Earth.

Full list and licences: [data licences](docs/reference/data-licences.md).
