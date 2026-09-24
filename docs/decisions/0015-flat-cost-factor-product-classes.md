# 0015 - Flat cost-factor product classes (general / bulk / fresh / refrigerated)

- **Status:** superseded by [0011](0011-generalized-cost-model.md)
- **Area:** cost model (historical)

## Context
Every distance was computed with one global cost-factor set regardless of what is shipped, although bulk grain essentially never flies, fresh produce often does, and frozen goods tolerate weeks at sea.

## What existed (no longer in the code)
`config.PRODUCT_CLASSES` held four flat multiplier bundles - `general`, `bulk`, `fresh`, `refrigerated` - with `SEA_COST_FACTOR = 0.25` (sea 4x cheaper per km than road) and `AIR_COST_FACTOR`. One weighted graph per class, later built from the shared real-km graph ([0001](0001-shared-real-km-graph-cache.md)). Scoped to centroid legs only. `refrigerated` was deliberately not a uniform scale-up of `general` (a uniform multiply gives identical routes); a test guarded that invariant (now `tests/test_config.py::test_reefer_surcharge_changes_mode_ratios`).

## Why it was replaced
The first real routing comparison surfaced a calibration problem: on long transoceanic pairs (Argentina -> China, New Zealand -> UK), `fresh`'s factors made sea expensive enough that the search found long, contorted rail/waterway-heavy detours cheaper than either sea or the intended air route (`AIR_COST_FACTOR` for `fresh`, 1.8, needed to come down relative to sea, 1.0); and the untuned sea factor added sea legs to 354 short pairs (see [0006](0006-hub-set-and-hub-and-spoke-air.md)). Rather than keep hand-tuning unitless ratios, the model was replaced by sourced, unit-bearing costs: [0011](0011-generalized-cost-model.md).
