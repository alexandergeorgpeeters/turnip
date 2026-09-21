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

# Secondary hubs (Small ports, medium airports) are only added where no
# primary hub (Major/Minor port, large airport) is nearby - or their country
# has no primary hub at all. See ports.py / airports.py. Measured on the real
# data: ~290 of 977 Small ports and ~851 of 4,107 medium airports qualify.
PORT_SECONDARY_MIN_KM = 200
AIRPORT_SECONDARY_MIN_KM = 300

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
