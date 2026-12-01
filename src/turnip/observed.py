"""Observed modal split from Eurostat Comext, the reference the model is scored against
(docs/explanation/validation.md).

Comext's "Extra-EU trade by mode of transport" (DS-059334), one row per declaring member
state x partner x HS product x transport mode x year, kg and EUR. The extract is written
by scripts/make_comext_query.py; this module reads the zip Comext returns and reduces it
to the unit the model can be compared on: for a (partner, declaring state, product class)
lane, the tonnes that arrived by each mode.

The mode is the mode at arrival in the declaring member state, not at the EU border:
goods that enter through another state and are cleared inland show the inland mode
(a landlocked declarer reports rail for sea-borne grain), so coastal states that receive
directly are the cleaner reference.
"""

import csv
import hashlib
import zipfile
from pathlib import Path

import pandas as pd

VALIDATION_DIR = Path(__file__).resolve().parents[2] / "data" / "validation"
HS_TO_CLASS_CSV = VALIDATION_DIR / "hs_to_class.csv"
PARTNER_MAP_CSV = VALIDATION_DIR / "partner_map.csv"

# Comext TRANSPORT_MODE code -> the model's mode name (journey_<mode>_km columns).
MODE_NAMES = {"1": "sea", "2": "rail", "3": "road", "4": "air", "8": "waterway"}
MODES = tuple(MODE_NAMES.values())
DEFAULT_YEARS = (2024, 2025)  # recent and after the 2022-23 Black Sea disruption of Ukrainian flows

EU_AGGREGATE_REPORTER = "EU"


def load_hs_classes(path=HS_TO_CLASS_CSV):
    """{HS code (2 or 4 digits, as text): product class}. One judgment per row, with its rationale."""
    with open(path, newline="", encoding="utf-8") as f:
        return {row["hs"]: row["product_class"] for row in csv.DictReader(f)}


def load_partner_map(path=PARTNER_MAP_CSV):
    """{Comext partner code: model ISO2, or None when the partner is not in the model}."""
    with open(path, newline="", encoding="utf-8") as f:
        return {row["comext_code"]: (row["iso2"] or None) for row in csv.DictReader(f)}


def read_comext_zip(path):
    """The coded data file inside a Comext download -> one row per reporter x partner x HS x
    mode x year with `tonnes` and `eur`. Codes are read as text: Namibia's "NA" must not become
    a missing value. Rows Comext leaves out are zero trade."""
    with zipfile.ZipFile(path) as z:
        name = next((n for n in z.namelist() if n.startswith("data-") and n.endswith(".csv")), None)
        if name is None:
            raise ValueError(f"{path} has no data-*.csv file")
        with z.open(name) as f:
            raw = pd.read_csv(f, dtype=str, keep_default_na=False)
    missing = {"REPORTER", "PARTNER", "PRODUCT", "FLOW", "TRANSPORT_MODE", "PERIOD", "INDICATORS", "INDICATOR_VALUE"} - set(raw.columns)
    if missing:
        raise ValueError(f"{path}: data file lacks columns {sorted(missing)}")
    if set(raw["FLOW"]) - {"1"}:
        raise ValueError("expected imports only (FLOW 1)")
    raw["value"] = pd.to_numeric(raw["INDICATOR_VALUE"])
    wide = raw.pivot_table(
        index=["REPORTER", "PARTNER", "PRODUCT", "TRANSPORT_MODE", "PERIOD"],
        columns="INDICATORS", values="value", aggfunc="sum", fill_value=0.0,
    ).reset_index()
    for indicator in ("QUANTITY_KG", "VALUE_EUR"):
        if indicator not in wide.columns:
            raise ValueError(f"{path}: indicator {indicator} not in the extract")
    return pd.DataFrame({
        "reporter": wide["REPORTER"], "partner": wide["PARTNER"], "hs": wide["PRODUCT"],
        "mode_code": wide["TRANSPORT_MODE"], "year": wide["PERIOD"].str[:4].astype(int),
        "tonnes": wide["QUANTITY_KG"] / 1000.0, "eur": wide["VALUE_EUR"],
    })


def tidy_observed(raw, hs_classes, partner_map, years=DEFAULT_YEARS):
    """Keep the chosen years, the mapped HS groups and known modes; drop the EU-aggregate reporter
    and partners outside the model; sum over the years. Columns: partner (model ISO2), reporter,
    hs, product_class, mode, tonnes, eur."""
    df = raw[raw["year"].isin(years) & (raw["reporter"] != EU_AGGREGATE_REPORTER)].copy()
    df["product_class"] = df["hs"].map(hs_classes)
    df["mode"] = df["mode_code"].map(MODE_NAMES)
    df["partner"] = [partner_map.get(code, code) for code in df["partner"]]
    df = df.dropna(subset=["product_class", "mode", "partner"])
    return (
        df.groupby(["partner", "reporter", "hs", "product_class", "mode"], as_index=False)[["tonnes", "eur"]].sum()
    )


def pair_shares(observed):
    """One row per (partner, reporter, product_class): tonnes and EUR in total and per mode
    (`tonnes_<mode>`), the dominant mode and its share of the tonnes."""
    keys = ["partner", "reporter", "product_class"]
    by_mode = observed.pivot_table(index=keys, columns="mode", values="tonnes", aggfunc="sum", fill_value=0.0)
    by_mode = by_mode.reindex(columns=list(MODES), fill_value=0.0)
    total = by_mode.sum(axis=1)
    by_mode = by_mode[total > 0]
    total = total[total > 0]
    pairs = by_mode.add_prefix("tonnes_")
    pairs["tonnes"] = total
    pairs["eur"] = observed.groupby(keys)["eur"].sum().reindex(pairs.index)
    pairs["dominant_mode"] = by_mode.idxmax(axis=1)
    pairs["dominant_share"] = by_mode.max(axis=1) / total
    return pairs.reset_index()


def select_pairs(pairs, coverage=0.9):
    """Per product class, the biggest lanes that together carry `coverage` of the class's tonnes
    (the long tail of tiny lanes would only add routing time)."""
    kept = []
    for _, group in pairs.groupby("product_class"):
        group = group.sort_values("tonnes", ascending=False)
        before = group["tonnes"].cumsum() - group["tonnes"]
        kept.append(group[before < coverage * group["tonnes"].sum()])
    return pd.concat(kept, ignore_index=True) if kept else pairs.iloc[0:0]


def assign_split(pairs, holdout_fraction=0.3, salt="v1", block=10):
    """Add `split` = "calibration" or "holdout". By partner, so every lane of a partner falls on
    one side and a parameter fitted on the calibration lanes is scored on partners it never saw.
    Stratified by size: partners are ranked by tonnes and, within each block of `block`, a hash of
    the partner code (with `salt`) picks the holdout ones, so the few giant partners (Ukraine, the US,
    China) cannot all land on one side. Reproducible without a stored file; change `salt` to draw
    another split."""
    weight = pairs.groupby("partner")["tonnes"].sum().sort_values(ascending=False)
    holdout = set()
    for start in range(0, len(weight), block):
        chunk = sorted(weight.index[start:start + block], key=lambda p: hashlib.md5(f"{salt}:{p}".encode()).hexdigest())
        holdout.update(chunk[:round(holdout_fraction * len(chunk))])
    out = pairs.copy()
    out["split"] = ["holdout" if p in holdout else "calibration" for p in out["partner"]]
    return out


def value_density(observed):
    """EUR per kg by product class and mode: how much value the goods that took each mode carry
    (air-freighted goods should be worth far more per kg than sea-borne ones)."""
    grouped = observed.groupby(["product_class", "mode"])[["tonnes", "eur"]].sum()
    grouped["eur_per_kg"] = grouped["eur"] / (grouped["tonnes"] * 1000.0)
    return grouped["eur_per_kg"].unstack("mode")
