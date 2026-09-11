"""Constants for the distance pipeline, ported from Ecobalyse's
data/common/distances/compute_distances.py (MTES-MCT/ecobalyse, MIT license).
"""

import pathlib

REPO_ROOT = pathlib.Path(__file__).parents[2]
DATA_DIR = REPO_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
EXTERNAL_DIR = DATA_DIR / "external"
OUTPUT_DIR = DATA_DIR / "output"

COUNTRY_LIST_CSV = RAW_DIR / "country_list.csv"
RECONCILIATION_REPORT_JSON = RAW_DIR / "reconciliation_report.json"
DISTANCES_PAIRS_JSONL = RAW_DIR / "distances_pairs.jsonl"
DISTANCES_RAW_JSON = RAW_DIR / "distances_raw.json"
FAILED_SEA_PAIRS_LOG = RAW_DIR / "failed_sea_pairs.log"

OUTPUT_WIDE_CSV = OUTPUT_DIR / "transport_distances.csv"
OUTPUT_LONG_CSV = OUTPUT_DIR / "transport_distances_long.csv"

ECOBALYSE_TRANSPORTS_JSON = EXTERNAL_DIR / "transports.json"
WORLD_PORT_INDEX_JSON = EXTERNAL_DIR / "world_port_index.json"
OURAIRPORTS_CSV = EXTERNAL_DIR / "ourairports_airports.csv"

# scgraph's bundled world_railways geograph (OSM-derived). Validated via
# scripts/spike_rail_graph.py: 787 real connected components (not one
# over-connected blob), zero false positives across known-impossible pairs
# (Darien Gap, UK-IE, Tokyo-Seoul, Havana-Miami, India-China). Observed
# country-centroid snap distances were <150km in all tested cases.
RAIL_DATASET_NAME = "world_railways"
RAIL_MAX_SNAP_KM = 200

# Curated post-hoc null-outs for routed rail connections found to be bogus
# (e.g. a snap that lands in the "right" component but represents a
# real-world gap scgraph's data doesn't capture). Empty after the spike
# found no false positives - populate only if one is found later. Unlike
# CONNECTIVITY_ADD/CUT_EDGES (which edit a land-border adjacency graph),
# these are applied as a post-hoc override on the routed result, since rail
# connectivity comes from scgraph's own network graph, not our adjacency
# model.
RAIL_CUT_EDGES = []

FAILED_RAIL_PAIRS_LOG = RAW_DIR / "failed_rail_pairs.log"

# --- unified multi-modal journey graph ---
# Real network datasets used for the journey graph specifically (separate
# from the simplified road model in road_graph.py and the searoute package
# used for the standalone sea_km candidate column, both of which stay
# untouched). Validated via scripts/spike_road_graph.py and
# scripts/spike_sea_graph.py: world_highways has 1198 real components (no
# false positives across known-impossible pairs); marnet is a single
# connected component (correct - oceans are all physically linked) with
# plausible distances on known shipping lanes.
ROAD_JOURNEY_DATASET_NAME = "world_highways"
SEA_JOURNEY_DATASET_NAME = "marnet"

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

JOURNEYS_PAIRS_JSONL = RAW_DIR / "journeys_pairs.jsonl"
JOURNEYS_RAW_JSON = RAW_DIR / "journeys_raw.json"
FAILED_JOURNEY_PAIRS_LOG = RAW_DIR / "failed_journey_pairs.log"

# road and air distance is longer than geodesic distance so we apply a circuity factor
# from https://www.plancarbonegeneral.com/approches-sectorielles/produit-generique/fret-amont-et-aval
ROAD_CIRCUITY_FACTOR = 1.21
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
# list). Ported from Ecobalyse's original flat constant.
SELF_DISTANCE_FALLBACK = {"road": 500, "sea": None, "air": 500, "rail": 500}

# Supplementary edges added because even if some countries are separated by
# water, transport is possible by short ferry.
CONNECTIVITY_ADD_EDGES = [
    ("ES", "MA"),  # Gibraltar strait ferry
]

# Edges removed because a land border exists on paper but no through road
# route does.
CONNECTIVITY_CUT_EDGES = [
    ("FR", "BR"),  # French Guiana land border, not a mainland-France road route
    ("FR", "SR"),  # French Guiana - Suriname, idem
    ("PA", "CO"),  # Darien Gap: no road between North and South America
]

# Ecobalyse-inherited limitation: no other real-world ferry connections
# (UK-IE, JP-KR, LK-IN, etc.) are modeled. Islands/archipelago states without
# a curated override above will get road=null to every other country.

# countryinfo has an entry (name, ISO codes, borders) for these but no
# `latlng` centroid. Approximate geographic centroids supplied manually
# (lat, lon) so these aren't silently dropped from the matrix - all are real,
# populated trade partners. Deliberately NOT covering AQ (Antarctica), BV
# (Bouvet Island) or UM (US Minor Outlying Islands): uninhabited/no
# meaningful trade relevance, left skipped.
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
