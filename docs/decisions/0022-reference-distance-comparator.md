# 0022 - Reference distance comparator

- **Status:** accepted
- **Area:** validation

## Context
Comext scores only the dominant arrival mode. The cost parameters also need a score on km per mode, and the feed LCA literature (PEFCR Feed Table 26, FeedPrint Appendix 1, Agri-footprint 7 market mixes) publishes default distances for 56 countries: `data/validation/Feedprint/Transport_distances_PEFCR+Feedprint+AFP7.xlsx`, 791 rows.

## Decision
`reference.py`, `scripts/build_reference_distances.py`, `scripts/validate_reference.py`. Per lane, error = reference km the model puts on another mode / reference km, split into mode choice (main mode differs) and geometry (same main mode).
- **Km per mode, not emissions.** The question is where the model puts the km; emission factors would hide mode errors under the heavy modes.
- **Port-to-port rows are completed.** The 506 sea-only rows are port to port; the model is door to door, so the reference is domestic(origin) + row + domestic(destination), PEFCR's construction (p. 126, steps 3-4). The raw sea km are kept for a separate ratio (model sea km / reference), which isolates network geometry from mode choice.
- **Mix rows have a floor.** Intra-EU rows are a midpoint distance times an average mode mix; one route cannot match it. `single_mode_floor` = 2 x (1 - largest mode share) is reported next to the error.
- **Equal weight per (source, row kind) cell** in the headline (cells under 10 lanes are shown, not counted), so 358 FeedPrint sea rows do not drown the 53 PEFCR mix rows.
- **Km come from the cost breakdown**, not the route segments, because the segments leave out the point-to-network approach km.
- **Codes.** `UK` -> GB, `UR` -> UY. `PA` is labelled Panama but every PA row is 1,200 km of truck plus Brazil's sea distance (PA -> NL 9,684 km = BR -> NL): landlocked Paraguay, so `PA` -> PY (a judgment from the numbers; the PEFCR PDF lists only the code). Niger's (`NE`) 29 sea-only rows repeat Nigeria's figures for a landlocked country: kept in the CSV with `exclude=copy_of_NG`, not scored. Two all-zero rows are excluded.
- **All products are feed materials**, so lanes are routed as `bulk_ambient`; the references say nothing about fresh VOT, reefer or air.

## Baseline (default parameters, 760 lanes)
Headline error 0.80 (mode choice 0.41, geometry 0.39, floor 0.38); sea-only rows 0.25-0.36 with mode choice 0.06-0.14; mix, truck-only and domestic rows 0.8-1.2 and mostly convention. Candidates A and B (tuned on Comext) score 0.84 and 0.86. Numbers: [validation](../explanation/validation.md).

## Alternatives rejected
- **Use only the sea-only rows:** drops the intra-EU lanes that carry the rail and river question. Kept, with the floor.
- **Compare sea km alone:** misses the inland legs, where the modal choice is.

## Consequences
Domestic rows compare a point-to-point distance with an average and are not a fair target; do not fit them. Optimising on this score must keep Comext as a guardrail (A and B lose on this score while winning on Comext).

## Links
[validation](../explanation/validation.md), `src/transport/reference.py`, `scripts/validate_reference.py`, [0019](0019-validation-against-comext.md)
