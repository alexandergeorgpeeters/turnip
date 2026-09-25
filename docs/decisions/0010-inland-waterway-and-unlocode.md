# 0010 - Inland waterway mode, made usable with UN/LOCODE inland ports

- **Status:** accepted (river selection superseded by [0017](0017-navigable-river-whitelist.md); the UN/LOCODE inland ports stand)
- **Area:** graph, modes

## Context
A fifth mode (`waterway.py`, HydroRIVERS v1.0, filtered by discharge class `ORD_FLOW`, not the similarly-named `ORD_CLAS`; threshold chosen by cross-checking real European river discharges) shipped **inert**: it only bridged into the graph via World Port Index ports, and the WPI is a maritime index that structurally excludes real inland ports (Basel, Duisburg, Mannheim, Strasbourg, Cologne, Vienna, Budapest, Belgrade are all absent). Every tested river corridor, including Rhine Basel -> Rotterdam, routed 100% road, 0 km waterway.

## Decision
`inland_ports.py`: UN/LOCODE (UNECE's global, public-domain trade-location registry) port-flagged locations, kept only where they snap within `config.INLAND_PORT_SNAP_KM` (15 km) of the waterway network - the proximity check is what turns "any UN/LOCODE port" into "a river/canal-connected one", since the port flag alone does not distinguish sea from river ports.

## Consequences
- Duisburg, Cologne, Mannheim, Ludwigshafen, Strasbourg and Vienna's actual river port (Freudenau) resolve correctly.
- **Basel is a known miss**: a genuine UN/LOCODE data gap (no Basel-area entry has both a port flag and coordinates; about a third of its port-flagged locations worldwide have no coordinates). Not patched by hand.
- HydroRIVERS has no navigability flag, so the size class also keeps some non-navigable stretches (rapids, waterfalls) - an accepted imperfect proxy.

## Links
`waterway.py`, `inland_ports.py`, `scripts/spike_waterway_graph.py`, [../explanation/graph.md](../explanation/graph.md).
