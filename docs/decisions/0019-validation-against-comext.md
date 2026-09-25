# 0019 - Validate modal choice against Eurostat Comext

- **Status:** accepted (first baseline recorded; parameter changes it suggests are not made)
- **Area:** validation, cost model

## Context
The cost parameters are judgment calls and the open findings in the [ROADMAP](../../ROADMAP.md) (trucks beating sea, rail over 5,000 km, fresh goods by air) were argued from single routes. A one-off comparison against Comext (EU imports by mode of transport, 27 declaring states x 214 partners x 72 HS groups, 2021-25) showed both what the model gets right (sea-dominated bulk) and where it is off, so the comparison became a repeatable pipeline instead of a scratch analysis.

## Decision
- **Unit:** the lane (partner, declaring state, product class): observed tonnes per mode against the model's arrival mode. Score = tonne-weighted agreement of the dominant mode, plus predicted vs observed mode shares. Hard-argmin agreement is capped on mixed lanes; the shares expose bias.
- **Judgment lives in versioned tables**, not code: `data/validation/hs_to_class.csv` (HS group -> class with a rationale), `partner_map.csv`, `corridors.csv`.
- **Two prediction sources:** the committed CSV (free, stale) and live routing through `route_service`/`routing_engine` under any `CostParams` (about a minute per few hundred lanes), which makes parameter sweeps affordable. A stratified-by-size hash split of partners keeps a holdout that fitting never sees.
- **Every run appends to `data/validation/history.csv`** (git state, parameter fingerprint, scores) so a cost-model change shows as a score change.
- **The reference is Comext's mode at arrival in the declaring state**, not the EU border; the arrival-mode proxy from the mode sequence is v1, border-crossing from route geometry is the planned upgrade.
- **Bug found and fixed on the way:** `route_service.cost_breakdown` did not include connector-to-connector ("transfer") edges, which the graph prices at 1 EUR/t per km; a 6.7 km one on China to Netherlands made the breakdown check raise. It now reports `connector` and includes it in the total (the webapp shows the total; the UI does not draw the extra 6.7 EUR/t as its own part yet).

## Alternatives rejected
- **Spot-check a few corridors only:** kept as `corridors.csv`, but a handful of lanes cannot separate a parameter effect from a class-mapping or data artefact.
- **Compare at the EU aggregate:** hides gateway effects (Ukraine to Spain by sea, to Slovenia by rail).
- **Fit parameters immediately:** the modal-share signal identifies a few parameters (sea hold and speed, value of time by class), not all; fitting is left to the sweep, inside literature ranges, scored on the holdout.

## Consequences
- The first baseline (committed CSV, stale model): agreement 78% by tonnes (fresh refrigerated 34%), 7 of 17 corridors pass. It says the fresh value of time and the sea-side cost (speed, port hold) are the levers worth sweeping, and that a ferry mode is missing.
- The score describes the model in the CSV, which predates the snap, caps and whitelist; the live mode does not.
- Comext covers EU imports only; other regions need other sources (US Census).

## Links
`src/transport/observed.py`, `src/transport/validation.py`, `scripts/make_comext_query.py`, `scripts/validate_model.py`, `scripts/validate_sweep.py`, `tests/test_observed.py`, `tests/test_validation.py`, [../explanation/validation.md](../explanation/validation.md), [0011](0011-generalized-cost-model.md), [0018](0018-webapp-and-vectorised-engine.md).
