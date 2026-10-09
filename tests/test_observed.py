import zipfile

import pandas as pd
import pytest

from transport import observed


def _write_zip(path, rows):
    header = "REPORTER,PARTNER,PRODUCT,FLOW,TRANSPORT_MODE,PERIOD,INDICATORS,INDICATOR_VALUE"
    lines = [header] + [",".join(str(v) for v in row) for row in rows]
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("data-1.csv", "\r\n".join(lines) + "\r\n")
        z.writestr("label-1.csv", "REPORTER\r\nNL,Netherlands\r\n")
    return path


def _rows(reporter, partner, product, mode, year, kg, eur):
    return [
        (reporter, partner, product, 1, mode, f"{year}52", "QUANTITY_KG", kg),
        (reporter, partner, product, 1, mode, f"{year}52", "VALUE_EUR", eur),
    ]


def test_read_comext_zip_pivots_indicators_keeps_na_and_converts_kg_to_tonnes(tmp_path):
    rows = _rows("NL", "NA", "10", 1, 2024, 5_000_000, 1_000_000) + _rows("NL", "BR", "10", 3, 2025, 2_000, 900)
    raw = observed.read_comext_zip(_write_zip(tmp_path / "c.zip", rows))
    namibia = raw[raw["partner"] == "NA"].iloc[0]  # "NA" is Namibia, not a missing value
    assert namibia["tonnes"] == 5000 and namibia["eur"] == 1_000_000 and namibia["year"] == 2024
    assert namibia["mode_code"] == "1" and len(raw) == 2


def test_read_comext_zip_rejects_a_file_without_data_or_without_the_indicators(tmp_path):
    empty = tmp_path / "e.zip"
    with zipfile.ZipFile(empty, "w") as z:
        z.writestr("label-1.csv", "x")
    with pytest.raises(ValueError):
        observed.read_comext_zip(empty)
    only_value = [("NL", "BR", "10", 1, 3, "202452", "VALUE_EUR", 10)]
    with pytest.raises(ValueError):
        observed.read_comext_zip(_write_zip(tmp_path / "v.zip", only_value))


def test_tidy_observed_filters_years_aggregates_unknown_products_and_maps_partners(tmp_path):
    rows = (
        _rows("NL", "XS", "10", 1, 2024, 1_000_000, 100)      # Serbia's Comext code -> RS
        + _rows("NL", "XK", "10", 1, 2024, 1_000_000, 100)    # not in the model -> dropped
        + _rows("EU", "BR", "10", 1, 2024, 1_000_000, 100)    # aggregate reporter -> dropped
        + _rows("NL", "BR", "9999", 1, 2024, 1_000_000, 100)  # HS group nobody mapped -> dropped
        + _rows("NL", "BR", "10", 1, 2021, 1_000_000, 100)    # year not asked for -> dropped
        + _rows("NL", "BR", "10", 3, 2024, 1_000_000, 100)
        + _rows("NL", "BR", "10", 3, 2025, 3_000_000, 300)    # same lane, next year: summed
        + _rows("NL", "BR", "10", 5, 2024, 1_000_000, 100)    # a mode the model does not have -> dropped
    )
    raw = observed.read_comext_zip(_write_zip(tmp_path / "c.zip", rows))
    tidy = observed.tidy_observed(raw, {"10": "slow_ambient"}, {"XS": "RS", "XK": None}, years=(2024, 2025))
    assert sorted(tidy["partner"]) == ["BR", "RS"]
    br = tidy[tidy["partner"] == "BR"].iloc[0]
    assert br["mode"] == "road" and br["tonnes"] == 4000 and br["eur"] == 400 and br["product_class"] == "slow_ambient"


def _lane_table():
    return pd.DataFrame([
        ("BR", "ES", "slow_ambient", "sea", 900.0, "road", 100.0, 5.0),
        ("BR", "ES", "slow_ambient", "road", 100.0, "road", 100.0, 5.0),  # duplicate key rows are summed
        ("UA", "NL", "slow_ambient", "sea", 30.0, None, None, None),
        ("UA", "NL", "slow_ambient", "rail", 70.0, None, None, None),
    ], columns=["partner", "reporter", "product_class", "mode", "tonnes", "_", "_t", "_e"]).drop(columns=["_", "_t", "_e"]).assign(eur=1000.0)


def test_pair_shares_gives_tonnes_per_mode_and_the_dominant_one():
    pairs = observed.pair_shares(_lane_table()).set_index("partner")
    assert pairs.loc["BR", "tonnes"] == 1000 and pairs.loc["BR", "tonnes_sea"] == 900 and pairs.loc["BR", "tonnes_road"] == 100
    assert pairs.loc["BR", "dominant_mode"] == "sea" and pairs.loc["BR", "dominant_share"] == pytest.approx(0.9)
    assert pairs.loc["UA", "dominant_mode"] == "rail" and pairs.loc["UA", "dominant_share"] == pytest.approx(0.7)
    assert pairs.loc["UA", "tonnes_air"] == 0  # every mode has a column


def test_select_pairs_keeps_the_biggest_lanes_that_carry_the_coverage_per_class():
    lanes = pd.DataFrame({
        "partner": list("ABCDE"), "reporter": "NL", "product_class": "slow_ambient",
        "tonnes": [60.0, 30.0, 6.0, 3.0, 1.0],
    })
    kept = observed.select_pairs(lanes, coverage=0.9)
    assert list(kept["partner"]) == ["A", "B"]  # 60 + 30 = 90% of 100
    assert len(observed.select_pairs(lanes, coverage=0.95)) == 3  # the lane that crosses the line is kept
    other = pd.concat([lanes, lanes.assign(product_class="medium_ambient")])
    assert len(observed.select_pairs(other, coverage=0.9)) == 4  # each class on its own


def test_assign_split_is_by_partner_reproducible_and_balanced_by_size():
    partners = [f"P{i:02d}" for i in range(40)]
    lanes = pd.DataFrame({
        "partner": partners * 2, "reporter": ["NL"] * 40 + ["ES"] * 40, "product_class": "slow_ambient",
        "tonnes": [float(1000 - 20 * i) for i in range(40)] * 2,
    })
    split = observed.assign_split(lanes)
    assert (split.groupby("partner")["split"].nunique() == 1).all()  # a partner is never on both sides
    assert split["split"].tolist() == observed.assign_split(lanes)["split"].tolist()
    assert observed.assign_split(lanes, salt="v2")["split"].tolist() != split["split"].tolist()
    by_partner = split.drop_duplicates("partner")
    assert (by_partner["split"] == "holdout").sum() == 12  # 3 of every 10, whatever the hash says
    for block in range(4):  # the biggest partners are spread over both sides
        chunk = by_partner.iloc[block * 10:(block + 1) * 10]
        assert (chunk["split"] == "holdout").sum() == 3


def test_value_density_is_eur_per_kg_by_class_and_mode():
    obs = pd.DataFrame({
        "product_class": ["slow_ambient"] * 2, "mode": ["sea", "air"], "tonnes": [1000.0, 1.0], "eur": [500_000.0, 20_000.0],
    })
    density = observed.value_density(obs)
    assert density.loc["slow_ambient", "sea"] == pytest.approx(0.5)
    assert density.loc["slow_ambient", "air"] == pytest.approx(20.0)


def test_the_committed_judgment_tables_are_consistent():
    classes = observed.load_hs_classes()
    assert set(classes.values()) <= {"slow_ambient", "medium_ambient", "medium_refrigerated", "fast_refrigerated"}
    assert classes["0803"] == "medium_refrigerated"  # bananas: reefer, time-tolerant
    assert classes["0603"] == "fast_refrigerated"   # cut flowers: days, air plausible
    assert classes["0810"] == "medium_refrigerated"  # kiwi, blueberries: weeks, 68% sea in Comext
    assert classes["09"] == "slow_ambient"         # coffee: does not spoil, so slow like commodity bulk
    partners = observed.load_partner_map()
    assert partners["XS"] == "RS" and partners["XK"] is None
