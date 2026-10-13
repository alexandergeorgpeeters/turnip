"""Score the model's km per mode against the reference transport distances of PEFCR Feed, FeedPrint
and Agri-footprint 7 (docs/explanation/validation.md, decision 0022).

`data/validation/reference_distances.csv` (written by scripts/build_reference_distances.py) has one
row per country pair with km by truck, train, inland ship and sea ship. Rows are not all the same
kind of number, so they are scored separately:

- domestic (A -> A): an average internal distance split over modes by a Eurostat mix;
- sea_only: PORT TO PORT sea km. The model routes door to door, so the comparable reference is
  PEFCR's own construction, domestic(origin) + row + domestic(destination) (PEFCR p. 126, steps 3-4);
- sea_mix, land_mix, land_single: the row as it is (intra-EU rows are a midpoint distance times an
  international mode mix, so one route cannot reproduce them: `single_mode_floor`).

The error of a lane is the share of the reference km the model puts on the wrong mode,
sum |model - reference| / sum reference, with air km counted fully as error. It is split into
"mode_choice" (the main mode, the one with most km, differs: a cost parameter can change that) and
"geometry" (same main mode, other km: network gaps, port choice, convention; no cost parameter
fixes that). Pure helpers, no heavy imports; the live routing needs the real graph.
"""

from pathlib import Path

import pandas as pd

from transport import observed

REFERENCE_CSV = observed.VALIDATION_DIR / "reference_distances.csv"
REF_MODES = ("truck", "train", "inland_ship", "sea")
MODEL_MODES = REF_MODES + ("air",)
# journey modes -> reference modes; a ferry is a truck crossing in the model but sea ship in the reference
MODEL_TO_REF = {"road": "truck", "rail": "train", "waterway": "inland_ship", "sea": "sea", "ferry": "sea", "air": "air"}
# the workbook's codes that are not the model's ISO 2 codes. PA is "Panama" in the workbook but every
# PA row is 1,200 km of truck plus Brazil's sea distance: landlocked Paraguay (decision 0022).
CODE_FIXES = {"UK": "GB", "UR": "UY", "PA": "PY"}
# cells with fewer lanes than this are shown but do not count in the headline
MIN_CELL_LANES = 10
KEY = ["origin", "destination"]


def fix_code(code):
    return CODE_FIXES.get(code, code)


def row_kind(truck, train, inland_ship, sea, domestic):
    """domestic, zero (a pair without any km), sea_only, sea_mix (sea plus land modes), land_single or land_mix."""
    land = [truck, train, inland_ship]
    if domestic:
        return "domestic"
    if not any(land) and not sea:
        return "zero"
    if sea:
        return "sea_mix" if any(land) else "sea_only"
    return "land_single" if sum(1 for v in land if v) == 1 else "land_mix"


def load_reference(path=REFERENCE_CSV):
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(
            f"{path} not found. The reference distances are not in the repository (third-party sources without a "
            f"redistribution licence, docs/reference/data-licences.md): put the PEFCR/FeedPrint/AFP7 workbook in "
            f"data/validation/Feedprint/ and run scripts/build_reference_distances.py."
        )
    return pd.read_csv(path, keep_default_na=False, na_values=[""], dtype={"exclude": str}).fillna({"exclude": ""})


def comparable_journeys(ref):
    """The lanes to score: one row per non-excluded reference row with `ref_<mode>` km, the row's own
    sea km as `raw_sea_km`, `source` and `row_kind`. A sea_only row is completed with the domestic rows
    of its origin and destination."""
    cols = [f"{m}_km" for m in REF_MODES]
    domestic = ref[ref["row_kind"] == "domestic"].set_index("origin")[cols]
    rows = []
    for r in ref[ref["exclude"] == ""].to_dict("records"):
        vec = [float(r[c]) for c in cols]
        if r["row_kind"] == "sea_only":
            for country in (r["origin"], r["destination"]):
                if country in domestic.index:
                    vec = [a + float(b) for a, b in zip(vec, domestic.loc[country])]
        rows.append({
            "origin": r["origin"], "destination": r["destination"], "source": r["source"], "row_kind": r["row_kind"],
            **{f"ref_{m}": v for m, v in zip(REF_MODES, vec)}, "raw_sea_km": float(r["sea_km"]),
        })
    return pd.DataFrame(rows)


def add_split(lanes, holdout_fraction=0.3, salt="v1"):
    """`split` calibration/holdout by origin, the same stratified draw as the Comext lanes
    (observed.assign_split; every lane weighs 1 there)."""
    pairs = lanes.assign(partner=lanes["origin"], tonnes=1.0)
    return observed.assign_split(pairs, holdout_fraction, salt).drop(columns=["partner", "tonnes"])


# --- the model's side ---

def km_by_ref_mode(breakdown):
    """{reference mode: km} from a route_service leg's breakdown (door to door: it includes the
    point-to-network approach km that the segments leave out)."""
    km = dict.fromkeys(MODEL_MODES, 0.0)
    for mode, row in breakdown["by_mode"].items():
        km[MODEL_TO_REF[mode]] += float(row["km"])
    return km


def predict_live(service, lanes, params, role_points, areas, product_class="slow_ambient", progress=None):
    """Route every lane on the real graph under `params`, from the origin's cultivation point to the
    destination's consumption point (domestic lanes too). Sorted by origin so a shortest-path tree is
    reused. Columns: origin, destination, model_<mode> km, total_km, cost_eur_per_tonne."""
    urgency, temperature = product_class.split("_")
    rows = []
    ordered = lanes.sort_values(KEY)
    iterator = ordered[KEY].itertuples(index=False)
    for origin, destination in progress(iterator, total=len(ordered)) if progress else iterator:
        a, b = role_points.get((origin, "cultivation")), role_points.get((destination, "consumption"))
        if a is None or b is None:
            continue
        leg = service.route_leg(
            (a["lat"], a["lon"]), (b["lat"], b["lon"]), params, urgency, temperature, areas.get(origin), areas.get(destination)
        )
        if not leg["ok"]:
            continue
        km = km_by_ref_mode(leg["breakdown"])
        rows.append({
            "origin": origin, "destination": destination, **{f"model_{m}": v for m, v in km.items()},
            "total_km": leg["total_km"], "cost_eur_per_tonne": leg["total_cost_eur_per_tonne"],
        })
    return pd.DataFrame(rows, columns=KEY + [f"model_{m}" for m in MODEL_MODES] + ["total_km", "cost_eur_per_tonne"])


# --- the score ---

def _main(frame, prefix, modes):
    return frame[[f"{prefix}_{m}" for m in modes]].idxmax(axis=1).str[len(prefix) + 1:]


def score_lanes(lanes, predictions):
    """Lanes with a prediction, plus `error` (misallocated km share), `ref_main`, `model_main`, `bucket`
    (mode_choice or geometry) and `single_mode_floor` (the error left when all the reference km go on
    its main mode: 2 x (1 - largest share); 0 for a single-mode row)."""
    s = lanes.merge(predictions, on=KEY, how="inner")
    ref_total = s[[f"ref_{m}" for m in REF_MODES]].sum(axis=1)
    diff = sum((s[f"model_{m}"] - s.get(f"ref_{m}", 0.0)).abs() for m in MODEL_MODES)
    s["error"] = diff / ref_total
    s["ref_main"] = _main(s, "ref", REF_MODES)
    s["model_main"] = _main(s, "model", MODEL_MODES)
    s["bucket"] = (s["ref_main"] != s["model_main"]).map({True: "mode_choice", False: "geometry"})
    s["single_mode_floor"] = 2.0 * (1.0 - s[[f"ref_{m}" for m in REF_MODES]].max(axis=1) / ref_total)
    return s


def score_table(scored):
    """One row per (source, row_kind) cell: lanes, mean error, its mode_choice and geometry parts
    (they add up to the error), mean single-mode floor, and the mean model - reference km per mode."""
    s = scored.assign(
        mode_choice=scored["error"].where(scored["bucket"] == "mode_choice", 0.0),
        geometry=scored["error"].where(scored["bucket"] == "geometry", 0.0),
    )
    for m in MODEL_MODES:
        s[f"d_{m}"] = s[f"model_{m}"] - s.get(f"ref_{m}", 0.0)
    cols = ["error", "mode_choice", "geometry", "single_mode_floor"] + [f"d_{m}" for m in MODEL_MODES]
    table = s.groupby(["source", "row_kind"])[cols].mean()
    table.insert(0, "lanes", s.groupby(["source", "row_kind"]).size())
    return table


def headline(table, min_lanes=MIN_CELL_LANES):
    """Unweighted mean over the cells with at least `min_lanes` lanes: error, mode_choice, geometry,
    single_mode_floor. A cell is one source and row kind, so 387 FeedPrint sea rows do not drown 53 PEFCR mix rows."""
    big = table[table["lanes"] >= min_lanes]
    return big[["error", "mode_choice", "geometry", "single_mode_floor"]].mean().to_dict() if len(big) else {}


def sea_geometry(scored):
    """Model sea km / reference port-to-port sea km on sea_only rows where the model sails: quartiles
    by source. Free of mode choice; shows network distance against searates/Portworld."""
    s = scored[(scored["row_kind"] == "sea_only") & (scored["model_sea"] > 0) & (scored["raw_sea_km"] > 0)]
    ratio = (s["model_sea"] / s["raw_sea_km"]).groupby(s["source"])
    out = ratio.quantile([0.25, 0.5, 0.75]).unstack()
    out.columns = ["q25", "median", "q75"]
    out.insert(0, "lanes", ratio.size())
    return out


def worst_lanes(scored, bucket, n=15):
    """The n lanes with most error in one bucket (mode_choice or geometry), with both km vectors."""
    s = scored[scored["bucket"] == bucket].sort_values("error", ascending=False).head(n)
    cols = KEY + ["source", "row_kind", "error", "ref_main", "model_main"]
    cols += [f"ref_{m}" for m in REF_MODES] + [f"model_{m}" for m in MODEL_MODES]
    return s[cols].reset_index(drop=True)
