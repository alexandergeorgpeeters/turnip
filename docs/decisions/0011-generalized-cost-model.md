# 0011 - Generalized cost model replaces flat cost factors

- **Status:** accepted (supersedes [0015](0015-flat-cost-factor-product-classes.md))
- **Area:** cost model

## Context
The earlier per-mode cost factors were unitless, hand-tuned "prefer this mode" ratios (see [0015](0015-flat-cost-factor-product-classes.md)). They could not express that fresh cargo pays for speed and bulk cargo does not, or that every mode change costs time.

## Decision
`edge_cost = km x [money_per_km(mode) x reefer_multiplier(mode, temperature) + VOT(urgency) / speed(mode)]`, plus a one-time `transfer_time(hub_type) x VOT(urgency)` fee at every mode-change hub (18 h at any hub, 96 h at a real seaport). Cargo varies along three independent axes - mode (already per-edge), urgency (bulk / normal / fresh), temperature (ambient / refrigerated) - giving six peer classes in `config.PRODUCT_CLASSES`; no class is a privileged "default" file. Parameters, sources and justification: [../explanation/generalized-cost.md](../explanation/generalized-cost.md).

Same-mode edge scaling needed zero structural change: `scale_combined_graph` / `_edge_modes_and_km`'s multiply-then-divide-back-out mechanic generalizes; only the *values* in `cost_factors[mode]` changed meaning, from a guessed ratio to a formula-derived EUR/km figure.

## The one genuinely new problem: pricing the transfer fee once per hub
Verified against the real cached graph (Rotterdam, IJmuiden): road/rail/waterway's merge-created "connector" nodes form a **star**, not a chain - every later merge's connector snaps directly onto road's (the first-merged, tie-break-winning) connector, never onto another later connector. So a road<->sea crossing traverses 0 zero-weight connector-to-connector hops, a road/sea<->{rail,waterway,air} crossing 1, and a {rail,waterway,air}<->{rail,waterway,air} crossing 2 - yet every crossing always consumes exactly **two** approach edges. Resolution: put **half** the transfer fee on every approach edge and leave connector-to-connector edges untouched; the fee collected per crossing is then hop-count-independent by construction (`journey._compute_hub_type_ranges`, `scale_combined_graph`, test `test_hub_crossing_collects_exactly_one_transfer_cost_regardless_of_hop_count`).

`hub_type` (sea port vs any other hub) is **location-based**, not mode-pair-based: any hub physically at a real seaport pays the 96 h rate whichever two modes transfer there. This is the only version that can be baked into static edge weights, so the router can actually route around expensive port transfers; a mode-pair-precise version would be more physical but could not influence routing at all under `scgraph`'s no-per-query-weight-hook constraint.

## Consequences
- New output field `total_cost_eur_per_tonne` (named "per tonne" because money_per_km and VOT are per tonne and the pipeline has no shipment-weight axis).
- Self-distance / within-country cost (`postprocess.compute_self_cost`) is an extrapolation beyond the methodology: the road per-km generalized cost, no transfer fee (with the rest-time rule of [0012](0012-road-rest-time.md)).
- Calibration is a judgment: the fresh VOT (50 EUR/tonne-hour) is the most judgment-heavy number; see [../explanation/generalized-cost.md](../explanation/generalized-cost.md) section 4 for the open items.
- Follow-up parameters: [0012](0012-road-rest-time.md) (road rest time), [0013](0013-air-per-flight-cost.md) (air per-flight cost).

## Links
`config.py`, `journey.py`, `tests/test_config.py`, `tests/test_journey.py`, `scripts/spike_product_class_check.py`.
