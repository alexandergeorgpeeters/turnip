# 0025 - Urgencies renamed slow / medium / fast

- **Status:** accepted
- **Area:** cost model, validation, webapp

## Context
Urgency was called bulk / normal / fresh. After [0023](0023-urgency-classes-by-shelf-life.md) it means how long the cargo keeps, which "bulk" (a cargo type) and "fresh" (a quality) no longer say; `bulk` also collided with the optimiser's `bulk` block and with bulk carriers.

## Decision
Urgencies are **slow** (does not spoil), **medium** (keeps weeks) and **fast** (keeps days). Temperature stays ambient / refrigerated, so the six classes are `slow_ambient`, `slow_refrigerated`, `medium_ambient`, `medium_refrigerated`, `fast_ambient`, `fast_refrigerated`.

Renamed everywhere the old names acted as identifiers: `cost_model.URGENCIES`; registry and constraint keys `vot_eur_per_tonne_hour.slow|medium|fast`; class ids in `config`, `journey`, `postprocess`, the validation data (`hs_to_class.csv`, `corridors.csv`, `observed_lanes.csv`, reports, `history.csv` headers, optimisation and sweep logs), scripts, the webapp (labels in `webapp/schema.py`, default classes in `app.js`), tests and the living docs. Not renamed: the optimiser's `--block bulk | nonbulk` (it names the part of the search the reference distances can see, not a class), `scripts/make_comext_query.py` (an old query helper with its own group names), figures under `docs/figures` (regenerate them), and decision records 0001-0022, which keep the names they were written with.

## Consequences
- **The parameter fingerprint changes** because it hashes the key names: default `845d4e82f4` -> `2cb72ba7c5` (same numbers). `history.csv` rows keep the fingerprints they were written with; `tests/test_config.py` recomputes the candidate A and B fingerprints under the old names to prove they still reproduce.
- **Checkpoints and outputs under the old names are stale twice over** (cost numbers from [0024](0024-cycle2-parameter-adoption.md), names from this record): `data/raw/journeys_pairs_<old class>.jsonl` and the files in `data/output` are not read by the new code. Delete or move them and regenerate.
- A parameter CSV or script using `vot_eur_per_tonne_hour.bulk|normal|fresh` or the old class ids now fails with an unknown-key error.

## Links
[0023](0023-urgency-classes-by-shelf-life.md), [0024](0024-cycle2-parameter-adoption.md), [parameters](../reference/parameters.md)
