import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_release  # noqa: E402


def test_fill_readme_replaces_fields_and_refuses_leftovers():
    assert build_release.fill_readme("v{{version}} {{doi}}", {"version": "1.1.0", "doi": "x"}) == "v1.1.0 x"
    with pytest.raises(ValueError, match="year"):
        build_release.fill_readme("{{version}} ({{year}})", {"version": "1.1.0"})


def test_dataset_readme_template_has_only_known_fields():
    fields = {k: "x" for k in ("version", "date", "year", "doi", "role_rows", "csv_name", "csv_sha256", "commit")}
    text = build_release.fill_readme(build_release.README_TEMPLATE.read_text(encoding="utf-8"), fields)
    assert "OpenStreetMap" in text and r"\newpage" in text  # ODbL notice; page 2 starts the method
