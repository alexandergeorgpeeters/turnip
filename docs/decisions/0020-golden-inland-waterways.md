# 0020 - The waterway network is exactly the 34 Golden Inland Waterways

- **Status:** accepted (supersedes the source list of [0017](0017-navigable-river-whitelist.md); the mechanism stays)
- **Area:** graph, modes

## Context
[0017](0017-navigable-river-whitelist.md) built the whitelist while the paper's list "could not be retrieved": Europe came from the UNECE E-waterway network, the US from USACE, and only the rest of the world from the Golden Inland Waterways (GIW) of Wang et al. 2020 (Nat. Commun. 11, doi 10.1038/s41467-020-15354-1). Its rows for the Mekong, Irrawaddy and St Lawrence were "not confirmed", and it recorded the Congo, Niger and Nile as "not a Golden Inland Waterway". The paper's Supplementary Table 4 (`data/external/Golden Inland Waterways SM.pdf`) lists all 34.

## Decision
`data/raw/navigable_rivers.csv` is exactly the 34 GIWs, numbered as in Table 4 and in the paper's Fig. 2c (the number is in the `source` column):
- Europe: Rhine, Danube, Elbe, Rhone, Loire, Oder, Dnieper, Don, Volga.
- Asia: Yangtze, Pearl, Amur, Red, Mekong, Ganges, Brahmaputra, Godavari, Krishna, Mahanadi, Indus.
- North America: Mississippi, Columbia, Mobile, St Lawrence, Fraser.
- South America: Amazon, Orinoco, Parana, Sao Francisco, Tocantins, Uruguay.
- Africa: Congo, Nile, Niger.

**Added:** Loire, Amur, Red, Brahmaputra, Godavari, Krishna, Mahanadi, Indus, Fraser, Uruguay, Tocantins, Congo, Nile, Niger. **Removed:** Meuse, Scheldt, Seine, Weser, Po, Vistula, Neva (UNECE rows; none is in Table 4: the paper only considers basins over 100,000 km2 and calls a subset golden) and Irrawaddy (never a GIW). They stay in the CSV as `#` rows with the reason. Anchors and `max_ord_flow` of the existing rows are unchanged; new ones use a city on the freight stretch and a discharge class between 3 and 4 (a river system is the whole HydroRIVERS `MAIN_RIV`, cut at that class).

**New mechanism:** an optional `clip` column (`min_lon min_lat max_lon max_lat`) keeps only the reaches of a system that touch the box (`waterway.filter_whitelisted_rivers`), so a GIW can be used as the stretch that carries freight. It is empty unless the phantom-run check below shows a problem; two rows use it: **Niger** (clipped to Lokoja - the delta, `4.0 3.5 8.0 8.5`) and **Nile** (clipped to Egypt, `29.0 22.0 34.0 32.0`). A malformed box raises.

The paper's GIWs are chosen on **bearing capacity and transport need** (a river the size of the Congo has both potential and growth), not on freight actually carried: the Congo, Nile, Niger and the Indian rivers move 0.4-24 Mt/yr (Table 4, 2015), the Rhine 346 Mt, the Yangtze 2,229 Mt. So the list is authoritative for "large rivers worth counting" but not for "rivers with barge traffic", and the spike check below is what stops the model from inheriting the second failure of [0017](0017-navigable-river-whitelist.md) (6,000 km "barge" runs on the Niger).

## Numbers
34 systems resolve; 33 distinct `MAIN_RIV` (the Ganges and Brahmaputra share one HydroRIVERS system). The whitelist network is 227,020 km at the chosen classes, 26% of the old discharge network (860,675 km), against 172,564 km (20%) under 0017. Corridors on the built waterway graph (`scripts/spike_waterway_whitelist.py --graph`): Rotterdam-Duisburg 306 km, Constanta-Vienna 2,092, New Orleans-St Louis 1,164, Shanghai-Wuhan 911, Buenos Aires-Rosario 353, Astrakhan-Kazan 1,905 (all unchanged from 0017); Kinshasa-Kisangani 1,616 km (great circle 1,223), Alexandria-Cairo 300 (180), Hanoi-Haiphong 175 (89), Lokoja-Warri on the Niger 411 (277).

Belem-Manaus is **not a valid corridor** and was replaced by Santarem-Manaus: Belem sits on the Para estuary, 299 km from the nearest Amazon-system node (the Tocantins mouth is closer), so it reads "not connected". 0017's 1,440 km only existed because no other river was near enough to win the snap; hub connectors stop at 25 km, so ports at Belem never joined either river.

**Phantom-run check** (28-origin sample against every destination, `normal_ambient`, `scripts/spike_snap_and_caps.py`, 6,615 decided pairs; the same sample gave 5.2% waterway over 2,000 km on the old discharge network):
- Whitelist with every GIW unclipped: 0.3% of pairs over 2,000 km on waterway, all from two rivers. A Mali point ran **3,031 km down the Niger** to China (`ML-CN`; 0017's failure mode, from a centroid 121 km off the road network snapping onto the river), and four pairs ended in Sudan after **3,518 km up the Nile** (`AO-SD`, `NA-SD`, `ZW-SD`, `SS-SD`).
- With the Niger clipped to Lokoja - delta: 0.1% (the Nile pairs remain). With the Nile clipped to Egypt as well: **0.0%**; the longest remaining runs are 1,990 km and 1,428 km on the Amazon for pairs ending in French Guiana (`TL-GF`, `CN-GF` ...: sea to the Amazon mouth, up the river, then the Guianas road; the Amazon is a real freight river, so it stays, and French Guiana has no road link to the mouth).
- The Congo, Mekong, Ganges, Brahmaputra, Godavari, Krishna, Mahanadi, Indus, Amur, Red, Loire and Fraser needed nothing: no pair of the sample runs more than 1,000 km on them.
- Other sample metrics move for other reasons (snap rule, ferry): air legs 11.4% (22.5% before 0017), median cost 1,578 EUR/t (1,661).

## Alternatives rejected
- **GIW plus the UNECE/USACE trunk rivers (the recommended hybrid):** keeps the Seine, Meuse and Scheldt (the Le Havre, Liege and Antwerp hinterlands) but mixes two sources; the user chose the paper's list as the single authority.
- **Only the GIWs outside Europe and the US:** would have left the UNECE and USACE rows in place, the state 0017 already had.
- **Excluding the Congo, Niger and Nile as 0017 did:** contradicts the list this decision adopts; the spike decides per river whether a clip or lower class is needed instead.

## Consequences
- Barge legs on the Meuse, Seine, Weser, Po, Vistula and Neva disappear from the graph. Rotterdam and Antwerp hinterland barging survives through the Rhine row; check with the corridor list after a rebuild.
- Checkpoints and committed outputs are stale; the graph cache rebuilds itself (the CSV hash is in the fingerprint).
- Adding a river later is a CSV row, a `clip` if it carries freight only on one stretch, and a spike run.

## Links
`data/raw/navigable_rivers.csv`, `waterway.py` (`load_navigable_rivers`, `_parse_clip`, `filter_whitelisted_rivers`), `scripts/spike_waterway_whitelist.py`, `scripts/spike_snap_and_caps.py`, `tests/test_waterway.py`, [../explanation/graph.md](../explanation/graph.md), [0017](0017-navigable-river-whitelist.md).
