# Decision log

> **What this is:** one short record per significant decision - what we did, what we measured, what we rejected and why. Superseded records stay, marked, so old terms still resolve.
> **Read this when:** you wonder "why is it like this?" or are about to try something that may already have been tried (several speed-ups here were investigated and rejected with numbers).

Format: Context, Decision, Alternatives rejected, Consequences, Links. Status is `accepted`, `rejected` or `superseded by`. Add a new file (next number) instead of rewriting an old one; change an old file's status when it is superseded.

| # | Decision | Status | Area |
|---|---|---|---|
| [0001](0001-shared-real-km-graph-cache.md) | One shared real-km graph, cached to disk | accepted | performance |
| [0002](0002-per-origin-tree-and-eviction.md) | Per-origin tree, multiprocessing, tree eviction | accepted | performance |
| [0003](0003-graph-reduction-rejected.md) | `scgraph` graph reduction | rejected | performance |
| [0004](0004-contraction-hierarchies-and-tnr-rejected.md) | Contraction Hierarchies / TNR | rejected | performance |
| [0005](0005-origin-node-deduplication.md) | Origin-node deduplication | accepted | performance |
| [0006](0006-hub-set-and-hub-and-spoke-air.md) | Hub set: connect all countries; hub-and-spoke air | accepted | graph coverage |
| [0007](0007-raster-role-points.md) | Raster-based role points | accepted | role legs |
| [0008](0008-no-northern-sea-route.md) | No Northern Sea Route | accepted | graph realism |
| [0009](0009-minor-port-dedup.md) | Minor-port dedup near Major ports | accepted | graph realism |
| [0010](0010-inland-waterway-and-unlocode.md) | Inland waterway mode + UN/LOCODE inland ports | accepted | graph, modes |
| [0011](0011-generalized-cost-model.md) | Generalized cost model | accepted | cost model |
| [0012](0012-road-rest-time.md) | Road rest time (12 h, then half speed) | accepted | cost model |
| [0013](0013-air-per-flight-cost.md) | Air per-flight cost | accepted | cost model |
| [0014](0014-per-crop-cultivation.md) | Per-crop cultivation: architecture and scale design | accepted, not yet run | role legs, scale |
| [0015](0015-flat-cost-factor-product-classes.md) | Flat cost-factor product classes | superseded by 0011 | cost model (historical) |
| [0016](0016-point-snap-and-connector-caps.md) | Point snap onto the road network, hub connector caps | accepted | graph realism, routing |
| [0017](0017-navigable-river-whitelist.md) | Waterway network from a navigable-river whitelist | accepted; source list superseded in part by 0020 | graph, modes |
| [0018](0018-webapp-and-vectorised-engine.md) | Local webapp on a vectorised routing engine | accepted | tooling, performance |
| [0019](0019-validation-against-comext.md) | Validate modal choice against Eurostat Comext | accepted | validation, cost model |
| [0020](0020-golden-inland-waterways.md) | The waterway network is exactly the 34 Golden Inland Waterways | accepted | graph, modes |
| [0021](0021-ro-ro-ferry-mode.md) | Ro-Ro ferry mode | accepted, parameters unsourced | graph, modes, cost model, validation |
| [0022](0022-reference-distance-comparator.md) | Score km per mode against PEFCR / FeedPrint / AFP7 reference distances | accepted | validation |
| [0023](0023-urgency-classes-by-shelf-life.md) | Urgency classes by how long the cargo keeps | accepted | validation, cost model |
| [0024](0024-cycle2-parameter-adoption.md) | Cycle 2 parameter adoption | accepted; conflicts with the reference distances on slow VOT | cost model, validation |
| [0025](0025-urgency-rename.md) | Urgencies renamed slow / medium / fast | accepted | cost model, validation, webapp |
| [0026](0026-within-country-soft-cap-and-p-to-p.md) | Within-country soft cap (500 km) and a processing -> processing leg | accepted (v1.1.0) | role legs, outputs |
