# 0023 - Urgency classes by how long the cargo keeps

- **Status:** accepted
- **Area:** validation, cost model

## Context
The Comext scoring maps each HS group to a product class (`data/validation/hs_to_class.csv`). The first cycle of parameter fitting ran on a class table in which `fast_refrigerated` was mostly trucked tomatoes, vegetables and salmon. The fit lowered the fresh value of time from 50 to 10.8 to make those road lanes agree, and in doing so removed air for the goods that really fly (cut flowers: 92% air in Comext). Air parameters were inert in the screening because Comext tonnes cannot see them.

## Decision
Urgency means **how long the cargo keeps**, applied to the 72 HS rows (33 changed):
- slow (id `slow_ambient`): does not spoil - commodity bulk, coffee, cocoa, nuts, dried and preserved goods, drinks, potatoes, onions;
- medium (id `medium_refrigerated`): keeps weeks - fruit, tomatoes, cucumbers, cabbage, carrots, other vegetables, eggs, bulbs, plants, chilled and frozen meat, fish, dairy;
- fast (id `fast_refrigerated`): keeps days, air is plausible - cut flowers and foliage, fish 0301/0302, lettuce, fresh peas and beans, stone fruit.

`medium_ambient` is empty. Frozen stays medium (same HS codes as chilled). The urgencies were renamed bulk/normal/fresh -> slow/medium/fast in [0025](0025-urgency-rename.md); before that the ids were `bulk_ambient`, `normal_refrigerated` and `fresh_refrigerated`.

The lanes shrink from 747 to 469; the fast class is small (44 lanes, 3.6 Mt), so its tonne-weighted score is noisy. Scoring therefore adds an EUR-weighted agreement and air counts (observed-air lanes hit, false air) next to the tonne score (`validation.score_lanes`).

## Alternatives rejected
- **Keep the old classes and constrain the fast VOT by hand:** hides that the class, not the number, was wrong.
- **Split fast further by product:** 44 lanes cannot support it.

## Consequences
Old fits (`cycle1*`) are stale and kept only as history. Scores in `history.csv` before 2026-10-09 are on the old class table and are not comparable.

## Links
[validation](../explanation/validation.md), [0019](0019-validation-against-comext.md), [0024](0024-cycle2-parameter-adoption.md)
