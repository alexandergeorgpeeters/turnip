# Plausible ranges of the cost parameters

> **What this is:** where the `low`, `high`, `best` and `confidence` columns of `data/params/cost_parameters.csv` come from: the figures found, their sources, and how weak each key is. The CSV is authoritative for the numbers; this page is the evidence.
> **Read this when:** you search a parameter range (calibration), doubt a range, or want to know which keys rest on judgment and not on data.

Researched October 2026 by web search, one group of keys at a time. Ranges describe **agricultural bulk and food cargo on long-haul international lanes**, as one number for the whole world: roughly the 10th-90th percentile of credible figures. `best` is the researched central estimate; it is recorded, **not applied** (`value` is unchanged). Money is EUR; conversions to a common 2024 price year were only partly done, see the caveat below.

**Read the confidence column before trusting a range.** Many pages (UNCTAD, LPI, ECA, USDA, CNR, EUR-Lex) could not be opened, so several figures were seen only in search snippets and are marked *snippet*; those are leads, not verified citations. No citation was re-checked by hand after the agents reported: spot-check the low-confidence rows before phase 4 relies on them.

## Summary

| Key | value | low | high | best | confidence |
|---|---|---|---|---|---|
| `speed_kmh.road` | 65 | 50 | 75 | 65 | low |
| `speed_kmh.rail` | 30 | 18 | 40 | 28 | medium |
| `speed_kmh.sea` | 26 | 22 | 28 | 25 | medium |
| `speed_kmh.air` | 850 | 750 | 880 | 825 | medium |
| `speed_kmh.waterway` | 15 | 10 | 20 | 14 | low |
| `speed_kmh.ferry` | 32 | 24 | 40 | 32 | medium |
| `money_per_tkm.road` | 0.10 | 0.05 | 0.12 | 0.08 | low |
| `money_per_tkm.rail` | 0.035 | 0.02 | 0.06 | 0.035 | low |
| `money_per_tkm.sea` | 0.004 | 0.0025 | 0.005 | 0.0035 | medium |
| `money_per_tkm.air` | 0.55 | 0.30 | 0.75 | 0.55 | medium |
| `money_per_tkm.waterway` | 0.022 | 0.015 | 0.035 | 0.022 | low |
| `money_per_tkm.ferry` | 0.055 | 0.04 | 0.12 | 0.07 | low |
| `reefer_surcharge.road` | 0.30 | 0.15 | 0.35 | 0.25 | low |
| `reefer_surcharge.rail` | 0.30 | 0.15 | 0.60 | 0.30 | low |
| `reefer_surcharge.sea` | 0.75 | 0.5 | 3.0 | 1.0 | low |
| `reefer_surcharge.air` | 0.0 | 0.0 | 0.30 | 0.0 | low |
| `reefer_surcharge.waterway` | 0.30 | 0.15 | 0.60 | 0.30 | low |
| `reefer_surcharge.ferry` | 0.15 | 0.05 | 0.30 | 0.15 | low |
| `vot_eur_per_tonne_hour.bulk` | 0.5 | 0.05 | 0.6 | 0.15 | medium |
| `vot_eur_per_tonne_hour.normal` | 2.5 | 0.8 | 4.5 | 1.5 | medium |
| `vot_eur_per_tonne_hour.fresh` | 50 | 5 | 35 | 15 | low |
| `transfer_hours.sea_port` | 96 | 36 | 144 | 72 | medium |
| `transfer_hours.hub` | 18 | 12 | 48 | 24 | low |
| `transfer_hours.ferry_terminal` | 4 | 1 | 8 | 3 | low |
| `air_fixed_eur_per_tonne` | 400 | 100 | 1000 | 400 | low |
| `air_anchor_km` | 8500 | 6000 | 10000 | 8500 | low |
| `road_free_hours` | 12 | 9 | 12 | 11 | medium |
| `road_long_haul_speed_factor` | 0.5 | 0.35 | 0.75 | 0.45 | low |

## Current values outside the researched range

Only one: **`vot_eur_per_tonne_hour.fresh` = 50** against 5-35. Every survey-based cargo value for perishables lies at 13-27 EUR/tonne-hour (below). 50 needs both the 15%/day value loss for cut flowers (a press quote of Union Fleurs) and a destination wholesale value of about 8,000 EUR/tonne. The earlier Comext sweeps (5-10) sit at the low end of the range. The expected second case, the 96 h seaport hold, is **inside** its range (36-144 h), though the evidence points to about 72 h and contradicts the Comext prior of 24-48 h.

## Ordering constraints

`data/params/ordering_constraints.csv` (tested against `best`): freight rate sea < waterway < rail < road < air; VOT bulk < normal < fresh; `transfer_hours` ferry terminal < hub < sea port; speed waterway, sea < road < air. Only sea < waterway, road < air, the VOT order and the transfer order are backed by data; waterway < rail < road is judgment (a short 2017 Seine example puts rail at or above road). **Not enforced**: ferry between sea and road on speed or rate, and rail vs sea vs ferry on speed (the ranges overlap).

## Evidence by group

**Speeds (all low-medium).** Bulk carriers: design speed 13.5-15 kn, 25.0-27.8 km/h ([Wikipedia, Bulk carrier](https://en.wikipedia.org/wiki/Bulk_carrier)). US railroads averaged 19.6-24.6 mph, 31-40 km/h, in 2005 ([Progressive Railroading](https://www.progressiverailroading.com/rail_industry_trends/news.aspx?id=8058)); the ECA's "around 18 km/h on many international routes" ([SR 08/2016](https://www.eca.europa.eu/lists/ecadocuments/sr16_08/sr_rail_freight_en.pdf)) is a *snippet*. Rhine commercial vessels 15-25 km/h free flowing, from a yacht-magazine quote ([Linssen](https://www.linssenyachts.com/en/tips-tricks-and-background-info/sailing-on-the-rhine-is-no-more-nerve-racking-than-driving-with-a-caravan-on-the-motorway.html)); locks are not included, so 10-20 is judgment. Ferry speeds computed from schedules: Dover-Calais about 24.5 km/h (port time included), Helsinki-Tallinn about 40 km/h. Air: 777F cruise Mach 0.84, about 892 km/h (*snippet*); block speed is lower. **Road: no average-speed figure found**; 50-75 is judgment.

**Freight rates (sea and air medium, rest low).** Sea: USDA GTR Gulf-Japan 41.20 USD/t (2020), 69.58 (2021), 69.27 (Q2 2026) ([RFD-TV](https://www.rfdtv.com/ocean-freight-surge-threatens-gulf-grain-export-competitiveness)); over an *assumed* 17,000 km that is 0.002-0.004 EUR/tkm. Air: Asia-Europe 4.07-6.25 USD/kg in November 2024 ([Air Cargo Week, citing WorldACD](https://aircargoweek.com/air-cargo-rates-rise-to-a-2024-high/)); China 5.10 USD/kg over 8,500 km is about 0.555 EUR/tkm. Waterway: a 2007 study 0.0195-0.0273 EUR/tkm (*snippet*) and a Seine example, barge 10 EUR/t over 300 km ([Latifundist 2017](https://latifundist.com/en/novosti/37401-v-germanii-i-frantsii-50-zernovyh-transportiruyutsya-vodnymi-putyami)). Road: CNR 1.13 EUR/km for a 40 t international HGV (*snippet*, 2022), 25 t payload assumed, about 0.05 EUR/tkm full load; 0.08 best allows for empty running and non-European conditions (judgment). **Rail and ferry: no usable figure found**; no Eurostat/IRU/AAR rate per tonne-km and no operator tariff. The agent's inflation adjustments to 2024 euros were estimates, not looked-up HICP values: treat every rate as order of magnitude.

**Reefer surcharges (low except as noted).** The only documented figure is the sea *container* premium: reefer vs dry 40' container North Europe-Far East 5,230 vs 880 USD (+494%, October 2022 spot) and North Europe-Australia/NZ 12,900 vs 7,470 (+73%); on North Europe-South America East Coast reefer was cheaper ([Xeneta, week 42 2022](https://xeneta.com/blog/weekly-container-rate-update-week-42-2022); [FreshFruitPortal](https://www.freshfruitportal.com/news/2022/04/19/dip-in-reefer-rates-between-north-europe-to-far-east/)). That ratio is container-vs-container, **not** reefer-vs-dry-bulk, which is what the model's dry sea rate is; the premium over bulk is larger. Road: DAT December 2025 van 2.29 vs reefer 2.69 USD/mile, +17.5% (*snippet*). Rail, waterway, air, ferry: **not found**; ranges are judgment. Ferry plug-in fees (Stena SEK 488, Maersk 25 EUR/day) were seen only in snippets and are not cited.

**Value of time (bulk, normal medium; fresh low).** Cargo-side values, not total VOT. Shipper values by mode in the meta-analysis ([Binsuwadan, de Jong et al. 2022, Table 7](https://significance.nl/wp-content/uploads/2023/02/2022-GDJ-The-value-of-travel-time-savings-in-freight-transport.pdf)); cargo about 20% of the Dutch total ([de Jong et al. 2014](https://eprints.whiterose.ac.uk/id/eprint/84747/7/VOTVORfreightpaperv_2_2%5B1%5D.pdf)); Norwegian values per commodity in NOK 2018 ([TOI 1680/2019](https://www.toi.no/getfile.php/1350064-1552302044/Publikasjoner/T%C3%98I%20rapporter/2019/1680-2019/1680-2019_Summary.pdf)): dry bulk 4.8, food 32.2, fresh fish 193.6 NOK/t-h, i.e. 0.6, 4.1 and 24.6 EUR 2024; Danish values from Swedish ASEK ([TRM note](https://www.trm.dk/media/y5tnghsl/notat-om-tidsvaerdi-for-gods-paa-vej-og-banepdf.pdf)): bulk 0.084, general cargo 0.89, air freight 13.1 EUR 2024. Hummels and Schaur ([AER 2013](https://www.aeaweb.org/articles?id=10.1257/aer.103.7.2935)): a day in transit is 0.6-2.1% of goods value, giving 0.06-0.37 for grain. Per-tonne surveys read high for long-haul trade because they come from small domestic shipments. **No per-tonne value for packaged food or for berries/asparagus from a statistical source.** At fresh = 15 the class falls below the documented air-vs-road crossover of 31.7, so check mode choice with `validate_model.py` before adopting.

**Hub dwell (sea port medium; hub and ferry low).** Cargo time at one port, not vessel time: import containers 2.5-4 days at efficient ports ([World Bank 2012](https://blogs.worldbank.org/en/africacan/why-does-cargo-spend-weeks-in-african-ports); [LPI 2023 via Upply](https://market-insights.upply.com/en/logistics-performance-index-5-key-figures); [PMSA, San Pedro Bay](https://container-news.com/container-dwell-times-improve-at-san-pedro-bay-ports): 2.5 days truck, 4.55 intermodal), shorter on export (cut-off the day before arrival, receiving window of at most 7 days); container ship median 0.71 days and dry bulk 2.07 days in port (UNCTAD, via [Maritime South](https://maritimesouth.com/2021/11/18/unctads-yearly-bible-review-of-maritime-transport-is-out-heres-our-summary/), the UNCTAD PDF returned 403). Silo storage is treated as inventory; the 20 days of Sub-Saharan Africa is above the 90th percentile. Hub: US Class I terminal dwell 21-25 h ([FreightWaves](https://www.freightwaves.com/news/local-service-still-a-sticking-point-for-class-i-railroads), January 2025); air 15-18 h per airport airline-side, about 50 h with forwarder time (Cargo iQ, [Loadstar](https://theloadstar.com/?p=67611)); **no figure for inland barge or European road-rail terminals** (judgment). Ferry: Stena check-in 60 min accompanied and 90-150 min unaccompanied ([Holyhead](https://stenalinefreight.com/routes/ports/holyhead/), [Gdynia](https://stenalinefreight.com/routes/ports/gdynia/)), 1 to 29 sailings a day by route; arrival and collection behaviour is judgment.

**Road rule and air (road_free_hours medium; rest low).** Regulation 561/2006 Art 6 (9 h daily driving, 10 h twice a week, 56 h a week), Art 7 (45 min after 4.5 h), Art 8 (daily rest 11 h, 9 h reduced; multi-manning: 9 h within 30 h), read from the legislation.gov.uk copy because EUR-Lex returned empty pages; US [49 CFR 395.3](https://www.law.cornell.edu/cfr/text/49/395.3) (11 h driving in a 14 h window, 10 h off). Solo progress before the first long rest is about 10-11.5 h, hence 9-12 and best 11. The factor is the long-run driving share of the clock: solo 0.27-0.46, team 0.54-0.75 (weekly caps included); the model's 12 h at full speed then 0.5 corresponds to 0.75 over 24 h, a team, so 0.45 is the more solo-weighted best. Empirical km per day: one IRU caravan figure of about 456 km/day (*snippet*). Air: airport landing and handling charges come to roughly 100 EUR/tonne (Centrair landing charge and Lublin handling charge, both *snippet*), so 100 is the floor; ground time and terminal costs are not covered by any figure found, so **the 400 is neither supported nor refuted**. Anchor: the 747-8F has a range of about 8,185 km (*snippet*) and Asia-Europe stages are 9,000-11,000 km (the agent's own distance estimate); no global average haul was found. The constraint `money_per_tkm.air x air_anchor_km >= air_fixed_eur_per_tonne` holds at every corner of the ranges (0.30 x 6,000 = 1,800 >= 1,000).

## Not found

Road average speed; rail and ferry rates; reefer premiums for rail, waterway, air and ferry; inland barge terminal dwell; a global air cargo average haul; any peer-reviewed per-tonne-hour value for berries or asparagus. Ranges for these keys are judgment and labelled low confidence in the CSV.
