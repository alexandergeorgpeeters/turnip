import importlib.util
from pathlib import Path

import pandas as pd

_SPEC = importlib.util.spec_from_file_location(
    "compare_outputs", Path(__file__).parents[1] / "scripts" / "compare_outputs.py"
)
cmp = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(cmp)


def _frame(rows):
    return pd.DataFrame(
        rows, columns=["origin_iso2", "destination_iso2", "product_class", "journey_mode_sequence",
                       "journey_total_km", "journey_total_cost_eur_per_tonne"],
    )


def test_identical_files_report_no_differences():
    f = _frame([("NA", "BE", "slow_ambient", "road,sea", 1000.0, 50.0)])
    report, _ = cmp.compare(f, f.copy())
    assert report["rows_compared"] == 1
    assert report["journey_total_km_changed"] == 0 and report["mode_sequence_changed"] == 0
    assert report["only_old"] == 0 and report["only_new"] == 0


def test_differences_in_km_cost_mode_and_coverage_are_counted():
    old = _frame([("NL", "BE", "slow_ambient", "road", 100.0, 5.0), ("NL", "FR", "slow_ambient", "rail", 500.0, 20.0),
                  ("NL", "DE", "slow_ambient", "road", 300.0, 15.0)])
    new = _frame([("NL", "BE", "slow_ambient", "road", 100.2, 5.0),  # within tolerance
                  ("NL", "FR", "slow_ambient", "road", 520.0, 24.0),  # km, cost and mode moved
                  ("NL", "ES", "slow_ambient", "road", 900.0, 40.0)])  # new row; NL-DE vanished
    report, worst = cmp.compare(old, new, tolerance=0.5)
    assert report["journey_total_km_changed"] == 1
    assert report["journey_total_cost_eur_per_tonne_changed"] == 1
    assert report["mode_sequence_changed"] == 1
    assert report["only_old"] == 1 and report["only_new"] == 1
    assert worst.iloc[0]["destination_iso2"] == "FR"
