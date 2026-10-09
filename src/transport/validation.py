"""Score the model's modal choice against observed trade (docs/explanation/validation.md).

Pure helpers, no I/O beyond the small history and corridor files, no heavy imports:
`observed.py` gives the reference lanes (partner, declaring state, product class, tonnes per
mode); this module gives the model's predicted arrival mode for each lane, from the committed
CSV or from live routing, and scores the two against each other.

The model returns one journey per pair, so it can only name a dominant mode; the score is
therefore the tonne-weighted share of lanes where that mode is the observed dominant one,
plus the predicted against observed share of tonnes per mode. A lane that is 50/50 in reality
cannot be "right", which caps agreement; the shares show whether the model is biased.

Ro-Ro ferries need one exception. Comext has no ferry code: a lorry crossing on a ferry is
reported as road or as sea depending on the lane and the member state (accompanied vehicle or
unaccompanied trailer: GB to IE normal goods are 51% sea and 49% road, GB to NL 62% sea, GB to
FR 69% road). A route whose crossing is a substantial part of the trip is therefore predicted as
"ferry" and agrees with an observed dominant mode of road OR sea; every other mode must match
exactly. The strict score (ferry counted as road) is kept beside it in `agree_strict_tonnes_%`.
"""

import csv
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from transport import cost_model, observed

LAND_MODES = ("road", "rail", "waterway")
# A route is a ferry route (predicted "ferry") when the ferry is at least this share of its km and
# no sea or air leg decides the arrival: a Sahara truck run that ends with a 830 km ferry is a road
# route, Dover-Calais or Holyhead-Dublin (half the trip or more) is a ferry route. A judgment call.
FERRY_LANE_MIN_SHARE = 0.25
# Comext modes a ferry route is credited with: Ro-Ro is reported as either.
RO_RO_OBSERVED_MODES = ("road", "sea")
LANE_KEYS = ["partner", "reporter", "product_class"]
HISTORY_CSV = observed.VALIDATION_DIR / "history.csv"
CORRIDORS_CSV = observed.VALIDATION_DIR / "corridors.csv"


# --- the model's side ---

def arrival_mode(km_by_mode):
    """The mode a shipment arrives by, from km per mode ({"road": .., "rail": .., "sea": ..,
    "air": .., "waterway": .., "ferry": ..}): air if the flight is the longest leg, sea if there is
    any sea leg (the port is in or next to the destination), otherwise the longest land mode. A proxy
    for the mode at the border of the declaring state: v1 of docs/explanation/validation.md.
    Ferry km first count as ROAD (the model's ferry is a truck crossing, decision 0021); when road is
    then the longest land mode and the ferry is at least FERRY_LANE_MIN_SHARE of the km, the answer
    is "ferry" (scored as road or sea, see the module docstring), otherwise "road"."""
    km = {m: _km(km_by_mode.get(m)) for m in ("road", "rail", "sea", "air", "waterway", "ferry")}
    ferry = km.pop("ferry")
    km["road"] += ferry
    if km["air"] > 0 and km["air"] >= max(km["sea"], km["road"], km["rail"]):
        return "air"
    if km["sea"] > 0:
        return "sea"
    land = max(LAND_MODES, key=lambda m: km[m])
    if land == "road" and ferry > 0 and ferry >= FERRY_LANE_MIN_SHARE * sum(km.values()):
        return "ferry"
    return land


def _km(value):
    """A km figure as a float; missing (None, NaN) counts as no distance."""
    return 0.0 if value is None or value != value else float(value)


def km_by_mode_from_segments(segments):
    """{mode: km} from a route_service leg's "segments" ([{"mode", "km", ...}])."""
    totals = {}
    for seg in segments:
        totals[seg["mode"]] = totals.get(seg["mode"], 0.0) + float(seg["km"])
    return totals


def predictions_from_csv(lanes, journeys):
    """Predicted arrival mode for each lane from the wide journeys CSV (transport_distances_by_class.csv,
    centroid legs): DataFrame of the lane keys plus predicted_mode, total_km, cost_eur_per_tonne.
    Lanes without a decided journey are left out."""
    j = journeys.rename(columns={"origin_iso2": "partner", "destination_iso2": "reporter"})
    j = j[j["journey_undecidable_reason"].isna()] if "journey_undecidable_reason" in j else j
    merged = lanes[LANE_KEYS].merge(j, on=LANE_KEYS, how="inner")
    km_columns = {m: f"journey_{m}_km" for m in ("road", "rail", "sea", "air", "waterway", "ferry")}
    merged["predicted_mode"] = [  # .get: a journeys CSV written before the ferry mode has no ferry column
        arrival_mode({m: row.get(c) for m, c in km_columns.items()}) for row in merged.to_dict("records")
    ]
    merged["total_km"] = merged["journey_total_km"]
    merged["cost_eur_per_tonne"] = merged["journey_total_cost_eur_per_tonne"]
    return merged[LANE_KEYS + ["predicted_mode", "total_km", "cost_eur_per_tonne"]]


def predict_live(service, lanes, params, role_points, areas, progress=None):
    """Route every lane on the real graph with `route_service.RouteService` under `params`: from the
    partner's cultivation point to the declaring state's consumption point. Slower than the CSV
    (one search per new origin) but it prices any parameter set. Sorted so a partner's lanes are
    consecutive and its shortest-path tree is reused."""
    rows = []
    ordered = lanes.sort_values(["product_class", "partner", "reporter"])
    iterator = ordered[LANE_KEYS].itertuples(index=False)
    for partner, reporter, product_class in progress(iterator, total=len(ordered)) if progress else iterator:
        a, b = role_points.get((partner, "cultivation")), role_points.get((reporter, "consumption"))
        if a is None or b is None:
            continue
        urgency, temperature = product_class.split("_")
        leg = service.route_leg(
            (a["lat"], a["lon"]), (b["lat"], b["lon"]), params, urgency, temperature, areas.get(partner), areas.get(reporter)
        )
        if not leg["ok"]:
            continue
        rows.append({
            "partner": partner, "reporter": reporter, "product_class": product_class,
            "predicted_mode": arrival_mode(km_by_mode_from_segments(leg["segments"])),
            "total_km": leg["total_km"], "cost_eur_per_tonne": leg["total_cost_eur_per_tonne"],
        })
    return pd.DataFrame(rows, columns=LANE_KEYS + ["predicted_mode", "total_km", "cost_eur_per_tonne"])


def parse_edits(edits, base):
    """['transfer_hours.sea_port=24', 'road_free_hours=8'] -> CostParams: `base` with those numbers
    replaced (cost_model.parse_edits)."""
    return cost_model.parse_edits(edits, base)


# --- the score ---

def merge_lanes(lanes, predictions):
    """Lanes with a prediction, plus `agree` (predicted mode = observed dominant mode; a predicted
    "ferry" agrees with an observed dominant road or sea) and `agree_strict` (a ferry counted as road)."""
    merged = lanes.merge(predictions, on=LANE_KEYS, how="inner")
    ferry = merged["predicted_mode"] == "ferry"
    merged["agree"] = (merged["predicted_mode"] == merged["dominant_mode"]) | (ferry & merged["dominant_mode"].isin(RO_RO_OBSERVED_MODES))
    merged["agree_strict"] = merged["predicted_mode"].where(~ferry, "road") == merged["dominant_mode"]
    return merged


def score_lanes(lanes, predictions, by="product_class"):
    """One row per group (`by`, plus "ALL"): lanes, tonnes (Mt) scored and the share of the lanes'
    tonnes that had a prediction, tonne-weighted and lane-weighted agreement (%), the tonne-weighted
    strict agreement (a ferry route counted as road), and the predicted and observed share of tonnes
    per mode (%; predicted "ferry" routes have their own column and are in neither road nor sea).
    Observed shares use each lane's real split, not just its dominant mode, so they show the bias a
    hard argmin hides. Also `agree_eur_%` (weight = the lane's `eur`, NaN without that column),
    `air_observed` (lanes whose dominant observed mode is air), `air_hits` (of those, predicted air)
    and `false_air` (predicted air, not observed air)."""
    merged = merge_lanes(lanes, predictions)
    available = lanes.groupby(by)["tonnes"].sum().to_dict()
    available["ALL"] = lanes["tonnes"].sum()
    rows = []
    groups = [(name, g) for name, g in merged.groupby(by)] + [("ALL", merged)]
    for name, g in groups:
        tonnes = g["tonnes"].sum()
        row = {
            by: name, "lanes": len(g), "mt": tonnes / 1e6,
            "covered_%": 100.0 * tonnes / available[name] if available[name] else np.nan,
            "agree_tonnes_%": 100.0 * (g["agree"] * g["tonnes"]).sum() / tonnes if tonnes else np.nan,
            "agree_lanes_%": 100.0 * g["agree"].mean() if len(g) else np.nan,
            "agree_strict_tonnes_%": 100.0 * (g["agree_strict"] * g["tonnes"]).sum() / tonnes if tonnes else np.nan,
        }
        eur = g["eur"].sum() if "eur" in g else 0.0
        row["agree_eur_%"] = 100.0 * (g["agree"] * g["eur"]).sum() / eur if eur else np.nan
        obs_air, pred_air = g["dominant_mode"] == "air", g["predicted_mode"] == "air"
        row["air_hits"] = int((obs_air & pred_air).sum())
        row["air_observed"] = int(obs_air.sum())
        row["false_air"] = int((pred_air & ~obs_air).sum())
        for mode in observed.MODES:
            row[f"pred_{mode}_%"] = 100.0 * g.loc[g["predicted_mode"] == mode, "tonnes"].sum() / tonnes if tonnes else np.nan
            row[f"obs_{mode}_%"] = 100.0 * g[f"tonnes_{mode}"].sum() / tonnes if tonnes else np.nan
        row["pred_ferry_%"] = 100.0 * g.loc[g["predicted_mode"] == "ferry", "tonnes"].sum() / tonnes if tonnes else np.nan
        rows.append(row)
    return pd.DataFrame(rows).set_index(by)


def biggest_disagreements(lanes, predictions, n=15):
    """The n disagreeing lanes with most tonnes: where a parameter change would matter most."""
    merged = merge_lanes(lanes, predictions)
    bad = merged[~merged["agree"]].sort_values("tonnes", ascending=False).head(n)
    out = bad[LANE_KEYS + ["tonnes", "dominant_mode", "dominant_share", "predicted_mode", "total_km"]].copy()
    out["kt"] = (out.pop("tonnes") / 1e3).round(0)
    return out.reset_index(drop=True)


# --- curated corridors ---

def check_corridors(corridors, journeys):
    """Evaluate hand-curated expectations against the wide journeys CSV. `corridors` columns: origin,
    destination, product_class, must_use / must_not_use (modes separated by ";"), max_road_km,
    max_rail_km (empty = no limit), note. Returns the corridors with `status` (pass, FAIL, no_journey)
    and `detail` (what failed, and the model's mode sequence)."""
    j = journeys.set_index(["origin_iso2", "destination_iso2", "product_class"])
    rows = []
    for c in corridors.to_dict("records"):
        key = (c["origin"], c["destination"], c["product_class"])
        if key not in j.index or pd.isna(j.loc[key, "journey_mode_sequence"]):
            rows.append({**c, "status": "no_journey", "detail": ""})
            continue
        row = j.loc[key]
        used = set(str(row["journey_mode_sequence"]).split(","))
        failures = []
        for mode in _split_modes(c.get("must_use")):
            if mode not in used:
                failures.append(f"does not use {mode}")
        for mode in _split_modes(c.get("must_not_use")):
            if mode in used:
                failures.append(f"uses {mode}")
        for mode in ("road", "rail"):
            limit = c.get(f"max_{mode}_km")
            if limit not in (None, "") and not pd.isna(limit) and row[f"journey_{mode}_km"] > float(limit):
                failures.append(f"{mode} {row[f'journey_{mode}_km']:,.0f} km > {float(limit):,.0f}")
        detail = f"{'; '.join(failures)} (model: {row['journey_mode_sequence']})" if failures else ""
        rows.append({**c, "status": "FAIL" if failures else "pass", "detail": detail})
    return pd.DataFrame(rows)


def _split_modes(text):
    return [m for m in str(text or "").replace("nan", "").split(";") if m]


def load_corridors(path=CORRIDORS_CSV):
    return pd.read_csv(path, dtype=str, keep_default_na=False)


# --- run history ---

def params_fingerprint(params):
    """Short hash of a CostParams, so a history row says which numbers produced it."""
    return params.fingerprint()


def git_state(repo=None):
    """'<short hash>' or '<short hash>+dirty' of the checkout, '' outside a git repository."""
    repo = str(repo or Path(__file__).resolve().parents[2])
    try:
        head = subprocess.run(["git", "-C", repo, "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", repo, "status", "--porcelain", "--untracked-files=no"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""
    return head + ("+dirty" if dirty else "")


def append_history(row, path=HISTORY_CSV):
    """Append one run to the history CSV (created with a header when new; a run with new columns
    rewrites the file with the union, older rows left empty there)."""
    row = {"time": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), **row}
    path = Path(path)
    rows = []
    if path.exists():
        with open(path, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
    rows.append({k: ("" if v is None else v) for k, v in row.items()})
    columns = list(dict.fromkeys(k for r in rows for k in r))
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
