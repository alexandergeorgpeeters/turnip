# Data licences and what may be redistributed

> **What this is:** the licence of the code and results, and for every third-party input what we found about reuse and what that means for git and for a release.
> **Read this when:** you add an input, publish a release, or make the repository public.

Reference distances (PEFCR Feed, FeedPrint, AFP7), their workbook and the derived `reference_last_report.csv` are gitignored as a whole: the AFP7 licence could not be found, so none of it is redistributed. `validate_reference.py` needs them locally (`scripts/build_reference_distances.py`).

Rule used: where a licence or redistribution term could not be confirmed, the file is gitignored and stays out of the public release.

## Our own licences

| What | Licence | Obligation on reusers |
|---|---|---|
| Code, docs (`LICENSE`) | EUPL-1.2 | keep notices and attribution; a redistributed modified version stays under EUPL or a compatible licence |
| Result files of a release | CC BY 4.0 | credit the source; the citation request is in `CITATION.cff` and the README |

The km in the result files are a *Produced Work* of OpenStreetMap-derived networks (ODbL section 4.3): it may carry its own licence (CC BY 4.0 here), but must show the notice "Contains information from OpenStreetMap, © OpenStreetMap contributors, available under the ODbL". The dataset README (`release/README.md`) and the Zenodo description carry it. The networks themselves (the graph cache) are a Derivative Database and stay private.

## Third-party inputs

| Input | What we found | In git | In the public release |
|---|---|---|---|
| NGA World Port Index (via the tayljordan mirror) | US government work, MIT-licensed mirror | no (downloaded) | yes, `inputs_v*.zip` |
| OurAirports | public domain | no | yes |
| UN/LOCODE (datasets/un-locode) | PDDL | no | yes |
| `scgraph` road, rail, sea networks | `scgraph` MIT; networks derived from OpenStreetMap (ODbL, share-alike, attribution) and searoute | no | no: only inside the graph cache |
| HydroRIVERS v1.0 and the derived `hydrorivers_navigable_*.geojson` | free for non-commercial and commercial use; redistribution terms are only in the HydroSHEDS licence agreement (the technical documentation refers to it), **not confirmed** | no (gitignored) | no |
| `combined_graph_cache.pkl` | built from OpenStreetMap-derived networks and HydroRIVERS | no | no, `private/` only |
| CROPGRIDS v1.08 | CC BY 4.0 | rasters no; derived `country_role_points.csv` yes | results derived, credited in the README |
| GHS-POP R2023A, EMC/GHS-BUILT-S R2025A | European Commission JRC, reuse with source acknowledgement | derived points only | credited |
| Natural Earth 1:10m map units | public domain | `webapp/static/data/countries.json` derived | yes |
| Comext (Eurostat) | reuse allowed with source acknowledgement | `data/validation/observed_lanes.csv`, query XMLs | yes, credited |
| PEFCR Feed distances | European Commission document | not in git (`reference_distances.csv` is gitignored) | no |
| FeedPrint distances (Wageningen) | the 2013 report permits reproduction with credit; the workbook is not covered | not in git | no |
| AFP7 distances | licence not found | not in git | no |
| FeedPrint methodology PDF and workbook, PEFCR Feed PDF, Golden Inland Waterways paper and supplement, Comext zip exports | third-party documents, no redistribution licence found | no (gitignored) | no |
| Golden Inland Waterways list (`navigable_rivers.csv`) | our own list of anchor points taken from a published table (Wang et al. 2020) | yes | cite the paper |
| Ferry routes (`ferry_routes.csv`) | our own curation of operator route facts | yes | yes |

## Open

- HydroSHEDS: kept private by decision (the redistribution terms are in the licence agreement on hydrosheds.org, not in the technical documentation). The graph cache therefore stays in `private/` as well.
- Files committed before they were gitignored remain in history; what the sweep found is in [releasing](../guides/releasing.md).
