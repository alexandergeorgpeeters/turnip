# Validation against observed trade

> **What this is:** how the model's modal choice is scored against real EU import statistics (Eurostat Comext), what the score does and does not mean, and how to rerun it after a cost-model change.
> **Read this when:** you change a cost parameter, the product classes or the graph, or you doubt a route and want evidence rather than judgment. The decision behind it is [0019](../decisions/0019-validation-against-comext.md).

## What is compared

The model returns one journey per pair. Comext ("Extra-EU trade by mode of transport", dataset DS-059334) gives, for each declaring EU member state, partner country and HS product, the tonnes that arrived by sea, rail, road, air and inland waterway. The pipeline reduces both to a **lane**: (partner, declaring state, product class).

- **Observed:** tonnes per mode on the lane, and its dominant mode. HS products map to classes through `data/validation/hs_to_class.csv`, one judgment and one rationale per row. The class is an **urgency** (how fast the cargo has to arrive, which here only sets the value of time) times a temperature. Since 2026-10-08 urgency is defined by how long the cargo keeps, with the old ids kept until a rename to slow / medium / fast:

| Urgency | Old id | Keeps | Examples |
|---|---|---|---|
| slow | `slow_ambient` | does not spoil | grain, oilseeds, sugar, oils, feed; coffee, cocoa, nuts, dried and preserved goods, drinks, potatoes, onions |
| medium | `medium_refrigerated` | weeks | bananas, citrus, apples, kiwi, blueberries, tomatoes, cabbage, carrots, eggs, bulbs, plants, chilled and frozen meat, fish, dairy |
| fast | `fast_refrigerated` | days, air plausible | cut flowers and foliage, fresh fish, lettuce, fresh peas and beans, soft stone fruit |

`medium_ambient` is now empty in trade: everything that does not spoil is slow. Frozen goods share HS codes with chilled ones and stay medium.
- **Predicted:** the mode the model *arrives* by (`validation.arrival_mode`): air if a flight is the longest leg, sea if any sea leg, otherwise the longest land mode. This is a proxy for "mode at arrival in the declaring state"; the exact version would intersect the route geometry with country borders. **Ro-Ro ferries:** Comext has no ferry code and records a lorry on a ferry as road or as sea depending on the lane (accompanied vehicle or unaccompanied trailer: Great Britain to Ireland normal goods 51% sea and 49% road, to the Netherlands 62% sea, to France 69% road). A route whose ferry is at least a quarter of its km (`FERRY_LANE_MIN_SHARE`), with no sea or air leg and road as its longest land mode, is therefore predicted as `ferry` and agrees with an observed dominant road *or* sea; a small ferry hop at the end of a long truck run (Algiers-Marseille after 5,000 km of Sahara road) stays `road`, so it is not credited with Comext's deep-sea share. `last_report.csv` and `history.csv` also carry the strict score (`agree_strict_tonnes_%`, `strict:` columns: a ferry counted as road), and `pred_ferry_%` is the tonnage predicted as `ferry` (in neither the road nor the sea share).
- **Score:** the share of tonnes on lanes where the predicted mode is the observed dominant mode ("agreement"), and the predicted against the observed share of tonnes per mode. Observed shares use each lane's real split, so a bias the hard choice hides (the model sends everything by sea where 80% goes by sea) is visible.

## Pitfalls that shape the design

- **Comext mode is the mode at arrival in the declaring state, not at the EU border.** Grain from the far-sea partners (US, Brazil, Argentina, India and similar) is 99% sea into coastal states and 53% rail into landlocked ones (AT, CZ, HU, SK, LU), because it arrives by sea elsewhere and is cleared inland; bananas from Ecuador are 79% road into Belgium. Coastal states that receive directly (ES, IT, NL, PT, IE, GR) are the cleaner reference; do not read a landlocked lane as a routing error.
- **A single route cannot be right on a 50/50 lane.** Agreement is capped by how mixed real flows are (Ukraine's grain moved 60% sea and 29% rail in 2022, 91% and 7% in 2024). Years default to 2024-25 for that reason (`observed.DEFAULT_YEARS`).
- **The class table matters as much as the parameters.** Scoring bananas as `fast_ambient` gave 7% agreement for fruit; as `medium_refrigerated`, 79%. Review `hs_to_class.csv` before blaming a cost parameter.
- **Declaring state is not consumption** (the Rotterdam effect), and Serbia is `XS` in Comext (`data/validation/partner_map.csv`). Pandas reads Namibia's code `NA` as missing unless told not to; `observed.read_comext_zip` does.

## Running it

```
python scripts/make_comext_query.py            # writes the Easy Comext batch query XML (import it in Easy Comext, download the zip)
python scripts/validate_model.py               # committed CSV as prediction (seconds); appends to data/validation/history.csv
python scripts/validate_model.py --predictions live --top 40 --label "sea hold 24" --edit transfer_hours.sea_port=24
python scripts/validate_sweep.py --grid transfer_hours.sea_port=24,48,96 --grid speed_kmh.sea=26,32,38
python scripts/validate_model.py --predictions live --top 40 --params data/params/candidate_a.csv --label "candidate A"
```

`--predictions csv` reads `data/output/transport_distances_by_class.csv`: instant, but exactly as stale as that file (centroid legs, and it predates the point snap, connector caps and river whitelist). `--predictions live` routes each lane on the real graph through `route_service` (partner cultivation point to declaring-state consumption point) under the registry's parameters (`data/params/cost_parameters.csv`), a `--params` file (a CSV of the keys it changes, e.g. the two candidates in `data/params/`) and any `--edit` on top; about a minute per few hundred lanes after a graph load of under a minute. The sweep prices the graph per setting with the fast engine, so a grid is minutes, not hours; it scores calibration and holdout lanes separately (a hash of the partner, stratified by size, `observed.assign_split`), so a parameter picked on one is tested on partners it did not see.

Outputs, all under `data/validation/`: `observed_lanes.csv` (the evaluation lanes; committed so the score is reproducible without the zip), `history.csv` (one row per run: git state, parameter fingerprint, agreement per class and split, corridor pass count), `last_report.csv`, `sweep_<label>.csv`, and the curated `corridors.csv` (hand-written expectations such as "Belgium to China must not use more than 5,000 km of rail", checked on the CSV predictions).

## First result (2026-09-25, committed CSV, stale model, 2024-25)

Agreement by tonnes (the first class table, with the urgencies then called bulk, normal and fresh): bulk ambient 82%, normal ambient 70%, normal refrigerated 80%, fresh refrigerated 34%; all classes 78% (calibration 75%, holdout 82%). Corridors: 7 of 17 pass. What it points at, in tonnes:
- **Fresh classes routed by air.** The model sends 72% of fresh-refrigerated tonnes by air; 6.5% is observed by air (flowers, some berries). Fresh value of time is too high even for perishables; most fresh vegetables and fish travel by road or sea.
- **Rail and river beat sea overland.** Ukraine to NL/BE/FR (grain, observed 86-98% sea) and China to NL (observed 87% sea, about 3% rail EU-wide) go by river and rail in the model; predicted rail share 11% against 4.5% observed. Time cost dominates the price: per km rail costs 0.118 EUR/t against 0.100 for sea at normal value of time, and sea adds two 96 h port holds.
- **No ferry / Ro-Ro (fixed by the model change, not yet re-scored).** Great Britain to Ireland is 63-93% road (trucks stay on the ferry) but the first baseline modelled it as sea. The ferry mode ([decision 0021](../decisions/0021-ro-ro-ferry-mode.md)) is now in the model. Scoring it first as road cost normal ambient 14 points (69.6% to 55.7%) because GB to IE, NL and ES are recorded mostly as sea; the ferry-aware rule above credits a ferry route with road or sea. Every `history.csv` row written before the ferry-aware rule (the baseline and the two 2026-09-28 runs) uses the strict rule (a ferry counted as road), so compare it with the `strict:` columns of a new row, not with its headline numbers.
- **What it gets right:** sea-dominated bulk from the Americas, Australia and West Africa, which is most of the tonnage.

## Reference distances (km per mode, 2026-10-07)

A second score compares the model's **km per mode** with the default transport distances of PEFCR Feed, FeedPrint and Agri-footprint 7 (`data/validation/reference_distances.csv`, from the workbook in `data/validation/Feedprint/`; both gitignored, third-party sources without a redistribution licence, rebuild with `scripts/build_reference_distances.py`; decision [0022](../decisions/0022-reference-distance-comparator.md)). Run `python scripts/validate_reference.py` (about a minute after the graph load). Every row is routed live, cultivation point to consumption point, class `slow_ambient`.

- **Rows are three different numbers.** Domestic rows are an average internal distance; sea-only rows are *port to port* sea km (so the comparable reference is domestic(origin) + row + domestic(destination), PEFCR's own construction); the land and sea-mix rows are a midpoint distance times a Eurostat mode mix, which no single route reproduces (`single_mode_floor`).
- **Error of a lane** = reference km the model puts on another mode / reference km (air counts fully as error; a ferry counts as sea ship). It is split into **mode choice** (the main mode differs; a cost parameter can change it) and **geometry** (same main mode, other km; network, port choice or convention, no cost parameter fixes it). The headline is the unweighted mean over (source, row kind) cells with at least 10 lanes.
- Calibration/holdout split by origin, like the Comext lanes. Every run appends `ref:` columns to `history.csv`; the lane table is `data/validation/reference_last_report.csv`.

**Baseline (default parameters, fingerprint `aed0372bbb`, 760 lanes):** headline error 0.80 (mode choice 0.41, geometry 0.39, single-route floor 0.38); holdout 0.77 (0.26 / 0.51). By row kind:

| Row kind | Lanes | Error | Mode choice | Geometry | Reading |
|---|---|---|---|---|---|
| sea_only (PEFCR / FeedPrint) | 112 / 358 | 0.36 / 0.25 | 0.14 / 0.06 | 0.22 / 0.19 | the clean test; the model sails where the reference sails, median model sea km is 0.98-1.01 of the reference port-to-port km |
| sea_mix, land_mix, land_single | 227 | 0.8-1.0 | 0.4-0.8 | 0.1-0.6 | mostly convention: a truck-only reference (RS -> DE, FR -> HU) against a model that takes rail and river |
| domestic | 56 | 0.9-1.2 | 0.0-0.4 | 0.9 | the model's point-to-point distance against an average, not comparable one to one |

Candidates A and B of `history.csv`, tuned on Comext, score worse here (headline 0.84 and 0.86; mode choice 0.44 and 0.48): the tension the optimisation has to resolve with Comext as guardrail.

## Searching the parameters (`scripts/optimize_params.py`)

The search space is the registry's researched `low`/`high` per key; `money_per_tkm.road` is the numeraire (scaling every rate and value of time together changes no route) and the speeds stay at their sourced values unless `--free-speeds`. The references only see bulk goods, so there are two blocks: `bulk` (rail, sea, waterway and ferry rates, bulk value of time, hub holds, the road rule) minimises the reference mode-choice error of the calibration lanes with Comext `slow_ambient` agreement as a guardrail (it may lose one point), and `nonbulk` (normal and fresh value of time, reefer surcharges, air) maximises Comext agreement of the other classes with the bulk block fixed (`--params data/params/candidate_<label>.csv`). A set must also keep the strict orderings of `data/params/ordering_constraints.csv` (sea < waterway < rail < road < air, bulk < normal < fresh value of time, ...).

1. `--stage screen`: each parameter at its low and high end, others at their value. Parameters that move no score by more than a small epsilon are *inert* and frozen at their researched best in the search.
2. `--stage search`: a Sobol sample of the remaining parameters (log scale for ranges wider than a factor 4), then coordinate refinement of the best few. The objective is piecewise constant (routes flip), so there are no gradients. Every evaluation is appended to `data/validation/optimization_<label>.csv` and a restarted run skips what it already has.
3. `--stage choose`: among the sets within one standard error of the best loss (the baseline's), the one closest to the researched best values; writes `data/params/candidate_<label>.csv` and lists the parameters on a bound and the flat directions (parameters the data could not pin down). A parameter on a bound is a finding, not a result.

Cycle 2 (after the class redefinition, [0023](../decisions/0023-urgency-classes-by-shelf-life.md)) added to the search:
- **Scores** (`validation.score_lanes`): `agree_eur_%` (agreement weighted by the lane's EUR), `air_observed`, `air_hits` and `false_air`. The EUR weight matters for the fast class, where a few lanes carry most of the value; `validate_sweep.py` reports them per class, and `--dump-lanes` writes every lane's observed and predicted mode.
- **Bulk block guardrails:** Comext agreement on the calibration lanes *and* on the *anchor partners* (those carrying the top 50% of slow tonnes, `--anchor-partners` to override; Ukraine is in the Comext holdout and would otherwise never be seen), each allowed to lose one point; a floor of 3% predicted rail on the calibration tonnes; `cx_corr_UA_NL/BE/FR` logged as 1 when routed by sea (not a guardrail).
- **Nonbulk block:** the loss is the mean EUR-weighted calibration agreement over the classes; a set that misses more observed-air lanes than the baseline is rejected (`cx_air_missed`; all observed air lanes are routed whatever their rank). `--range key=low,high[,best]` narrows a search range without touching the registry.

Outcome and the adopted values: [0024](../decisions/0024-cycle2-parameter-adoption.md). Two lessons: a search can only confirm what the lanes can see (the fast class has 44 lanes, so most nonbulk parameters came out flat and the choice fell back to the researched values), and the reference distances and Comext disagree on the bulk value of time.

The log is not `history.csv`; score the chosen file with `validate_reference.py --params` and `validate_model.py --predictions live --params` to record it there.

## What this does not validate

Costs and transit times (only modes), the model's km, routes outside Europe-bound trade, and anything the Comext product groups do not cover (about 12% of EU import tonnage is in the selected groups). US Census data (vessel vs air, port of unlading) would add a held-out region; freight indices would check the money side. The single-route model cannot reproduce splits; a logit on cost differences would (open item in the roadmap).

## Links

`src/transport/observed.py`, `src/transport/validation.py`, `scripts/make_comext_query.py`, `scripts/validate_model.py`, `scripts/validate_sweep.py`, `src/transport/reference.py`, `scripts/validate_reference.py`, `scripts/build_reference_distances.py`, [../decisions/0022-reference-distance-comparator.md](../decisions/0022-reference-distance-comparator.md), [../decisions/0019-validation-against-comext.md](../decisions/0019-validation-against-comext.md), [generalized-cost.md](generalized-cost.md), [limitations.md](limitations.md).
