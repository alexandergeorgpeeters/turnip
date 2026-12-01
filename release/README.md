---
title: "TURNIP: multi-modal transport distances between 246 countries, by supply-chain role (v{{version}})"
---

<!-- Template: scripts/build_release.py fills the {{...}} fields and renders a PDF. Keep it at two pages. -->

**Alexander Peeters** (ORCID 0009-0005-3571-8682) and **Veerle Van linden** (ORCID 0000-0002-2264-550X), Flanders Research Institute for Agriculture, Fisheries and Food (ILVO). Version {{version}}, {{date}}. DOI {{doi}}. Licence CC BY 4.0. Model: **TURNIP** (Transport Using Rasters, Networks & Intermodal Pathfinding). Code: <https://github.com/alexandergeorgpeeters/turnip> (tag `v{{version}}`).

## 1. How to use the file

**What it is.** One realistic freight journey for every ordered pair of 246 countries (ISO 3166-1), from the location of one supply-chain role to another. Each journey gives km per transport mode, for use in food life-cycle assessment (LCA). File: `{{csv_name}}` (gzip CSV, UTF-8, {{role_rows}} rows, sha256 `{{csv_sha256}}`).

**One row** = origin country and role -> destination country and role, under one product class. Key: `(origin_iso2, origin_role, destination_iso2, destination_role, product_class)`. Rows = 6 classes x 5 role pairs x 246 x 246. Both directions are present, and the same-country rows are included.

**Roles** (one representative point per country and role, from gridded data):

| Role | Located by |
|---|---|
| `cultivation` (C) | harvested area of all crops (CROPGRIDS) |
| `processing` (P) | non-residential built-up surface (GHS-BUILT-S) |
| `consumption` (U) | population (GHS-POP) |

Role pairs: C->P, P->C (e.g. fertiliser to farm), P->U, C->U and P->P (two processing steps). To build a chain, add up its legs. For example, coffee grown in BR, roasted in IT and drunk in CA = row `BR cultivation -> IT processing` + row `IT processing -> CA consumption`.

**Product classes** set how much time is worth relative to money, which changes mode choice (e.g. sea vs air vs road):

| Urgency | Means | Examples |
|---|---|---|
| `slow_*` | does not spoil | grains, coffee, cocoa, nuts, dried goods, drinks |
| `medium_*` | keeps weeks | fruit, most vegetables, meat, dairy, frozen goods |
| `fast_*` | keeps days | cut flowers, fresh fish, lettuce, stone fruit |

Each urgency comes as `_ambient` or `_refrigerated`; refrigerated adds a surcharge to the money cost of every mode.

**Columns**

| Column | Content |
|---|---|
| `origin_iso2/_iso3`, `destination_iso2/_iso3`, `*_role`, `product_class` | the key (country names are not included: join on ISO code) |
| `journey_mode_sequence` | modes in travel order, e.g. `road,sea,road` |
| `journey_road_km`, `_rail_km`, `_sea_km`, `_air_km`, `_waterway_km`, `_ferry_km` | km per mode (Ro-Ro ferry: the truck rides on the ship) |
| `journey_transfer_km` | near-zero artefact of hub connections; may be ignored |
| `journey_total_km` | sum of the above |
| `journey_total_cost_eur_per_tonne` | the *generalized* cost the route was chosen on: money plus value of time. **Not a freight rate.** |
| `journey_undecidable_reason` | empty when a route exists (true for every row in this version) |
| `distance_source` | `network` (routed), `within_raster` or `within_disk_fallback` (same-country legs, see section 2) |

**For LCA:** emissions per tonne = the sum over modes of `km_mode x EF_mode`, with emission factors per tonne-km of your choice (none are included). Same-country rows are road only.

**Pitfalls.** Namibia's code `NA` is read as missing by many tools: in pandas use `keep_default_na=False`, in R `na = ""`. The file has more rows than Excel can open (1,048,576): filter it first, e.g. one class at a time with Excel Power Query or with:

```python
import pandas as pd
df = pd.read_csv("{{csv_name}}", keep_default_na=False, na_values=[""])
leg = df.query("origin_iso2=='BR' and origin_role=='cultivation' and destination_iso2=='IT' "
               "and destination_role=='processing' and product_class=='slow_ambient'")
```

\newpage

## 2. Method in short

**One graph, one search.** Road and rail (OpenStreetMap, via the `scgraph` package), sea lanes, the 34 main inland waterways (HydroRIVERS), Ro-Ro ferry links and air (hub and spoke) are merged into one graph. Modes are connected only at real ports (NGA World Port Index, UN/LOCODE inland ports) and airports (OurAirports). The journey is the cheapest path in that graph. Mode and port choice therefore *emerge* from one search rather than being set by hand.

**Generalized cost.** Each edge costs `km x (money per tonne-km x refrigeration surcharge + value of time / speed)`, plus a time cost at every hub where the mode changes. Value of time rises from slow to fast goods. Realism rules: a truck rests after a day's driving, every flight has a fixed cost, there is no Arctic shipping route, and small ports cannot be picked arbitrarily. Every number with its source and plausible range: `data/params/cost_parameters.csv` and `docs/explanation/generalized-cost.md` in the repository.

**Role points.** Production, processing and consumption rarely sit at a country's centroid. Per country and role, 3,000 grid cells (0.05 deg) are drawn in proportion to the role's weight (table in section 1), and the *weighted medoid* among them is the representative point. Countries with fewer than 5 weighted cells use the centroid. Points enter the network at the nearest main road.

**Same-country legs** (`within_*`) are not routed. They use the mean great-circle distance between a random unit of each role (independent weighted draws), x 1.25 road circuity (calibrated on the road graph), then a soft cap: `d = x / (1 + (x/500)^4)^(1/4)`. This leaves short legs unchanged (Belgium ~110 km) and brings large countries (US, Russia, Brazil) to ~500 km. When a role has too few cells, a disk formula on land area is used instead (`within_disk_fallback`).

**Validation.** The predicted arrival mode matches the dominant mode in Eurostat Comext imports for 89.9% of tonnes on 469 EU lanes (87.5% on held-out lanes). Km per mode were also compared with the default distances of PEFCR Feed and FeedPrint (760 lanes): on sea-only lanes about 80% of the reference km is on the same mode in the model; mixed-mode references follow a mode mix that no single route reproduces (`docs/explanation/validation.md`).

**Main limitations.**

- There is one route per pair and class, not a mix of modes.
- One point per country and role, so large countries are coarse.
- Same-country legs are averages and are capped, not routed.
- The processing proxy follows population.
- Fast goods fly more often than observed.
- Some fixed links (Øresund, Channel Tunnel) are missing from the road data, so the model takes the ferry there.

Full list: `docs/explanation/limitations.md`.

**More.** Code, documentation, decision log and the steps to reproduce this version: <https://github.com/alexandergeorgpeeters/turnip/tree/v{{version}}>. Provenance (commit `{{commit}}`, parameter and network fingerprints, file hashes) is in `MANIFEST.json`.

**Cite as:** Peeters, A., & Van linden, V. ({{year}}). *TURNIP: multi-modal transport distances between 246 countries, by supply-chain role* (v{{version}}) [Data set]. Zenodo. {{doi}}

**Funding.** Funded by the European Union under grant agreement No 101182220 (FOODTURE). Views and opinions expressed are those of the authors only and do not necessarily reflect those of the European Union, which cannot be held responsible for them.

**Data sources and attribution.** Contains information from OpenStreetMap, © OpenStreetMap contributors, available under the Open Database Licence (ODbL). Other sources: searoute/marnet sea lanes; NGA World Port Index; UN/LOCODE (UNECE); OurAirports; HydroRIVERS v1.0 (Lehner & Grill 2013); CROPGRIDS v1.08 (Tang et al. 2024, CC BY 4.0); GHS-POP R2023A and GHS-BUILT-S R2025A (European Commission, Joint Research Centre); Natural Earth; Golden Inland Waterways (Wang et al. 2020); Eurostat Comext (validation only).
