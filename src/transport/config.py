"""Constants for the transport journey pipeline."""

import os
import pathlib

from transport import cost_model

REPO_ROOT = pathlib.Path(__file__).parents[2]
DATA_DIR = REPO_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
EXTERNAL_DIR = DATA_DIR / "external"
OUTPUT_DIR = DATA_DIR / "output"

COUNTRY_LIST_CSV = RAW_DIR / "country_list.csv"
RECONCILIATION_REPORT_JSON = RAW_DIR / "reconciliation_report.json"

# Pickled {graph, nodes, mode_ranges, component_of, hub_type_ranges} for
# build_combined_graph's output, IN REAL KM (no cost-factor scaling baked
# in) - see journey.load_or_build_combined_graph/scale_combined_graph.
# Shared by every product class (config.PRODUCT_CLASSES): each class's cost
# factors are applied in memory on top of this same cached graph, so this
# file does NOT need deleting after changing a MODE_*/URGENCY_*/PRODUCT_CLASSES
# value. Unversioned, same as JOURNEYS_PAIRS_JSONL below: delete manually
# after changing which networks/ports/airports/inland ports go into the
# graph, or a scgraph dataset version, since none of those are auto-detected.
# A cache written before hub_type_ranges existed is missing that key and is
# auto-detected as stale (treated as a cache miss, not a crash).
COMBINED_GRAPH_CACHE_PKL = RAW_DIR / "combined_graph_cache.pkl"

OUTPUT_WIDE_CSV = OUTPUT_DIR / "transport_distances.csv"

WORLD_PORT_INDEX_JSON = EXTERNAL_DIR / "world_port_index.json"
OURAIRPORTS_CSV = EXTERNAL_DIR / "ourairports_airports.csv"

# UN/LOCODE (UNECE), the source for INLAND port connection points (see
# inland_ports.py) - unlike WORLD_PORT_INDEX_JSON (a maritime navigational
# index that structurally excludes real inland river ports: confirmed
# Basel/Duisburg/Mannheim/Strasbourg/Cologne/Vienna/Budapest/Belgrade are
# absent from it entirely), UN/LOCODE assigns codes to trade locations
# generally and has an explicit per-location "port" function flag. Public
# domain (PDDL). Re-fetch per README:
# https://raw.githubusercontent.com/datasets/un-locode/master/data/code-list.csv
UNLOCODE_CSV = EXTERNAL_DIR / "un-locode-code-list.csv"

# scgraph's bundled world_railways geograph (OSM-derived). Validated via
# scripts/spike_rail_graph.py: 787 real connected components (not one
# over-connected blob), zero false positives across known-impossible pairs
# (Darien Gap, UK-IE, Tokyo-Seoul, Havana-Miami, India-China). Observed
# country-centroid snap distances were <150km in all tested cases.
RAIL_DATASET_NAME = "world_railways"

# --- unified multi-modal journey graph ---
# Real network datasets the journey graph is built from. Validated via
# scripts/spike_road_graph.py and scripts/spike_sea_graph.py: world_highways
# has 1198 real components (no false positives across known-impossible
# pairs); marnet is a single connected component (correct - oceans are all
# physically linked) with plausible distances on known shipping lanes.
ROAD_JOURNEY_DATASET_NAME = "world_highways"
SEA_JOURNEY_DATASET_NAME = "marnet"

# marnet contains real, connected edges tracing the Russian Arctic coast
# (Kara -> Laptev -> East Siberian -> Chukchi -> Bering Strait, peaking
# ~78N) - with no ice model, the cheapest-path search happily routes e.g.
# Belgium -> China over the Northern Sea Route. This is a static (non-
# seasonal - nothing else in this pipeline models seasonality) exclusion of
# that route from the sea graph: longitude 60E..180/-180..-170W (wraps the
# antimeridian) and latitude > 68N. Deliberately leaves the Norwegian/
# Barents Sea (lon < 60E - Tromso, Murmansk, Nordkapp) open: the Gulf
# Stream keeps those ice-free year-round in reality even at high latitude.
# This project's own bounding-box judgment call, not sourced from an ice
# chart. See network_graph.exclude_arctic_edges.
ARCTIC_EXCLUSION_LAT_MIN = 68.0
ARCTIC_EXCLUSION_LON_MIN = 60.0  # deg E
ARCTIC_EXCLUSION_LON_MAX = -170.0  # box wraps the antimeridian through to here

# --- generalized cost model (see docs/explanation/generalized-cost.md) ---
# Every mode's edge weight is a real EUR-per-tonne cost (money + time-value-of-
# money): rates and the derived per-km cost are EUR/tonne-km, VOT is
# EUR/tonne-hour, so the generalized cost is EUR PER TONNE (this pipeline has no
# shipment-weight axis anywhere else) - see journey.py's
# "total_cost_eur_per_tonne" field.
#
# The numbers themselves are NOT here: the registry COST_PARAMETERS_CSV is the
# one place to change a cost parameter. One row per dotted key
# ("speed_kmh.sea", "transfer_hours.sea_port", "road_free_hours") with its
# value, plausible range (low/high), unit, source and note; a missing or unknown
# key fails at import. The justification of each number is in
# docs/explanation/generalized-cost.md sec 2.
PARAMS_DIR = DATA_DIR / "params"
COST_PARAMETERS_CSV = PARAMS_DIR / "cost_parameters.csv"
# COST_PARAM_META[key] = {"low", "high", "unit", "source", "note"} of the registry.
DEFAULT_COST_PARAMS, COST_PARAM_META = cost_model.read_params_csv(COST_PARAMETERS_CSV)

# An alternative parameter set for a whole process tree: a CSV of the keys it
# changes (data/params/candidate_*.csv), applied over the registry. Set by
# scripts/run_pipeline.py --params BEFORE this module is imported; an
# environment variable because the pipeline reads the module globals below and
# its Windows workers are spawned, so each one re-imports this module.
COST_PARAMS_ENV = "TRANSPORT_COST_PARAMS"
COST_PARAMS_FILE = os.environ.get(COST_PARAMS_ENV) or None
if COST_PARAMS_FILE:
    DEFAULT_COST_PARAMS = cost_model.read_params_csv(COST_PARAMS_FILE, base=DEFAULT_COST_PARAMS)[0]


def load_cost_params(path):
    """The parameter set of a CSV (full, or only the keys it changes) on top of
    DEFAULT_COST_PARAMS - what the validation scripts' --params takes."""
    return cost_model.read_params_csv(path, base=DEFAULT_COST_PARAMS)[0]


# The parameters by their historical names (read-only views of DEFAULT_COST_PARAMS).
MODE_SPEED_KMH = DEFAULT_COST_PARAMS.speed_kmh
# EUR/tonne-km. air's is the all-in price per tonne-km AT AIR_ANCHOR_KM; the
# marginal per-km rate actually used is derived from it in
# cost_model.mode_money_and_time_per_km, see AIR_FIXED_COST_EUR_PER_TONNE.
MODE_MONEY_PER_TKM = DEFAULT_COST_PARAMS.money_per_tkm

# Air cost per flight leg (landing, handling, ground time; money only, no VOT
# term), EUR/tonne. Every air-air edge in the graph is exactly one flight leg
# (hub-and-spoke, see network_graph.build_air_geograph), so this is a static
# additive edge weight: leg_cost = AIR_FIXED_COST + marginal_rate * km, where
# the marginal rate is chosen so a flight of AIR_ANCHOR_KM still costs exactly
# MODE_MONEY_PER_TKM["air"] * AIR_ANCHOR_KM. The effective per-km cost then
# falls with distance on its own - short air hops stop being the cheapest
# "ferry" (docs/decisions/0013-air-per-flight-cost.md).
AIR_FIXED_COST_EUR_PER_TONNE = DEFAULT_COST_PARAMS.air_fixed_eur_per_tonne
AIR_ANCHOR_KM = DEFAULT_COST_PARAMS.air_anchor_km

# Multiplier added to MODE_MONEY_PER_TKM's money term when temperature ==
# "refrigerated" (0.0 for "ambient").
MODE_REEFER_SURCHARGE = DEFAULT_COST_PARAMS.reefer_surcharge

# EUR/tonne-hour value of time per urgency tier.
URGENCY_VOT_EUR_PER_TONNE_HOUR = DEFAULT_COST_PARAMS.vot_eur_per_tonne_hour

# Hours a shipment is held at a mode-change hub before continuing. hub_type is
# derived from WHERE a hub physically is (a real seaport vs not), not which two
# modes are transferring there - see journey._compute_hub_type_ranges. This
# "any hub at a seaport pays the slow rate regardless of which two modes cross
# there" simplification was a deliberate choice: it's the only version that can
# be baked into static graph edge weights, so the router can actually route
# around expensive port transfers.
#
# "ferry_terminal" is a Ro-Ro terminal (ferry.py): a truck drives on, there is no
# customs or container handling, so hours instead of days. It is charged per
# TERMINAL (loading and unloading each), so a crossing pays it twice; one number
# on purpose (docs/decisions/0021-ro-ro-ferry-mode.md).
TRANSFER_TIME_HOURS = DEFAULT_COST_PARAMS.transfer_hours

# Road rest time (EU 561/2006-style driving limits, in spirit): one continuous
# road run - a maximal stretch of road edges, approach edges included, ended by
# any other mode - is priced at MODE_SPEED_KMH["road"] for its first
# ROAD_FREE_HOURS of driving, then at that speed x ROAD_LONG_HAUL_SPEED_FACTOR
# (rest breaks, second driver shifts). Only the time-value term changes; money
# per tonne-km does not. Path-dependent, so it cannot be a static edge weight:
# the graph is priced at the long-haul rate and journey.py rebates the free
# distance on the chosen route (see cost_model.build_class_bundle and
# journey.road_free_rebate).
ROAD_FREE_HOURS = DEFAULT_COST_PARAMS.road_free_hours
ROAD_LONG_HAUL_SPEED_FACTOR = DEFAULT_COST_PARAMS.road_long_haul_speed_factor

TEMPERATURES = ("ambient", "refrigerated")
URGENCIES = cost_model.URGENCIES


# 6 classes - the full urgency x temperature cross product, e.g.
# "slow_ambient", "fast_refrigerated". All 6 are peers: no class is a
# privileged "default" written to its own untagged output file - every
# run's output carries an explicit product_class column (see postprocess.py).
PRODUCT_CLASSES = {
    f"{urgency}_{temperature}": cost_model.build_class_bundle(DEFAULT_COST_PARAMS, urgency, temperature)
    for urgency in URGENCIES for temperature in TEMPERATURES
}
# Used when cost_factors=None (role legs, which don't take a product-class
# parameter yet, journey.COST_FACTORS, and the --product-class CLI default) -
# ordinary urgency, no refrigeration: the natural "no class specified" case.
DEFAULT_PRODUCT_CLASS = "medium_ambient"

# Which PRODUCT_CLASSES entry routes each crop's cultivation leg in
# scripts/plot_product_journey_figure.py - scoped to the 4 crops that script
# actually uses today (CROPGRIDS has 173 crop layers; mapping the rest is
# out of scope until per-crop cultivation itself is - see ROADMAP.md). This
# project's own judgment call per crop, same "flagged, tunable" style as the
# generalized-cost parameters themselves - not derived from real freight data.
CROP_PRODUCT_CLASSES = {
    # green (unroasted) coffee beans keep for months, shipped as general
    # cargo - not perishable, but a higher-value commodity than grain with
    # some real market-timing sensitivity, so "medium" not "slow".
    "coffee": "medium_ambient",
    # dried cocoa beans: a classic bulk agricultural commodity (like grain),
    # doesn't spoil, shipped in bulk/general cargo - near-zero time value.
    "cocoa": "slow_ambient",
    # fresh oranges (this preset routes the RAW fruit, not juice/FCOJ) are
    # genuinely perishable citrus - the one crop here that should actually
    # show fresh/refrigerated routing behavior.
    "orange": "fast_refrigerated",
    # raw cotton fiber: not perishable at all, classic non-time-sensitive
    # bulk commodity (baled, no refrigeration, no urgency).
    "cotton": "slow_ambient",
}

# Secondary hubs (Small ports, medium airports) are only added where no
# primary hub (Major/Minor port, large airport) is nearby - or their country
# has no primary hub at all. See ports.py / airports.py. Measured on the real
# data: ~290 of 977 Small ports and ~851 of 4,107 medium airports qualify.
PORT_SECONDARY_MIN_KM = 200
AIRPORT_SECONDARY_MIN_KM = 300

# Drop a Minor port if a Major port ANYWHERE (not scoped to the same
# country - ports cluster around shared estuaries/coastlines that straddle
# borders) is within this radius (Rotterdam NL Major vs Dordrecht NL Minor,
# 14.7 km; Antwerpen BE Major vs Terneuzen BE Minor, 43.0 km - both kept
# unconditionally before this rule, so the router picked between them on a
# marginal road-km difference, essentially arbitrarily). Deliberately
# SMALLER than PORT_SECONDARY_MIN_KM (200 km, the Small-near-primary rule):
# a Minor port is itself a real second-tier hub, so pruning it should be
# conservative. NOT unified with PORT_SECONDARY_MIN_KM - kept as its own
# constant/rule. See ports._dedup_minor_ports_near_major.
PORT_MINOR_DEDUP_RADIUS_KM = 100

# How close a UN/LOCODE port-flagged location must be to a node of the
# (already ORD_FLOW-filtered) waterway network to count as river/canal-
# connected, not just "has a port function" (UN/LOCODE's Function flag
# alone doesn't distinguish sea vs. river ports - confirmed on real data).
# Deliberately tight (cities are localized, unlike PORT_MINOR_DEDUP_RADIUS_KM's
# 100km for coastal clusters) - UN/LOCODE coordinates are only ~1-2km
# precise (minute-level: "4230N 00131E"), so this also has to absorb that
# imprecision. Starting value - see inland_ports.py / docs/decisions/0010-inland-waterway-and-unlocode.md.
INLAND_PORT_SNAP_KM = 15

# Air is hub-and-spoke: large airports form a complete graph (the hubs); each
# added medium airport (spoke) links only to its nearest AIR_SPOKE_LINKS hubs.
# A complete graph over all ~5,280 airports was ~27.9M edges and made a single
# per-origin shortest-path tree take ~67s instead of ~3s.
AIR_SPOKE_LINKS = 3

# Every country / role / per-crop point is snapped onto the nearest ROAD node of
# the main network when its nearest node of ANY mode is not one (journey.snap_point):
# a point that lands on an isolated rail or river fragment otherwise escapes it by
# a short flight or a thousands-of-km river run (Georgia, Angola, Kyrgyzstan,
# Guinea, Mali). Beyond this straight-line distance the snap is refused, so a
# genuinely remote point is never teleported onto the network; it is also the cap
# of the no_path road retry (journey_for_pair_with_road_fallback). Measured on
# the 246 centroids: 25 km -> 29 countries switch, 50 -> 48, 100 -> 64, 150 -> 69,
# 200 -> 72 (200 also rescues Botswana, Turkmenistan, Mongolia, Australia, Sudan).
MAX_SNAP_APPROACH_KM = 200
# Area guard on that cap, so a tiny island's point cannot snap across the water
# to a road node on a neighbouring island: cap = min(MAX_SNAP_APPROACH_KM,
# max(SNAP_MIN_KM, SNAP_AREA_FACTOR * sqrt(area_km2))). On the 246 centroids it
# excludes exactly Bonaire (road 125 km) and the British Virgin Islands (113 km).
SNAP_MIN_KM = 25
SNAP_AREA_FACTOR = 2.0
# scgraph's merge circuity for the connector (hub -> network) edges. The approach
# leg from a point to its snapped node is priced with the same factor, at the
# short-haul road rate (a point's approach is road, whatever mode the node is).
CONNECTOR_CIRCUITY = 1.2
# An approach shorter than this is priced and counted in road_km but not written
# into the mode sequence (a 300 m hop to a port is not a "road" leg worth listing).
APPROACH_SEQUENCE_MIN_KM = 1.0

# Longest straight-line km a hub connector (port / airport / inland port) may reach
# to join a network of each mode. scgraph's merge joins every hub to the nearest
# node of every network however far, which made an island port a phantom "rail"
# or "road" ferry: Hawaii -> San Francisco 4,472 km of rail, Iceland's port to a
# rail node 1,200 km away, Wuhan and Manaus joined to the sea 800-1,400 km away.
# Edges over the cap are deleted after the merges (journey.prune_long_connector_edges).
# Starting values from the measured edge lengths: road 150 (49 of 3,367 edges over,
# no port loses road access except on AQ, CX, FK, FM, GL, MP, SH, VU), rail 50
# (182 of 1,610), waterway 25 (about 410 of 2,895; inland ports are within
# INLAND_PORT_SNAP_KM of the network by construction), sea 250 (about 80 of 769;
# the sea network is coarse, so coastal ports can legitimately sit 100+ km from a
# node). Air connector edges are 0 km and never pruned. The graph cache stores the
# caps it was built with and is rebuilt or upgraded when they differ.
HUB_CONNECT_MAX_KM = {"road": 150, "rail": 50, "waterway": 25, "sea": 250}

# --- Ro-Ro ferry mode (see ferry.py, docs/decisions/0021-ro-ro-ferry-mode.md) ---
# Curated freight ferry links (like NAVIGABLE_RIVERS_CSV): terminals and sailing km.
FERRY_ROUTES_CSV = RAW_DIR / "ferry_routes.csv"
# Which tiers of the CSV enter the graph: 1 = essential freight links, 2 = secondary.
# Drop 2 for a lean network.
FERRY_TIERS = (1, 2)
# Sailing km = great-circle km x this, for a link whose CSV row gives no km.
FERRY_CIRCUITY = 1.10
# A ferry terminal joins the nearest ROAD node of a real road network only within this
# straight-line km; a terminal with none in reach is dropped with its links, with a warning.
# world_highways is a coarse (major-highway) network: at 25 km the first real-graph run
# dropped Holyhead (30 km), Gedser (46), Roedby (33), Grenaa (26) and Swinoujscie (25),
# all real freight terminals on minor roads; 50 keeps them (tighter than HUB_CONNECT_MAX_KM["road"]).
FERRY_ROAD_CONNECT_MAX_KM = 50
# "A real road network" = a road-only connected component of at least this many nodes. The
# nearest road node of 26 of the 120 terminals was on a port stub of 4-26 nodes (Tunis,
# Harwich, Trelleborg, Civitavecchia, Travemuende ...), joined to the rest of its country only
# through a port hub: a truck at such a terminal pays the 96 h port hold to reach the
# highways, and Tunisia -> Italy went by road to Algiers. 30 skips every stub seen and keeps
# every real island network (Malta 169, Iceland 47); Torshavn (Faroe, 36 nodes far away) is
# the one terminal left with nothing in reach.
FERRY_MIN_ROAD_COMPONENT_NODES = 30
# A ferry sails over water: each link follows the shortest path over the sea network
# (SEA_JOURNEY_DATASET_NAME) between the two terminals' nearest sea nodes, instead of one
# straight chord that may cross land. A terminal farther than this from a usable sea node
# keeps the straight edge (with a warning). The sea network is coarse, hence the loose cap.
FERRY_SEA_SNAP_MAX_KM = 100
# A sea path more than this many times the great circle is taken as the wrong basin or a
# strait the network does not cross; the link keeps the straight edge (with a warning).
FERRY_SEA_MAX_DETOUR = 2.5

# --- raster inputs for role-specific representative points (see rasters.py) ---
# Raw downloads (gitignored, re-fetch per README). Each role's weight grid is
# resampled onto ONE common 0.05 deg WGS84 grid (CROPGRIDS' native grid).
RASTER_GRID_DEG = 0.05
CROPGRIDS_ZIP = EXTERNAL_DIR / "CROPGRIDSv1.08_NC_maps.zip"
POPULATION_ZIP = EXTERNAL_DIR / "GHS_POP_E2020_GLOBE_R2023A_4326_30ss_V1_0.zip"
NONRES_BUILT_ZIP = EXTERNAL_DIR / "EMC_BUILT_S_NRES_E2022_GLOBE_R2025A_4326_30ss_V1_0.zip"
# Natural Earth map units, NOT geoBoundaries CGAZ: CGAZ merges overseas
# territories into their parent (its FRA polygon spans -178..172 deg lon, so
# France's "within-country" distances would include Reunion/French Polynesia)
# and has no polygon for 49 of our 246 countries; map units cover all 246 via
# ISO_A2_EH and keep the territories separate. Public domain.
COUNTRY_BOUNDARIES_ZIP = EXTERNAL_DIR / "boundaries" / "ne_10m_admin_0_map_units.zip"
EXTRACTED_DIR = EXTERNAL_DIR / "extracted"
# CROPGRIDS variable summed over the 173 crops: harvested area (ha), so a
# double-cropped hectare counts twice (it yields two harvests to transport);
# `croparea` would be the physical footprint. Totals (Spike A): harvarea 1.447
# Bha, croparea 1.389 Bha, both consistent with FAOSTAT.
CROPGRIDS_VARIABLE = "harvarea"
ROLE_GRIDS_NPZ = EXTRACTED_DIR / "role_grids_0p05.npz"

# --- inland waterway mode (see waterway.py) ---
# HydroRIVERS v1.0 (WWF/HydroSHEDS) global river network - drives the
# inland waterway mode. Raw zip already in data/external/ (gitignored,
# ~1.3 GB): https://www.hydrosheds.org/products/hydrorivers
HYDRORIVERS_ZIP = EXTERNAL_DIR / "HydroRIVERS_v10_shp.zip"
HYDRORIVERS_SHP = EXTRACTED_DIR / "HydroRIVERS_v10_shp" / "HydroRIVERS_v10.shp"
# Cached filtered GeoJSON - the expensive step (reading the global
# shapefile) done ONCE. Unversioned, like COMBINED_GRAPH_CACHE_PKL: delete
# manually after changing WATERWAY_MAX_ORD_FLOW.
WATERWAY_FILTERED_GEOJSON = EXTRACTED_DIR / "hydrorivers_filtered.geojson"
# ORD_FLOW (HydroRIVERS' logarithmic discharge-based size class, 1 =
# discharge >= 100,000 m3/s down to 10 = <0.001 m3/s) threshold for
# "plausibly barge-navigable for freight" - a global stream-order proxy
# (this project's explicit choice over curating specific named river
# systems), not a curated navigable-river list.
#
# NOT ORD_CLAS: despite the name, ORD_CLAS is NOT a size class - per
# HydroRIVERS' own tech doc, it is a topological "which branch" indicator
# (class 1 = the single main-stem path of a basin from mouth all the way to
# its source, however small that source stream is; class 2 = tributaries of
# a class-1 river; etc.), confirmed by inspecting the real data: class 1 has
# 695k reaches with discharge from 0 to 2630 m3/s (the whole Amazon main
# stem, headwaters included, is "class 1"). An earlier version of this
# threshold used ORD_CLAS<=3 and mistakenly kept 4.4M of 8.48M reaches
# (over half the planet's rivers) before this was caught. ORD_FLOW is the
# actual per-reach discharge class and behaves as expected: 360 reaches at
# ORD_FLOW=1 (>=100,000 m3/s - Amazon/Congo-mouth scale) growing to millions
# at ORD_FLOW=9-10 (headwater trickles).
#
# Threshold chosen by checking real discharge stats per ORD_FLOW class
# against known navigable rivers: ORD_FLOW<=4 (discharge >= 100 m3/s) keeps
# 273,191 of 8,477,883 reaches and comfortably covers the Rhine (~1,000-2,300
# m3/s, class 3), Danube (~1,900-6,500 m3/s, class 3), Mississippi
# (~5,000-17,000 m3/s, class 2-3) and Amazon (~171,000 m3/s, class 1) at
# their commercially-navigable stretches, while excluding minor streams.
# Still a proxy, not a curated navigable-river list - keeps some
# non-navigable stretches (rapids, waterfalls) since HydroRIVERS has no
# navigability flag, and the 100 m3/s cutoff is this project's own judgment
# call, not derived from an authoritative navigability source. Spot-check
# with scripts/spike_waterway_graph.py before relying on it further.
WATERWAY_MAX_ORD_FLOW = 4
# Which HydroRIVERS reaches become the waterway network:
#   "whitelist" - only reaches of the river systems listed in NAVIGABLE_RIVERS_CSV
#                 (each up to its own max_ord_flow): rivers with real commercial
#                 inland shipping. The discharge class alone cannot separate them:
#                 the Niger and Syr Darya (ORD_FLOW 4, ~600-750 m3/s) pass a filter
#                 that also has to keep the Main, Neckar and Oder, and a network of
#                 every such river let points snapped onto the Niger, Congo or Syr
#                 Darya run thousands of km by "barge".
#   "discharge" - the ORD_FLOW <= WATERWAY_MAX_ORD_FLOW filter above (the old network).
WATERWAY_SELECTION = "whitelist"
# Curated list of navigable river systems (see waterway.load_navigable_rivers).
NAVIGABLE_RIVERS_CSV = RAW_DIR / "navigable_rivers.csv"
# Cached whitelist-filtered GeoJSON; the file name gets the whitelist's hash appended
# (waterway.selection_fingerprint), so editing NAVIGABLE_RIVERS_CSV builds a new one.
WATERWAY_NAVIGABLE_GEOJSON = EXTRACTED_DIR / "hydrorivers_navigable.geojson"
# GeoGraph.load_from_geojson's own coordinate-rounding / simplification
# knobs, passed explicitly rather than relying on scgraph's defaults.
# precision=4 (~11m); pct_to_keep=30 aggressively simplifies each reach's
# interior points - fine for a km-level routing proxy, and bounds graph
# build time/size (filter/simplify BEFORE the expensive step - see
# rasters.py's tif_alignment/block_sum for the same lesson learned once
# already on the raster inputs).
WATERWAY_GEOJSON_PRECISION = 4
WATERWAY_GEOJSON_PCT_TO_KEEP = 30

# Derived, committed outputs of the "points" stage (country_points.py).
COUNTRY_ROLE_POINTS_CSV = RAW_DIR / "country_role_points.csv"
WITHIN_COUNTRY_DISTANCES_CSV = RAW_DIR / "within_country_distances.csv"

# Per-crop cultivation points (one medoid per (country, crop), all ~173
# CROPGRIDS crops - see country_points.compute_cultivation_by_crop_table),
# kept as separate files from the two above rather than overloading their
# schema - this project's existing convention for adding a new dimension
# (see CLASS_JOURNEYS_* vs ROLE_JOURNEYS_* below). NOT auto-generated by any
# pipeline stage yet - see scripts/compute_cultivation_by_crop.py.
CULTIVATION_POINTS_BY_CROP_CSV = RAW_DIR / "cultivation_points_by_crop.csv"
WITHIN_COUNTRY_BY_CROP_CSV = RAW_DIR / "within_country_distances_by_crop.csv"

# Weighted draws per (country, role): the medoid is chosen among the first
# POINT_MEDOID_CANDIDATES of them (candidates x draws distance matrix), and the
# within-country mean uses all POINT_SAMPLE_SIZE x POINT_SAMPLE_SIZE pairs.
# Seeded per (country, role) so the committed CSVs are reproducible.
POINT_SAMPLE_SIZE = 3000
POINT_MEDOID_CANDIDATES = 1000
POINT_SAMPLE_SEED = 20260921
# A role with fewer weighted 0.05 deg cells than this in a country falls back
# to the centroid (points) / disk formula (within) - too few cells to say
# anything the centroid doesn't (Monaco, small islands).
POINT_MIN_WEIGHTED_CELLS = 5
# Great-circle -> road km for within-country legs. Calibrated in
# scripts/spike_role_points_check.py: median graph-journey km / great-circle km
# = 1.256 over 178 random within-country pairs (road/rail-only routes) in 15
# large land-connected countries (per-country medians 1.13-1.45; DR Congo 2.34
# is an outlier from its sparse network).
ROAD_CIRCUITY = 1.25
# Soft cap on the road km of a within-country leg (after ROAD_CIRCUITY):
# d = x / (1 + (x / CAP) ** SHARPNESS) ** (1 / SHARPNESS), a smooth minimum of
# x and CAP. Below ~200 km it is the identity (BE 109 -> 109); large countries
# converge to CAP (US 2,042 -> 500). Applied in postprocess after routing, so
# it is not a cost parameter: changing it leaves the checkpoints valid
# (decision 0026).
WITHIN_COUNTRY_CAP_KM = 500
WITHIN_COUNTRY_CAP_SHARPNESS = 4

# Role legs that get their own between-country journeys, as (from_role,
# to_role). A leg between two different roles has ONE journey per ordered
# country pair a != b; a same-role leg (P->P) one per unordered pair, since the
# graph is undirected (journey.role_leg_pairs). For the same reason P->C is not
# computed: it is C->P transposed (postprocess).
ROLE_LEGS = (
    ("cultivation", "processing"),
    ("processing", "consumption"),
    ("cultivation", "consumption"),
    ("processing", "processing"),
)
# Separate checkpoint/raw files per product class (and from the centroid run's),
# so runs never mix keys or cost numbers. One shared long-format output CSV,
# tagged with product_class like OUTPUT_CLASS_CSV.
CLASS_ROLE_JOURNEYS_PAIRS_JSONL = {c: RAW_DIR / f"journeys_role_pairs_{c}.jsonl" for c in PRODUCT_CLASSES}
CLASS_ROLE_JOURNEYS_RAW_JSON = {c: RAW_DIR / f"journeys_role_raw_{c}.json" for c in PRODUCT_CLASSES}
OUTPUT_ROLE_CSV = OUTPUT_DIR / "transport_distances_by_role.csv"

# Per-crop role run (--legs roles --cultivation by-crop): only the legs that
# ORIGINATE at a crop-specific cultivation point are routed - processing ->
# consumption doesn't involve a crop (it's in OUTPUT_ROLE_CSV already) and
# P->C is C->P read backwards. Checkpoints are one JSONL per ORIGIN COUNTRY
# in CROP_ROLE_JOURNEYS_DIR (the whole run is ~21M pairs, far too big for one
# checkpoint/resume-key set - see journey.compute_all_journeys' sharded mode),
# and the output is one CSV per crop in OUTPUT_ROLE_CROP_DIR (~181k rows each).
# Both are gitignored: multi-GB, regenerable.
CROP_ROLE_LEGS = (("cultivation", "processing"), ("cultivation", "consumption"))
CROP_ROLE_JOURNEYS_DIR = RAW_DIR / "journeys_role_crop"
OUTPUT_ROLE_CROP_DIR = OUTPUT_DIR / "transport_distances_by_role_crop"

# No per-class graph cache: every class shares COMBINED_GRAPH_CACHE_PKL's
# real-km graph and applies its own cost factors in memory on top of it
# (journey.load_or_build_combined_graph/scale_combined_graph) - see the
# implementation plan for why this is exactly equivalent to, and far cheaper
# than, building a separate scaled graph per class from scratch.

# Separate checkpoint/raw files per class - never mix keys across classes -
# feeding one shared long-format output CSV. Mirrors ROLE_JOURNEYS_PAIRS_JSONL
# / ROLE_JOURNEYS_RAW_JSON / OUTPUT_ROLE_CSV above exactly. All 6 classes are
# peers here (including DEFAULT_PRODUCT_CLASS) - there is no separate
# untagged top-level file for one privileged class.
CLASS_JOURNEYS_PAIRS_JSONL = {c: RAW_DIR / f"journeys_pairs_{c}.jsonl" for c in PRODUCT_CLASSES}
CLASS_JOURNEYS_RAW_JSON = {c: RAW_DIR / f"journeys_raw_{c}.json" for c in PRODUCT_CLASSES}
OUTPUT_CLASS_CSV = OUTPUT_DIR / "transport_distances_by_class.csv"

JOURNEYS_PAIRS_JSONL = RAW_DIR / "journeys_pairs.jsonl"
JOURNEYS_RAW_JSON = RAW_DIR / "journeys_raw.json"
FAILED_JOURNEY_PAIRS_LOG = RAW_DIR / "failed_journey_pairs.log"

# Overwritten at the end of every journey.compute_all_journeys call with that
# run's timing (elapsed seconds, pairs computed, worker count, checkpoint
# coverage) - lets you check how long the last run took after the fact, or
# via scripts/check_journey_progress.py, without having watched it live.
JOURNEY_RUN_STATS_JSON = RAW_DIR / "journey_run_stats.json"

# Number of journeys_pairs.jsonl records buffered before a single write+flush,
# instead of flushing after every record - this repo lives in a OneDrive-
# synced folder, which can add real per-write latency beyond a plain local
# disk. Safe to lose a partial buffer on a crash: --resume skips only
# already-*written* keys, so any unflushed pairs are simply recomputed.
CHECKPOINT_BATCH_SIZE = 200

# air distance is longer than geodesic distance so we apply a circuity factor
# from https://www.plancarbonegeneral.com/approches-sectorielles/produit-generique/fret-amont-et-aval
AIR_CIRCUITY_FACTOR = 1.05

# Self-distance (intra-country domestic transport) is computed per country
# from its land area, modeling the country as a circular disk: the mean
# distance between two uniformly-random points in a disk of area A is
# r = sqrt(A/pi); mean = (128/(45*pi)) * r ~= 0.9054 * r ~= 0.5108 * sqrt(A).
# Applied identically to road/air/rail; sea self-distance stays None (no
# domestic sea leg modeled). See postprocess.compute_self_distance.
SELF_DISTANCE_DISK_COEFFICIENT = 0.5108

# Fallback self-distance used only if a country's area is unavailable even
# after MANUAL_AREAS backfill (should not happen for the current 246-country
# list).
SELF_DISTANCE_FALLBACK = {"road": 500, "sea": None, "air": 500, "rail": 500}

# countryinfo has an entry (name, ISO codes) for these but no `latlng`
# centroid. Approximate geographic centroids supplied manually (lat, lon) so
# these aren't silently dropped from the matrix - all are real, populated
# trade partners. Deliberately NOT covering AQ (Antarctica), BV (Bouvet
# Island) or UM (US Minor Outlying Islands): uninhabited/no meaningful trade
# relevance, left skipped.
MANUAL_CENTROIDS = {
    "AX": (60.1785, 19.9156),  # Aland Islands
    "BL": (17.9000, -62.8333),  # Saint Barthelemy
    "BQ": (12.1784, -68.2385),  # Bonaire, Sint Eustatius and Saba
    "CW": (12.1696, -68.9900),  # Curacao
    "MF": (18.0708, -63.0501),  # Saint Martin (French part)
    "PS": (31.9522, 35.2332),  # Palestine
    "SX": (18.0425, -63.0548),  # Sint Maarten (Dutch part)
    "TC": (21.6940, -71.7979),  # Turks and Caicos Islands
    "VG": (18.4207, -64.6399),  # British Virgin Islands
    "VI": (18.3358, -64.8963),  # US Virgin Islands
}

# countryinfo's .info()["area"] is missing for these 18 codes (a different,
# only partially-overlapping set from MANUAL_CENTROIDS above - e.g. GP/GF/
# MQ/YT/RE have centroids fine, just no area). Approximate land area in km^2,
# sourced from Wikipedia country/territory infoboxes.
MANUAL_AREAS = {
    "AX": 1580,  # Aland Islands
    "BQ": 328,  # Bonaire, Sint Eustatius and Saba
    "BL": 21,  # Saint Barthelemy
    "CW": 444,  # Curacao
    "GP": 1628,  # Guadeloupe
    "GF": 83534,  # French Guiana
    "MF": 53,  # Saint Martin (French part)
    "MQ": 1128,  # Martinique
    "YT": 374,  # Mayotte
    "PS": 6020,  # Palestine
    "RE": 2512,  # Reunion
    "GS": 3903,  # South Georgia and South Sandwich Islands
    "SH": 394,  # Saint Helena, Ascension and Tristan da Cunha
    "SJ": 61399,  # Svalbard and Jan Mayen
    "SX": 34,  # Sint Maarten (Dutch part)
    "TC": 948,  # Turks and Caicos Islands
    "VG": 151,  # British Virgin Islands
    "VI": 347,  # US Virgin Islands
}
