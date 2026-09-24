# 0009 - Minor ports no longer beat a nearby Major port arbitrarily

- **Status:** accepted
- **Area:** graph realism

## Context
Every Major/Minor port was an unconditional candidate hub node, so e.g. Dordrecht (Minor, NL, 14.7 km from Rotterdam) and Terneuzen (Minor, BE, 43.0 km from Antwerpen) competed with their much bigger neighbour on a marginal road-km difference.

## Decision
`ports._dedup_minor_ports_near_major`: a Minor port is dropped if a Major port - anywhere, not just in its own country, since real port clusters straddle borders - is within `config.PORT_MINOR_DEDUP_RADIUS_KM` (100 km). Escape hatch: no country is ever pruned to zero Major/Minor ports. 812 -> 710 ports.

## Consequences
Deliberately smaller than `PORT_SECONDARY_MIN_KM` (200 km): a Minor port is a real second-tier hub, so pruning it is conservative. The two radii are separate rules and are not unified.

## Links
`ports.py`, `tests/test_ports.py`, [../explanation/graph.md](../explanation/graph.md).
