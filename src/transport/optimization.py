"""Search space, feasibility, sampling, logging and selection for the cost-parameter search
(scripts/optimize_params.py; docs/explanation/validation.md).

Pure helpers: no graph, no scoring. The script routes lanes and fills the score columns; this module
knows which parameters are free, what a feasible set is (the ordering constraints of
data/params/ordering_constraints.csv plus `CostParams.validate`), how to draw and refine points, how to
log and resume evaluations and how to pick a final set among the ones within noise of the best.

Two blocks, because the reference distances only see bulk goods:
- bulk: the parameters the PEFCR/FeedPrint/AFP7 distances and the slow-class Comext lanes can constrain;
- nonbulk: values of time of medium and fast goods, reefer surcharges and air, scored on Comext alone.
`money_per_tkm.road` is the numeraire: scaling every rate and value of time together changes no route,
so it stays fixed.
"""

import csv
import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from transport import cost_model

NUMERAIRE = "money_per_tkm.road"
SPEED_KEYS = tuple(f"speed_kmh.{m}" for m in cost_model.MODES)
BLOCKS = {
    "bulk": (
        "money_per_tkm.rail", "money_per_tkm.sea", "money_per_tkm.waterway", "money_per_tkm.ferry",
        "vot_eur_per_tonne_hour.slow", "transfer_hours.sea_port", "transfer_hours.hub", "transfer_hours.ferry_terminal",
        "road_free_hours", "road_long_haul_speed_factor",
    ),
    "nonbulk": (
        "vot_eur_per_tonne_hour.medium", "vot_eur_per_tonne_hour.fast",
        *(f"reefer_surcharge.{m}" for m in cost_model.MODES),
        "money_per_tkm.air", "air_fixed_eur_per_tonne", "air_anchor_km",
    ),
}
LOG_RATIO = 4.0  # a range wider than this factor is searched on a log scale
INERT_EPS = {"ref": 0.002, "cx": 0.5}  # score change below which a parameter does nothing (error share; agreement points)
GUARDRAIL_POINTS = 1.0  # Comext bulk agreement may lose this many points against the baseline
RAIL_FLOOR = 3.0  # predicted rail share (% of calibration bulk tonnes) must stay at least this high
ANCHOR_SHARE = 0.5  # default anchor partners carry this share of the bulk tonnes
CORRIDORS = (("UA", "NL"), ("UA", "BE"), ("UA", "FR"))  # observed mostly sea; reported as pass/fail, not a guardrail
BOUND_MARGIN = 0.02  # within this share of the range of an end counts as "on the bound"
FLAT_SPREAD = 0.5  # a free parameter spanning more than this share of its range in the within-noise set is "flat"


# --- the space ---

def screening_keys(block):
    """The keys the screening varies: the block's own plus the speeds (screened but frozen in the search)."""
    return tuple(BLOCKS[block]) + tuple(k for k in SPEED_KEYS if k not in BLOCKS[block])


def load_constraints(path):
    """[(lesser, greater, strict)] from the ordering-constraint CSV."""
    with open(path, newline="", encoding="utf-8") as f:
        return [(r["lesser"].strip(), r["greater"].strip(), r["strict"].strip().lower() == "true")
                for r in csv.DictReader(f) if (r.get("lesser") or "").strip()]


class Space:
    """The free keys of a search with their [low, high] ranges, mapped to and from the unit cube
    (log scale when the range spans more than LOG_RATIO)."""

    def __init__(self, keys, meta):
        missing = [k for k in keys if meta.get(k, {}).get("low") is None or meta[k].get("high") is None]
        if missing:
            raise ValueError(f"no researched low/high in the registry for {missing}")
        self.keys = list(keys)
        self.low = np.array([float(meta[k]["low"]) for k in keys])
        self.high = np.array([float(meta[k]["high"]) for k in keys])
        self.best = {k: meta[k]["best"] for k in keys}
        self.log = np.array([lo > 0 and hi / lo >= LOG_RATIO for lo, hi in zip(self.low, self.high)])

    def to_unit(self, values):
        values = np.asarray(values, dtype=float)
        with np.errstate(divide="ignore", invalid="ignore"):
            lin = (values - self.low) / (self.high - self.low)
            log = (np.log(values) - np.log(self.low)) / (np.log(self.high) - np.log(self.low))
        return np.where(self.log, log, lin)

    def from_unit(self, unit):
        unit = np.clip(np.asarray(unit, dtype=float), 0.0, 1.0)
        lin = self.low + unit * (self.high - self.low)
        with np.errstate(divide="ignore", invalid="ignore"):
            log = np.exp(np.log(self.low) + unit * (np.log(self.high) - np.log(self.low)))
        return np.where(self.log, log, lin)

    def unit_of(self, flat):
        return self.to_unit([flat[k] for k in self.keys])

    def flat_from_unit(self, unit, base_flat):
        """`base_flat` with the free keys replaced, each rounded to 4 significant digits."""
        out = dict(base_flat)
        for k, v in zip(self.keys, self.from_unit(unit)):
            out[k] = clean_number(v)
        return out

    def best_unit(self, base_flat):
        """The researched best value of each key (the registry value when none) in unit coordinates."""
        return self.to_unit([self.best[k] if self.best[k] is not None else base_flat[k] for k in self.keys])


def clean_number(value):
    """4 significant digits; an integral value becomes an int (the registry is type-sensitive)."""
    value = float(f"{float(value):.4g}")
    return int(value) if value == int(value) else value


def violations(flat, constraints):
    """The ordering constraints a parameter set breaks, as 'a < b' strings."""
    bad = []
    for lesser, greater, strict in constraints:
        a, b = flat[lesser], flat[greater]
        if a >= b if strict else a > b:
            bad.append(f"{lesser} < {greater}")
    return bad


def is_feasible(flat, constraints):
    if violations(flat, constraints):
        return False
    try:
        cost_model.CostParams.from_flat(flat).validate()
    except ValueError:
        return False
    return True


def flat_id(flat):
    """Short hash of a parameter set at 6 significant digits: the resume key of an evaluation."""
    rounded = {k: float(f"{float(v):.6g}") for k, v in sorted(flat.items())}
    return hashlib.sha1(json.dumps(rounded).encode()).hexdigest()[:12]


def sobol_points(dim, n, seed=0):
    from scipy.stats import qmc

    return qmc.Sobol(d=dim, scramble=True, seed=seed).random(n)


def clip_feasible(base_flat, key, target, constraints, steps=20):
    """`base_flat` with `key` moved towards `target` as far as the set stays feasible (bisection on the
    way from the current value); None when not even a small move is feasible."""
    start = base_flat[key]
    probe = dict(base_flat)
    probe[key] = target
    if is_feasible(probe, constraints):
        return probe
    lo, hi, best = 0.0, 1.0, None
    for _ in range(steps):
        mid = (lo + hi) / 2
        probe[key] = clean_number(start + mid * (target - start))
        if is_feasible(probe, constraints):
            lo, best = mid, dict(probe)
        else:
            hi = mid
    return best


def neighbours(space, flat, step, base_flat):
    """The coordinate neighbours of `flat`: each free key moved by +-step of its (unit) range."""
    unit = space.unit_of(flat)
    out = []
    for i in range(len(space.keys)):
        for sign in (1.0, -1.0):
            moved = unit.copy()
            moved[i] = float(np.clip(moved[i] + sign * step, 0.0, 1.0))
            if moved[i] != unit[i]:
                out.append(space.flat_from_unit(moved, flat))
    return out


# --- scores and the log ---

def loss(row, block):
    """The number to minimise: the reference mode-choice error of the calibration lanes (bulk), or
    minus the mean over the classes of the EUR-weighted calibration Comext agreement (nonbulk)."""
    value = row["ref_cal_mode_choice"] if block == "bulk" else -row["cx_cal_mean_eur"]
    return float(value)


def anchor_partners(lanes, share=ANCHOR_SHARE):
    """The biggest partners of `lanes` (columns partner, tonnes): the fewest that carry `share` of the
    tonnes, regardless of how their lanes split into calibration and holdout."""
    by_partner = lanes.groupby("partner")["tonnes"].sum().sort_values(ascending=False)
    covered = by_partner.cumsum() - by_partner  # tonnes before this partner
    return list(by_partner.index[covered < share * by_partner.sum()])


def corridor_column(partner, reporter):
    return f"cx_corr_{partner}_{reporter}"


def guardrail_ok(row, baseline, block, margin=GUARDRAIL_POINTS):
    """Bulk block: calibration agreement and (when logged) anchor-partner agreement may each lose
    `margin` points against the baseline, and the predicted rail share must stay >= RAIL_FLOOR."""
    if block != "bulk":  # nonbulk: no observed air lane may be lost (the baseline's count, normally 0)
        return not float(row.get("cx_air_missed", 0.0)) > float(baseline.get("cx_air_missed", 0.0))
    for col in ("cx_cal_slow_ambient", "cx_anchor_slow_ambient"):
        if col in row and not float(row[col]) >= float(baseline[col]) - margin:
            return False
    rail = float(row.get("cx_cal_pred_rail_share", float("nan")))
    return not rail < RAIL_FLOOR  # a missing share (NaN) does not block


def effective_loss(row, baseline, block):
    """loss, or inf for an infeasible set, one that breaks the guardrail, or a missing score."""
    if not row.get("feasible", True) or not guardrail_ok(row, baseline, block):
        return math.inf
    value = loss(row, block)
    return value if value == value else math.inf


def score_columns(block, classes):
    cols = []
    if block == "bulk":
        cols += [f"ref_{s}_{m}" for s in ("cal", "hold") for m in ("error", "mode_choice", "geometry")]
    cols += [f"cx_{s}_{c}" for s in ("cal", "hold") for c in (*classes, "mean")]
    if block == "nonbulk":
        cols += [f"cx_{s}_{c}_eur" for s in ("cal", "hold") for c in (*classes, "mean")]
        cols += ["cx_air_observed", "cx_air_missed", "cx_false_air"]
    if block == "bulk":
        cols += ["cx_anchor_slow_ambient", "cx_cal_pred_rail_share"] + [corridor_column(*c) for c in CORRIDORS]
    return cols + ["loss", "loss_se"]


class EvalLog:
    """Append-only CSV of evaluations, one row per parameter set (`id`), so a restarted run skips the
    sets it already scored. `flat_keys` and `score_cols` fix the header."""

    META = ["stage", "id", "feasible", "seconds"]

    def __init__(self, path, flat_keys, score_cols):
        self.path = Path(path)
        self.columns = self.META + list(flat_keys) + list(score_cols)
        self.rows = {}
        if self.path.exists():
            frame = pd.read_csv(self.path, keep_default_na=False, na_values=[""])
            if list(frame.columns) != self.columns:
                raise ValueError(f"{self.path} has other columns than this run (other block or classes?); use another --label")
            self.rows = {r["id"]: r for r in frame.to_dict("records")}

    def __contains__(self, key):
        return key in self.rows

    def __getitem__(self, key):
        return self.rows[key]

    def append(self, row):
        row = {c: row.get(c, "") for c in self.columns}
        new_file = not self.path.exists()
        with open(self.path, "a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=self.columns)
            if new_file:
                writer.writeheader()
            writer.writerow(row)
        self.rows[row["id"]] = row

    def frame(self):
        return pd.DataFrame(list(self.rows.values()), columns=self.columns)


def screening_table(baseline, results, score_cols):
    """One row per (key, side): the change of every score against the baseline, plus `inert` per key
    (no score moves by more than INERT_EPS at either end). `results` is {(key, 'low'|'high'): row or None}."""
    watched = [c for c in score_cols if c.startswith(("ref_cal_mode_choice", "ref_cal_error", "cx_cal_"))]
    rows = []
    for (key, side), row in results.items():
        rec = {"key": key, "side": side, "value": None if row is None else row.get(key)}
        for c in watched:
            rec[f"d_{c}"] = float("nan") if row is None else float(row[c]) - float(baseline[c])
        rows.append(rec)
    table = pd.DataFrame(rows)
    delta_cols = [c for c in table.columns if c.startswith("d_")]
    eps = {c: INERT_EPS["ref" if c.startswith("d_ref") else "cx"] for c in delta_cols}
    moved = table[delta_cols].abs().gt(pd.Series(eps)).any(axis=1)
    table["moves"] = moved
    inert = ~moved.groupby(table["key"]).transform("any")
    table["inert"] = inert
    return table


# --- choosing ---

def choose(frame, space, base_flat, block, baseline, noise_multiple=1.0):
    """Pick the final set. `frame` is the log (floats). Among the feasible rows that keep the guardrail,
    take those within `noise_multiple` x the baseline's `loss_se` of the best loss, then the one closest
    to the researched best values in range-normalised units. Returns (row, info) with info: n_within,
    best_loss, on_bound (keys), flat (keys the within-noise set spans widely)."""
    ok = [(effective_loss(r, baseline, block), r) for r in frame.to_dict("records")]
    ok = [(v, r) for v, r in ok if v != math.inf]
    if not ok:
        raise ValueError("no feasible row keeps the guardrail")
    best_loss = min(v for v, _ in ok)
    tol = noise_multiple * float(baseline.get("loss_se", 0.0) or 0.0)
    within = [r for v, r in ok if v <= best_loss + tol]
    target = space.best_unit(base_flat)
    units = np.array([space.unit_of(r) for r in within])
    pick = within[int(np.argmin(np.linalg.norm(units - target, axis=1)))]
    chosen = space.unit_of(pick)
    spread = units.max(axis=0) - units.min(axis=0)
    info = {
        "n_within": len(within), "best_loss": best_loss, "tolerance": tol,
        "on_bound": [k for k, u in zip(space.keys, chosen) if u <= BOUND_MARGIN or u >= 1 - BOUND_MARGIN],
        "flat": [k for k, s in zip(space.keys, spread) if s > FLAT_SPREAD],
    }
    return pick, info


def varying_keys(frame, keys):
    """The keys whose value differs between rows of the log: the ones the search actually moved."""
    return [k for k in keys if frame[k].nunique() > 1]


def write_candidate(path, flat, base_flat, note):
    """CSV of the keys where `flat` differs from `base_flat`, in the form `config.load_cost_params` reads."""
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["key", "value", "note"])
        for key in cost_model.flat_keys():
            if flat[key] != base_flat[key]:
                writer.writerow([key, clean_number(flat[key]), note])


def apply_ranges(meta, specs):
    """`meta` with the low / high (and optionally best) of the keys in `specs` ('key=low,high[,best]')
    replaced, to search a narrower range than the registry's. Returns a new dict; the registry is unchanged."""
    meta = {k: dict(v) for k, v in meta.items()}
    for spec in specs or []:
        key, values = spec.split("=")
        parts = [float(v) for v in values.split(",")]
        if key not in meta or len(parts) not in (2, 3) or parts[0] >= parts[1]:
            raise ValueError(f"bad --range {spec!r}: expected a registry key and low,high[,best] with low < high")
        meta[key].update(low=parts[0], high=parts[1])
        if len(parts) == 3:
            meta[key]["best"] = parts[2]
    return meta
