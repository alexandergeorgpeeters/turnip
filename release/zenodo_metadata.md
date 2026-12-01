# Zenodo deposit: what to fill in

Paste from here into the Zenodo upload form (zenodo.org -> New upload). Steps: [docs/guides/releasing.md](../docs/guides/releasing.md), "Publish on Zenodo".

| Field | Value |
|---|---|
| Resource type | Dataset |
| Title | TURNIP: multi-modal transport distances between 246 countries, by supply-chain role |
| Version | 1.1.0 |
| DOI | v1.1.0: 10.5281/zenodo.24717011; all versions (concept): 10.5281/zenodo.24717010. Next version: "New version" on this record |
| Publication date | the day you publish |
| Creators | Peeters, Alexander. ORCID: 0009-0005-3571-8682. Van linden, Veerle. ORCID: 0000-0002-2264-550X. Affiliation (both): Flanders Research Institute for Agriculture, Fisheries and Food (ILVO) |
| Licence | Creative Commons Attribution 4.0 International (CC-BY-4.0) |
| Keywords | TURNIP; transport; freight; life cycle assessment; food; multi-modal; supply chain; generalized cost; country pairs |
| Languages | English |
| Related works | *Is supplemented by*: `https://github.com/alexandergeorgpeeters/turnip/tree/v1.1.0` (resource type Software). Also add the software DOI here if the GitHub-Zenodo integration is turned on. |
| Funding | European Commission (European Union), award number 101182220, project FOODTURE (https://cordis.europa.eu/project/id/101182220) |
| Files | `transport_distances_by_role_v1.1.0.csv.gz`, `README_v1.1.0.pdf`, `README_v1.1.0.md`, `MANIFEST.json` |

**DOI:** under "Digital Object Identifier", choose "No" (you need one) and click **Get a DOI now!** before uploading. Then rebuild the release with `--doi 10.5281/zenodo.<n>` so the README carries the DOI.

## Description (paste into the description field)

Computed with TURNIP (Transport Using Rasters, Networks & Intermodal Pathfinding). One realistic freight journey for every ordered pair of 246 countries, from the location of one supply-chain role to another. Each journey gives the km travelled by road, rail, sea, inland waterway, Ro-Ro ferry and air. The dataset is made for transport emissions in food life-cycle assessment: multiply the km per mode by emission factors per tonne-km of your choice.

Roles are cultivation (harvested area, CROPGRIDS), processing (non-residential built-up surface, GHS-BUILT-S) and consumption (population, GHS-POP), each represented by one raster-derived point per country. Role pairs are cultivation -> processing, processing -> cultivation, processing -> consumption, cultivation -> consumption and processing -> processing. Same-country legs are included. Each journey is computed for six product classes (slow / medium / fast urgency x ambient / refrigerated), because time-sensitive goods choose other modes.

The route is the cheapest path through one graph that combines OpenStreetMap road and rail, sea lanes, the 34 main inland waterways, ferry links and air, connected at real ports and airports. Cost is a generalized cost: money plus value of time. Agreement with the dominant mode of EU imports (Eurostat Comext) is 89.9% of tonnes (87.5% on held-out lanes).

The file has 1,815,480 rows (gzip CSV). See README_v1.1.0.pdf for the columns, pitfalls and a two-page method summary. Code and full documentation: https://github.com/alexandergeorgpeeters/turnip

Contains information from OpenStreetMap, © OpenStreetMap contributors, available under the ODbL.
