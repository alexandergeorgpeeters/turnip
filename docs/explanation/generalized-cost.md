# Generalized Cost for the Transport Journey Model

> **What this is:** the generalized-cost model - the formula, every parameter with its justification, and how it is applied in the graph. **Status: implemented** (values in `data/params/cost_parameters.csv`, arithmetic in `cost_model.py`, applied by `journey.scale_combined_graph`).
> **Read this when:** you change a cost parameter, wonder why a mode wins a lane, or add a product class. The graph is in [graph.md](graph.md); the search mechanics in [routing.md](routing.md); how the constants are indexed in [../reference/parameters.md](../reference/parameters.md); why it was adopted in [../decisions/0011-generalized-cost-model.md](../decisions/0011-generalized-cost-model.md).

## Purpose

This document specifies the **generalized cost** model that weights every edge of the journey graph: it combines real monetary freight cost and the time-value of the cargo into a single €-denominated weight per graph edge, replacing the earlier unitless, largely-guessed per-mode multipliers. Sections 1-4 are the specification and its sources; section 5 records how it is applied in the code.

---

## 1. General method

### 1.1 Why generalized cost

The previous model (see [../decisions/0015-flat-cost-factor-product-classes.md](../decisions/0015-flat-cost-factor-product-classes.md)) weighted each mode by a single scalar
(`ROAD_COST_FACTOR`, `RAIL_COST_FACTOR`, etc.) chosen "to give the right
result" — several of these were explicitly flagged in `config.py` as
unconfirmed guesses (`AIR_COST_FACTOR`, `WATERWAY_COST_FACTOR`, all of
`PRODUCT_CLASSES`). This makes the model hard to defend and hard to retune:
changing one guessed number has no principled basis and no way to check it
against anything external.

**Generalized cost** replaces this with the standard freight-economics
concept: the true cost of moving cargo is its monetary transport cost *plus*
the cost of the time it takes, where the cost of time depends on what is
being shipped. This turns ~20 independently-guessed class×mode numbers into
a small set of **independently sourced, checkable** parameters:

- 5 real-world quantities per mode (speed, €/tonne-km) — physical and
  economic facts, not modelling choices.
- 3 values-of-time, one per urgency tier — literature-anchored.
- A small temperature surcharge — literature-anchored where data exists.
- A transfer-time constant for mode changes — literature-anchored.

### 1.2 The three independent axes

Cargo is characterized along three axes, each with a clear, separate
mechanism — this was a deliberate simplification from an earlier
"bulk/fresh/refrigerated/general" flat class list, which conflated two
different things (time-sensitivity and refrigeration equipment cost) into
one number per class:

| Axis | What it represents | Mechanism |
|---|---|---|
| **Mode** (6) | road, rail, sea, air, waterway, ferry | fixed speed + €/tkm per mode |
| **Urgency** (3) | bulk, normal, fresh | value of time (VOT), €/tonne-hour |
| **Temperature** (2) | ambient, refrigerated | surcharge on €/tkm |

Urgency and temperature are independent: a shipment can be
bulk+refrigerated (e.g. frozen bulk commodities) or fresh+ambient (e.g.
some produce shipped without active cooling) just as validly as
normal+ambient. This gives 5 × 3 × 2 = 30 (mode, urgency, temperature)
combinations from 15 sourced parameters, rather than needing a separately
guessed number for each combination.

### 1.3 Formula

Per graph edge of length `km`, for a given mode, urgency, and temperature:

```
edge_cost(mode, urgency, temp, km)
    = km × [ money_per_km(mode) × reefer_multiplier(mode, temp)
             + VOT(urgency) / speed(mode) ]
```

Where `reefer_multiplier(mode, temp)` is `1.0` for ambient cargo, or
`1 + reefer_premium(mode)` for refrigerated cargo.

At each **hub where the route changes mode** (a port, airport, or rail
yard/interchange — see `network_graph.py`'s connector/hub-snap edges), a
one-time transfer cost is added:

```
transfer_cost(hub_type, urgency) = transfer_time(hub_type) × VOT(urgency)
```

`transfer_time(hub_type)` is 18h for any mode-change hub except a sea port,
which is 96h (see §2.4 for why sea is treated differently).

**Note on why per-km mode preference doesn't depend on distance:** because
`edge_cost / km` doesn't depend on `km` (only the transfer-cost term does),
a mode's ranking against another mode is the same on a 50 km leg as a
5,000 km leg, for a given (urgency, temperature). What actually makes short
trips prefer road and long trips justify a rail/sea leg is entirely the
fixed transfer cost at the mode-change hub — it's not worth paying an
18h–96h penalty to access a cheaper mode unless the trip is long enough for
the per-km savings to outweigh it. This is the mechanism that should
reproduce realistic modal split by distance, and is worth Claude Code
validating against a few known real corridors once implemented (the
existing `scripts/spike_product_class_check.py` pattern is a good fit).

### 1.4 Two integration questions (resolved)

1. **Connector edges per hub.** `merge_with_other_geograph` creates a star of connector nodes per physical hub (road's connector is the centre), so a crossing can traverse 0, 1 or 2 zero-weight connector-to-connector hops but always exactly two approach edges. Half the transfer fee is therefore put on every approach edge, which collects exactly one fee per crossing whatever the hop count - see [routing.md](routing.md) and [../decisions/0011-generalized-cost-model.md](../decisions/0011-generalized-cost-model.md).
2. **Road and rail only meet at a shared port/airport hub.** Confirmed by construction: they are never merged directly, so every road-rail-road journey pays the hub transfer at rail entry and exit. This is intended; rail's 18 h therefore applies to every mode change, not only real ports.

---

## 2. Parameters, with justification

### 2.1 Mode: speed (km/h)

One global value per mode — deliberately *not* EU-specific, since the
journey model is international (e.g. crop imports from outside Europe).

| Mode | Speed | Justification |
|---|---|---|
| Road | 65 km/h | EU HGVs are limiter-capped at 90 km/h with typical motorway limits 80–90 km/h ([DHL Freight speed guide](https://dhl-freight-connections.com/en/business/truck-speed-limits-europe/), [Marco Polo Mobile 2026 guide](https://marcopolo.net/blog/general/eu-speed-limits-trucks-country-guide-2026/)); US/Australian legal limits run higher (up to ~105–130 km/h on some highways); many networks outside the OECD are slower and less consistent. 65 km/h is a blended global effective average, deliberately lower than an EU-only figure to reflect this. Regulatory rest-break time (EU 561/2006, US Hours-of-Service, etc.) is handled as a **long-haul rule** rather than in this speed: within one continuous road run the first 12 h are driven at 65 km/h (780 km, no rest time), and beyond that the effective speed is halved (`ROAD_FREE_HOURS`, `ROAD_LONG_HAUL_SPEED_FACTOR`; a rest-heavy solo driver is closer to a quarter, so 0.5 is mild). Only the time-value term changes; money per tonne-km does not. A run ends at any mode change. See §4. |
| Rail (freight) | 30 km/h | EU international commercial rail speed is only ~18–30 km/h ([European Court of Auditors 2016 special report](https://www.eca.europa.eu/Lists/ECADocuments/SR16_08/SR_RAIL_FREIGHT_EN.pdf)) — but this specifically reflects weak cross-border coordination between many small national networks, not a physical limit. US Class I railroads average 26.6 mph (~43 km/h) terminal-to-terminal system-wide ([Class I railroad performance metrics](https://www.traxtech.com/blog/current-class-i-railroad-performance-metrics)), with most US freight trains cruising 40–50 mph (~65–80 km/h) ([Train Conductor HQ](https://trainconductorhq.com/how-fast-do-freight-trains-go-really/)). 30 km/h blends the EU's fragmented-network case with better-performing single-operator networks (US, and by extension Russia/China/Australia unit-train corridors) that this international model routinely encounters. |
| Sea | 26 km/h (~14 knots) | Covers both container and bulk cargo with one figure. Container-fleet average sailing speed has fallen under slow-steaming economics — 13.8 knots was the Q1 2023 fleet average ([Splash247](https://splash247.com/containerships-moving-at-all-time-low-speeds/)); bulk carriers run 11–16 knots loaded ([cargo-ship speed overview](https://www.quora.com/What-is-the-average-speed-of-a-cargo-ship-between-ports)). 14 knots sits inside both ranges. |
| Air | 850 km/h | Standard freighter cruise speed — a physical constant, not region-dependent. `AIR_CIRCUITY_FACTOR` (already in `config.py`, 1.05) separately handles the great-circle-vs-real-route gap; this parameter is pure cruise speed. |
| Inland waterway | 15 km/h | Barge cruising speed is governed by hull-speed physics and typical river-current conditions rather than regulatory regime, so — unlike rail — this figure travels reasonably well outside Europe. Directly sourced: "the average speed of inland vessels is around 15 km/h" ([REWWay, inland waterway logistics research/education body](https://www.rewway.at/en/are-inland-vessels-too-slow-be-competitive/)). |
| Ro-Ro ferry | 32 km/h (~17 knots) | **Judgment call, not sourced to a single study.** Ro-Pax service speeds are 18-24 knots, but the effective average over a crossing is lower (berthing, pilotage, river and harbour approaches; Rotterdam-Hull takes 11-12 h for about 330 km). 17 knots is the middle of that gap. Between sea (26) and road (65). See [decision 0021](../decisions/0021-ro-ro-ferry-mode.md). |

### 2.2 Mode: money_per_km (€/tonne-km)

| Mode | €/tkm | Justification |
|---|---|---|
| Road | 0.10 | PLANCO Consulting / German Federal Waterways & Shipping Administration 2007 study ([EBU-UENF](https://www.ebu-uenf.org/fileupload/SummaryStudy_engl.pdf)): 8.8–14.3 c€/tkm across 200–1,000 km at typical net loads (~12.3t); midpoint ≈11 c€/tkm, rounded. |
| Rail | 0.035 | Same study, **block-train** rates — the relevant rail operating mode for bulk/agri freight, not single-wagon consignments: 2.88–4.68 c€/tkm for 600–1,400t trains at 300 km. |
| Sea | 0.004 | Bansal et al., *npj Sustainable Mobility and Transport* 2025, peer-reviewed cross-modal unit-cost study ([Nature](https://www.nature.com/articles/s44333-025-00028-6), [PMC](https://pmc.ncbi.nlm.nih.gov/articles/PMC11953041/)): ocean vessels, mean $0.004/tonne-km ($0.002–0.007, 10th–90th percentile), $(2021) — treating $≈€ for order-of-magnitude purposes. |
| Air | 0.55 | Back-calculated from current market air-freight rates (~$3.50–6.50/kg on major intercontinental lanes — [FreightAmigo 2026](https://www.freightamigo.com/en/blog/logistics/air-freight-rates-and-costs/), [Suaid Global 2026](https://suaidglobal.com/insights/air-freight-cost-per-kg/)) over a representative long-haul distance (~8,500 km) → ≈$0.5–0.6/tkm. **Flagged tension**: the same Bansal et al. 2025 study gives aircraft at $0.844/tkm as a broader average across all route lengths — since this model's air legs are long-haul hub-and-spoke, the market-rate anchor was judged more representative, but this is a judgment call, not a clean single-source pull. **Resolved by a per-flight cost**: 0.55 is now the all-in price *at* `AIR_ANCHOR_KM` = 8,500 km, and every flight leg (each air-air edge of the hub-and-spoke graph) additionally carries a fixed `AIR_FIXED_COST_EUR_PER_TONNE` = 400 EUR/tonne (landing, handling, ground time; money only) with the marginal rate lowered to (0.55 x 8,500 - 400) / 8,500 = 0.503 so an 8,500 km flight costs exactly what it did. The effective cost per tonne-km therefore falls with distance (about 1.9 at 278 km, 0.9 at 1,000 km, 0.81 at 1,300 km - close to the 0.844 all-lengths average - and 0.55 at 8,500 km), which stops short air hops from acting as the cheapest "ferry" over water or network gaps. The 400 is a judgment call (250-1,000 is defensible from the cited rates; normal classes are insensitive between 250 and 400). |
| Inland waterway | 0.022 | Same PLANCO/BAfG 2007 study, Rhine Big Motor Vessel: 1.95–2.73 c€/tkm across 200–1,000 km. |
| Ro-Ro ferry | 0.055 | **Judgment call, not yet sourced against operator tariffs.** Placed between sea (0.004) and road (0.10): a Ro-Ro trailer tariff includes the ship's cost of carrying the vehicle (deadweight of a trailer, deck space) that a container on a container ship does not. Sanity check: Rotterdam-Hull (~330 km) comes to ~18 EUR/tonne, ~450 EUR per 25 t trailer before the terminal fee. To source: 2-3 operator tariffs per link class. |

**Caveat carried forward for all three PLANCO/BAfG-sourced figures (road,
rail, waterway):** this is a single 2007 German study. It's solid for
*relative ordering between modes* (this project's stated priority), weaker
as an absolute up-to-date €-figure — 18+ years of inflation, and
fuel-exposed modes (road, air) have likely inflated faster than electrified
rail. Since generalized cost only needs internally consistent ratios to
drive routing correctly, this was judged acceptable rather than chasing a
multi-country contemporary update, but it's a known limitation.

**Caveat on geographic scope:** sea and air prices are genuinely global
(bunker fuel and air-charter markets are worldwide), so one international
figure is well-justified for those two. Road/rail costs vary far more by
country (labor costs, fuel subsidies, tolls) — e.g. Indian road-freight
cost structure is not German road-freight cost structure. A single global
road/rail figure is a bigger approximation than for sea/air, mirroring the
same EU-vs-global gap already flagged for rail's speed.

### 2.3 Urgency: value of time (€/tonne-hour)

Derived by first computing the VOT at which each mode's generalized cost
per km crosses road's (using the §2.1–2.2 speeds and money_per_km above),
then checked against independent literature:

| Mode pair (vs. road) | VOT crossover |
|---|---|
| Waterway vs. road | 1.5 €/t·h |
| Rail vs. road | 3.6 €/t·h |
| Sea vs. road | 4.2 €/t·h |
| Air vs. road | 31.7 €/t·h |

Literature anchor: the Dutch national freight VOT studies (de Jong et al.,
via Significance) — shipper VOT for road ≈ €1.10–1.5/tonne-hour, carrier
VOT ≈ €7.23/tonne-hour, from a 2022 meta-analysis of 56 international
studies ([Significance/Springer *Transportation*](https://significance.nl/wp-content/uploads/2023/02/2022-GDJ-The-value-of-travel-time-savings-in-freight-transport.pdf)).
A separate US study ([Xia Jin, Georgia Tech](https://www.utc.gatech.edu/sites/default/files/u63/ExaminingtheValueofTravelTimeReliabilityforFreightTransportationtoSupportFreightPlanningandDecisionMaking_XiaJin.pdf))
found VOT spanning $0.50–23/tonne-hour across shipper/carrier groups. Both
bodies of work also note air is consistently associated with the *highest*
VOT of any mode — matching the crossover logic above. Real "general cargo"
VOT (€1.10–7.23/t·h) straddles the rail/sea crossover (3.6–4.2) but sits
far below the air crossover (31.7) — this is a genuine finding, not just a
sanity check: it's the data-grounded explanation for why ordinary freight
defaults to road despite rail/sea being far cheaper per tkm (the time
penalty from their lower speed already outweighs the cost advantage at
realistic VOT), while air stays reserved for cargo with unusually high
time-sensitivity.

| Urgency | VOT (€/t·h) | Justification |
|---|---|---|
| Bulk | 0.5 | Near-zero. Literature explicitly notes a "minimum value for non-perishable goods without emergency shipments" (Roberts 1981, cited in de Jong's review, same source as above). |
| Normal | 2.5 | Midpoint of the literature range for ordinary shippers/carriers (1.10–7.23 €/t·h) — empirically supported, not a guess. |
| Fresh | 50 | **Not literature-sourced** — the freight-VOT surveys above are generic-commodity surveys and don't isolate high-spoilage niche goods. Derived instead from spoilage economics: value-loss-per-day × cargo value ÷ 24h. Worked example: cut flowers (~€8,000/tonne wholesale) losing ~15%/day of vase-life value → ≈€50/t·h, comfortably past the air crossover (31.7), consistent with cut flowers being a textbook air-freight commodity. **This is this project's own reasoned estimate**, flagged the same way `AIR_COST_FACTOR` is flagged in the current `config.py` — tunable, not derived from a cited average, and the single most judgment-heavy number in this document. |

### 2.4 Temperature: reefer surcharge (multiplier on money_per_km)

| Mode | Surcharge | Justification |
|---|---|---|
| Road | +30% | Sourced range was 15–35% (multiple 2026 US freight-market sources: [Truck Dispatch Experts](https://truckdispatchexperts.com/resources/reefer-vs-dry-van-profitability/), [IZY Logistics](https://izylogistics.com/blog-reefer-freight-rates-2026)); 30% chosen as a round, conservative (i.e. not understating cost) figure within that range. |
| Rail | +30% | **Not independently sourced** — no comparable rail reefer-premium data found. Applied road's conservative figure as a cross-mode placeholder, per explicit decision, rather than leaving unweighted. |
| Waterway | +30% | Same as rail — not independently sourced, road's figure applied as a conservative placeholder. |
| Sea | +75% | Sourced: ocean reefer container slots run 50–100% above dry container rates on comparable lanes ([HZ Containers](https://hz-containers.com/en/news/reefer-container-vs-dry-container-the-ultimate-guide-to-their-differences/), [Xeneta market updates](https://www.xeneta.com/blog/weekly-container-rate-update-week-42-2022)), spiking to 2–3× in peak season. 75% is the non-peak baseline midpoint. |
| Air | 0% | Explicit decision: many perishables fly without active refrigeration, relying on transit speed alone rather than a powered reefer unit, making a separate air reefer premium conceptually weaker than for road/sea. |
| Ro-Ro ferry | +15% | **Judgment call.** A reefer trailer plugs into the ship's power at no separate slot premium, so less than road's +30%; not independently sourced. |

### 2.5 Transfer time (hours, per mode-change hub use)

| Hub type | Transfer time | Justification |
|---|---|---|
| Any mode-change hub except a sea port (rail yard, airport, road↔waterway) | 18 h | Rail: current AAR/Class I system-wide average terminal dwell time ([Class I railroad performance metrics](https://www.traxtech.com/blog/current-class-i-railroad-performance-metrics)), 21.4h — rounded to the same figure applied uniformly per the user's simplification. Air: midpoint of the documented 12–24h consolidation/screening/export-customs window before cargo is tendered to the airline ([CLIMB air freight guide](https://climbtheladder.com/how-long-does-air-freight-take-and-what-impacts-speed/)), separate from the aircraft's own 1–3h ground turnaround. |
| Ferry terminal (Ro-Ro: drive on / drive off) | 4 h **per terminal**, so 8 h per crossing | **Judgment call.** No customs or container handling for a truck on a Ro-Ro: check-in 1.5-2 h before departure, the average wait for the next sailing, and unloading. Too high for a frequent Channel crossing, too low for a once-daily Baltic link; one number by design (charging by hub type is the only form a static edge weight allows). Sweep 2-8 h with `scripts/validate_sweep.py`. See [decision 0021](../decisions/0021-ro-ro-ferry-mode.md). |
| Sea port (loading onto/off sea freight) | 96 h (4 days) | Average container dwell time in the terminal yard between discharge and pickup at *efficient* ports is 3–5 days, rising to 7–10+ days at congested ones ([Kpler port congestion guide](https://www.kpler.com/blog/port-congestion-guide-measurement-causes-impact)). 4 days (96h) is the efficient-port baseline. Chosen over the alternative, much smaller figure of ~18h average vessel-*berth* turnaround alone ([UNCTAD Review of Maritime Transport 2019](https://unctad.org/system/files/official-document/rmt2019ch3_en.pdf)), because the cargo's actual door-to-door experience — including customs and yard time before an onward road/rail leg can begin — is what the model should capture, not just crane-operation time. |

---

## 3. Summary table (all parameters)

The values in force are the `value` column of `data/params/cost_parameters.csv` ([parameters](../reference/parameters.md)); this table and section 2 are the values that justification was written for.

| Category | Values |
|---|---|
| Mode speed | Road 65, Rail 30, Sea 26, Air 850, Waterway 15, Ferry 32 (km/h) |
| Mode money_per_km | Road 0.10, Rail 0.035, Sea 0.004, Air 0.55, Waterway 0.022, Ferry 0.055 (€/tkm) |
| Urgency VOT | Bulk 0.5, Normal 2.5, Fresh 50 (€/t·h) |
| Temperature surcharge | Road/Rail/Waterway +30%, Sea +75%, Air 0%, Ferry +15% |
| Transfer time | Any hub 18h, except sea port 96h and ferry terminal 4h (per terminal) |

## 4. Known limitations and open items

- Rail/waterway reefer surcharges and rail/air/waterway's shared 18h
  transfer time are placeholders/roundings, not independently sourced —
  see §2.4–2.5.
- The ferry's speed, rate, reefer surcharge and terminal time are judgment
  calls (§2.1-2.5), not yet sourced against operator tariffs or schedules;
  the terminal time is one number for every link whatever its frequency.
- Road rest time: resolved. Long single-leg road hauls turned out to be
  common (110 of 144 sampled `normal_ambient` routes had a road run over
  780 km, e.g. Nigeria→UAE as one 8,255 km truck run), so §2.1's road
  speed now applies for the first 12 h of each continuous road run and
  half of it beyond. Because the cost is path-dependent, the graph prices
  road at the half-speed rate (so the router avoids long truck runs) and
  `journey.road_free_rebate` hands the free 12 h back on the chosen route
  (route choice regret vs an exact search: mean 0.02%, max 2.1%,
  `normal_ambient`). Open: the rule alone leaves trucks cheaper than sea
  on lanes like Nigeria→UAE (normal sea 1,968 vs penalised road ~1,430
  EUR/tonne) — the sea side (26 km/h, 96 h port hold, network detours) or a
  stronger factor (~0.25) are the levers if that is unwanted.
- Air per-flight cost: added (§2.2). In a 144-pair sample, 35 of 144
  `normal_ambient` routes contained air with a median leg of 130 km - air
  acting as a bridge over the Red Sea, the Mediterranean, the Bosporus and
  network gaps, not as freight flying. With the per-flight cost no route
  outside Turkey keeps an air leg under 500 km. Removing the hops exposes
  the truck-vs-sea balance beneath them (see [../../ROADMAP.md](../../ROADMAP.md)).
- Road/rail money_per_km is drawn from one 2007 German study; treat as
  reliable for relative mode ordering, weaker as an absolute current-year
  figure (see §2.2 caveat).
- Fresh urgency's VOT=50 (§2.3) is the single most judgment-heavy number
  in this document — worth revisiting first if real routing output looks
  off for perishables.

## 5. How the model is applied in the code

- Each network's edges are priced under a **generalized cost** model (see sections 1-4 above) rather than a flat "prefer this mode" multiplier: every edge's
  weight is `km × [money_per_km(mode) × reefer_multiplier(mode, temperature)
  + VOT(urgency) / speed(mode)]`, a real EUR-per-tonne figure combining
  freight cost and the time-value of the cargo, plus a one-time
  `transfer_time(hub_type) × VOT(urgency)` fee at every mode-change hub (18h
  at any hub, 96h at a real sea port — the registry's values, exposed as `config.py`'s `MODE_SPEED_KMH`,
  `MODE_MONEY_PER_TKM`, `MODE_REEFER_SURCHARGE`, `URGENCY_VOT_EUR_PER_TONNE_HOUR`,
  `TRANSFER_TIME_HOURS`). This is what makes the search prefer rail over a
  marginally shorter road route, cheap sea legs over expensive long-haul
  road/air, and — new versus a flat multiplier — genuinely favour fewer,
  cheaper mode changes, matching real-world modal-choice economics.

### 5.1 Road rest time and the air per-flight cost as graph weights

- **Road rest time is path-dependent**, so it is not a static edge weight. The graph prices road at the *long-haul* rate `road_long` (half speed), which makes the router avoid long truck runs; after routing, `journey.road_free_rebate` refunds the free `road_free_km` (12 h x 65 km/h = 780 km) of each continuous road run, so the reported `total_cost_eur_per_tonne` is exact for the chosen route. `config.PRODUCT_CLASSES[...]` carries `road` (short-haul rate, used for self-distance), `road_long`, `road_free_km`, `road_rebate_per_km`. Measured route-choice regret and effect: [../decisions/0012-road-rest-time.md](../decisions/0012-road-rest-time.md).
- **Air per-flight cost is a static edge weight.** Every air-air edge is one flight (hubs form a complete graph, spokes link to 3 hubs), so `scale_combined_graph` adds `air_fixed` to each same-mode air edge and `_edge_modes_and_km` subtracts it again when recovering real km; approach edges are never charged. Effect and the rejected tiered alternative: [../decisions/0013-air-per-flight-cost.md](../decisions/0013-air-per-flight-cost.md).

### 5.2 Product classes

Cargo varies along 3 independent axes — **mode**
(6: road/rail/sea/air/waterway/ferry, already per-edge), **urgency** (3:
bulk/normal/fresh, the VOT), **temperature** (2: ambient/refrigerated, a
surcharge on the money term only) — giving `config.PRODUCT_CLASSES`'s 6
urgency×temperature classes (e.g. `bulk_ambient`, `fresh_refrigerated`),
all peers: no class is a privileged "default" written to its own
untagged file. scgraph bakes edge weights in before the search runs and
has no per-query custom weight hook, so each class genuinely needs its
own *weighted* graph, not just a different price tag at query time — but
that graph is built cheaply: `journey.build_combined_graph` returns the
merged network in real km (no scaling at all), cached to disk ONCE and
shared by every class, and `journey.scale_combined_graph` produces each
class's weighted graph from that shared km graph with one cheap pass
over the edges. `bulk`'s near-zero VOT lets its cheap sea/rail/waterway
EUR/tkm dominate (rail/sea/waterway favoured, air near-prohibitive);
`fresh`'s high VOT (a literature-anchored estimate for highly
perishable cargo, this model's single most judgment-heavy number) makes
air/road's speed worth paying for; `refrigerated` adds a per-mode
surcharge to the money term (sea's is largest — reefer *containers* are
common but still pricier per slot than dry cargo; air's is zero — it
already prices at a premium with no separate reefer tier). Route with
`python scripts/run_pipeline.py --stage journey --product-class
{<urgency>_<temperature>,all}` → `data/output/transport_distances_by_class.csv`
(centroid legs only for now — not yet combined with role legs).

For the classes on one journey see [worked-examples.md](worked-examples.md).
