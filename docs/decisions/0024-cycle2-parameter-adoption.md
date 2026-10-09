# 0024 - Cycle 2 parameter adoption

- **Status:** accepted; known conflict with the reference distances, see below
- **Area:** cost model, validation

## Context
After the class redefinition ([0023](0023-urgency-classes-by-shelf-life.md)) the cost parameters were refitted in three steps: a fast-class value-of-time scan, a bulk block search (reference distances as objective, Comext calibration and anchor-partner agreement as guardrails, rail share floor 3%) and a nonbulk block search (EUR-weighted Comext agreement, no observed air lane may be lost). Method: [validation](../explanation/validation.md).

## Decision
Adopted in `data/params/cost_parameters.csv` (fingerprint `845d4e82f4`; `2cb72ba7c5` after the rename in [0025](0025-urgency-rename.md)), values rounded to what the data can tell apart:

| Key | Was | Now |
|---|---|---|
| `vot_eur_per_tonne_hour.fast` | 50 | 16 |
| `vot_eur_per_tonne_hour.slow` | 0.5 | 0.15 |
| `money_per_tkm.rail` / `waterway` / `ferry` | 0.035 / 0.022 / 0.055 | 0.033 / 0.029 / 0.05 |
| `transfer_hours.sea_port` / `hub` / `ferry_terminal` | 96 / 18 / 4 | 64 / 13 / 3 |
| `road_free_hours`, `road_long_haul_speed_factor` | 12, 0.5 | 11, 0.38 |
| `reefer_surcharge.road` / `sea` | 0.30 / 0.75 | 0.25 / 1.0 |

Unchanged: medium VOT 2.5, air rate 0.55, air fixed cost 400, sea rate 0.004, all speeds.

- **Fast VOT 16.** Scan on the fast class: from 50 down to 16 false-air lanes fall from 19 to 12 with all 8 observed air lanes kept; at 12 two flower lanes are lost, at 8 all. 14-20 is flat; air rate and fixed cost barely move the result (air rate 0.7 loses hits, 0.4 adds false air).
- **Medium VOT and air parameters stay at the registry.** The nonbulk search found 308 sets within noise and four flat directions; it confirmed the researched values and did not refine them. A medium VOT of 1.28 lost 3 points on the medium holdout.
- **Ferry terminal hold 3 h**, not the fitted 1.2 h. A Ro-Ro needs check-in (1-2.5 h) plus waiting for the sailing. Cost: fast-class agreement 79.5 -> 67.9 (44 lanes, 3.6 Mt); 2 h scores the same within noise.
- **Slow VOT 0.15** (the researched best; the search gave 0.40). It is the only lever that moves Ukraine -> NL/BE/FR (observed 86-98% sea) from rail to sea (about 130 vs 184 EUR/tonne); sea rate, port hold and rail rate alone do not. It costs reference mode-choice error: 0.45 at VOT 0.40 -> 0.57 (calibration lanes). This is a chosen trade, not a finding that 0.15 is right for the reference convention (truck-heavy).
- **Speeds untouched.** The screening froze inert speeds at their researched best; those were not adopted.

## Result (469 Comext lanes)
| | Before (registry) | Adopted |
|---|---|---|
| Overall agreement, tonnes | 85.9% | 90.2% |
| Holdout | 80.6% | 87.5% |
| Slow / medium / fast | 86.8 / 83.4 / 61.4 | 90.7 / 89.0 / 67.9 |
| Observed air lanes hit / false air | 8 of 9 / 19 | 8 of 9 / 15 |
| Reference mode-choice error (calibration lanes) | 0.435 | 0.565 |

## Still wrong
- Ukraine -> PL/HU (observed rail) goes by road; with slow VOT 0.15 Ukraine -> DE/SI/BG (observed rail/road) goes by sea over 3,000-4,300 km. Sea is now over-predicted for bulk (89% of tonnes vs 83%), road under-predicted (4% vs 10.5%).
- Fast goods: 29% of tonnes by air vs 12% observed, sea 0% vs 27%; 15 false-air lanes is the floor the parameters reach while keeping the 8 observed air lanes.
- One observed air lane (medium class) is missed by every set tried.
- Switzerland -> FR/AT/DE slow-class goods (observed road) goes by rail.

## Consequences
Every per-class checkpoint and committed output is stale (the cost fingerprint changed); regenerate them. `tests/test_config.py` locks the new fingerprint; the pre-adoption registry is kept as `data/params/legacy/cost_parameters_pre_cycle2.csv` so the candidate A and B fingerprints in `history.csv` stay reproducible.

## Links
[validation](../explanation/validation.md), [generalized-cost](../explanation/generalized-cost.md), [parameters](../reference/parameters.md), [0019](0019-validation-against-comext.md), [0022](0022-reference-distance-comparator.md), [0023](0023-urgency-classes-by-shelf-life.md)
