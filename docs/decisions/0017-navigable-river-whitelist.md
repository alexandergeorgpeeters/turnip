# 0017 - Waterway network from a navigable-river whitelist

- **Status:** accepted; the source list is superseded in part by [0020](0020-golden-inland-waterways.md) (the CSV is now exactly the 34 Golden Inland Waterways; the whitelist mechanism, fingerprint and cache behaviour here still hold)
- **Area:** graph, modes

## Context
[0010](0010-inland-waterway-and-unlocode.md) selected the waterway network by discharge class (`ORD_FLOW <= 4`, discharge of at least 100 m3/s). HydroRIVERS has no navigability flag, so the filter kept rivers with no or little commercial freight: the Niger and Syr Darya (both `ORD_FLOW` 4, about 600-750 m3/s), the Congo, the Nile above Egypt. In the rerun 5.1% of `normal_ambient` journeys ran more than 2,000 km on rivers, up to 6,251 km (Guinea to Belgium down the Niger, Kyrgyzstan down the Syr Darya). Most of it came from centroids snapping onto a river ([0016](0016-point-snap-and-connector-caps.md)): the Central African Republic, Mali, Sudan, South Sudan and Kyrgyzstan have no inland port at all in the graph. A global threshold cannot separate the two groups: the Rhine, Danube, Volga and Mississippi are class 3, the Main, Neckar and Oder class 4, the Niger and Syr Darya class 4.

## Decision
`WATERWAY_SELECTION = "whitelist"`: only the river systems listed in `data/raw/navigable_rivers.csv`. Each row is a whole HydroRIVERS river system named by one anchor coordinate on its main stem, resolved to the `MAIN_RIV` id shared by every reach of the system (`waterway.resolve_main_rivers`, highest-discharge reach within 0.15 deg; an anchor with no reach fails loudly), and a `max_ord_flow` that keeps the main stem and big tributaries and drops the headwaters. `discharge` stays as a selectable mode for comparison.
- **Sources:** Europe, the UNECE AGN E-waterway network; the United States, the USACE commercially navigable waterway data; the rest of the world, the Golden Inland Waterways of Wang et al. 2020 (Nat. Commun. 11, doi 10.1038/s41467-020-15354-1: 34 waterways from 66 large rivers). The paper's full list could not be retrieved when this was written: the Amazon, Parana, Orinoco, Sao Francisco, Yangtze, Pearl and Ganges are named in it; the Mekong and Irrawaddy rows are marked "not confirmed", as is the St Lawrence row. Verify against the paper, then fix the `source` column.
- Rows starting with `#` are documented exclusions or candidates (Congo, Niger, Nile, Syr Darya, Ob, Lena).
- The graph cache records a hash of the CSV and the cached GeoJSON file name carries it, so editing the whitelist needs no manual cache deletion.
- Inland ports stay UN/LOCODE within 15 km of the (now filtered) network. A new port source was not needed: the wrong river runs came from snapping, not from missing ports, and the ports are dense where the whitelist puts rivers (US 407, DE 245, FR 255, BE 169, CN 130, BR 128, NL 94, RU 83).

## Numbers
28 systems resolved; the whitelist network is 172,564 km, 20% of the old discharge network (860,675 km), and Niger, Syr Darya, Nile, Congo, Amu Darya and Zambezi are dropped. Corridors on the built graph: Rotterdam to Duisburg 306 km, Constanta to Vienna 2,092, New Orleans to St. Louis 1,164, Shanghai to Wuhan 911, Belem to Manaus 1,440, Buenos Aires to Rosario 353, Astrakhan to Kazan 1,905 (`scripts/spike_waterway_whitelist.py --graph`).

## Alternatives rejected
- Raising the discharge threshold to class 3: drops the navigable Main, Neckar, Oder and Elbe and still keeps the Congo and Nile.
- Pruning waterway components without two hubs: the Congo (12 hubs), Niger (5) and Nile (10) components all have hubs, so it removes only 14% of nodes in small fragments.
- New inland-port sources instead (Wikidata "inland port": about 390 items, 187 in Germany; GeoNames `PRT`/`HBR`/`QUAY`; OSM `industrial=port`): more hub evidence does not stop a river from being used where the snap enters it. GeoNames features remain the candidate repair for UN/LOCODE's missing coordinates (Basel).

## Consequences
- Waterways vanish in Africa and Central Asia and in Siberia; Congo main-stem freight (Kinshasa-Kisangani, Ubangi) is a candidate row, clipped, if it matters.
- Checkpoints and committed outputs are stale; the graph cache rebuilds itself.

## Links
`waterway.py` (`load_navigable_rivers`, `resolve_main_rivers`, `filter_whitelisted_rivers`, `selection_fingerprint`), `config.py` (`WATERWAY_SELECTION`, `NAVIGABLE_RIVERS_CSV`), `data/raw/navigable_rivers.csv`, `scripts/spike_waterway_whitelist.py`, [../explanation/graph.md](../explanation/graph.md).
