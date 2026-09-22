"""Constants for the transport journey pipeline."""

import pathlib

REPO_ROOT = pathlib.Path(__file__).parents[2]
DATA_DIR = REPO_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
EXTERNAL_DIR = DATA_DIR / "external"
OUTPUT_DIR = DATA_DIR / "output"

COUNTRY_LIST_CSV = RAW_DIR / "country_list.csv"
RECONCILIATION_REPORT_JSON = RAW_DIR / "reconciliation_report.json"

# Pickled {graph, nodes, mode_ranges, component_of} for build_combined_graph's
# output - see journey.load_or_build_combined_graph. Unversioned, same as
# JOURNEYS_PAIRS_JSONL below: delete manually after changing one of this
# file's *_COST_FACTOR values or a scgraph dataset version, since neither is
# auto-detected.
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

# Relative cost-per-km factors (road = 1.0 baseline) used to bias the
# combined-graph shortest-path search toward realistic mode preference,
# not just minimum physical distance.
ROAD_COST_FACTOR = 1.0
# Derived exactly from the existing "prefer rail iff rail_km <= 1.5 * road_km"
# rule: 0.667 * rail_km <= 1.0 * road_km  <=>  rail_km <= 1.5 * road_km.
RAIL_COST_FACTOR = 1 / 1.5
# Illustrative default within the user-specified 0.2-0.3 range, reflecting
# sea freight's real-world cheap $/tonne-km economics. Tunable.
SEA_COST_FACTOR = 0.25
# This project's own proposal (not user-specified) reflecting air freight's
# real-world cost premium, so the search only picks air when nothing
# cheaper reaches the destination. Flagged for confirmation - see plan.
AIR_COST_FACTOR = 4.0
# Placement relative to the other modes: cheaper than rail (barge bulk-
# freight economics are close to rail's, often better for genuinely bulky
# cargo), not as cheap as deep-sea shipping (smaller vessels, lock delays,
# less economy of scale). This project's own unconfirmed guess, flagged the
# same way as AIR_COST_FACTOR above. Tunable alongside the other cost
# factors. See waterway.py / network_graph.load_waterway_geograph.
WATERWAY_COST_FACTOR = 0.4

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
# imprecision. Starting value - see inland_ports.py / ROADMAP.md.
INLAND_PORT_SNAP_KM = 15

# Air is hub-and-spoke: large airports form a complete graph (the hubs); each
# added medium airport (spoke) links only to its nearest AIR_SPOKE_LINKS hubs.
# A complete graph over all ~5,280 airports was ~27.9M edges and made a single
# per-origin shortest-path tree take ~67s instead of ~3s.
AIR_SPOKE_LINKS = 3

# A centroid that snaps onto an isolated network fragment is retried on the
# nearest road node of the main network (journey_for_pair_with_road_fallback).
# Beyond this straight-line distance the retry is refused, so a genuinely
# remote point is never teleported onto the network. Observed real cases:
# 3.8-60 km.
MAX_SNAP_APPROACH_KM = 150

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

# Role legs that get their own between-country journeys, as (from_role,
# to_role) with ONE journey per ordered country pair a != b. The graph is
# undirected, so P->C is not computed: it is C->P transposed (postprocess).
ROLE_LEGS = (
    ("cultivation", "processing"),
    ("processing", "consumption"),
    ("cultivation", "consumption"),
)
# Separate checkpoint/raw files from the centroid run's, so the two runs never
# mix keys and the committed centroid output stays reproducible.
ROLE_JOURNEYS_PAIRS_JSONL = RAW_DIR / "journeys_role_pairs.jsonl"
ROLE_JOURNEYS_RAW_JSON = RAW_DIR / "journeys_role_raw.json"
OUTPUT_ROLE_CSV = OUTPUT_DIR / "transport_distances_by_role.csv"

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
