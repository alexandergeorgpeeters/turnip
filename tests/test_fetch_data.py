import importlib.util
import io
from pathlib import Path

import pytest

from transport import config, data_sources

_spec = importlib.util.spec_from_file_location("fetch_data", Path(__file__).parents[1] / "scripts" / "fetch_data.py")
fetch_data = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fetch_data)


class _Response(io.BytesIO):
    def __init__(self, payload, length=None):
        super().__init__(payload)
        self.headers = {"Content-Length": str(len(payload) if length is None else length)}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_download_writes_the_file_atomically_and_reports_progress(tmp_path):
    seen = []
    target = tmp_path / "sub" / "data.csv"
    n = fetch_data.download("http://x/y", target, progress=lambda got, total: seen.append((got, total)),
                            opener=lambda request: _Response(b"a,b\n1,2\n"))
    assert n == 8 and target.read_bytes() == b"a,b\n1,2\n"
    assert not target.with_name("data.csv.part").exists()
    assert seen == [(8, 8)]


def test_a_truncated_download_leaves_no_file_behind(tmp_path):
    target = tmp_path / "data.csv"
    with pytest.raises(IOError, match="got 3 of 10"):
        fetch_data.download("http://x/y", target, opener=lambda request: _Response(b"abc", length=10))
    assert not target.exists() and not target.with_name("data.csv.part").exists()


def test_every_source_points_into_the_places_the_pipeline_reads():
    paths = {s.name: s.path for s in data_sources.journey_inputs()}
    assert paths["World Port Index"] == config.WORLD_PORT_INDEX_JSON
    assert paths["OurAirports"] == config.OURAIRPORTS_CSV
    assert paths["UN/LOCODE"] == config.UNLOCODE_CSV
    assert paths["HydroRIVERS v1.0"] == config.HYDRORIVERS_ZIP
    assert all(s.url.startswith("https://") for s in data_sources.journey_inputs())


def test_an_input_counts_as_present_when_its_path_or_a_later_cache_of_it_exists(tmp_path):
    source = data_sources.Source("x", "https://x", tmp_path / "raw.zip", 1, "", "", also_satisfied_by=(tmp_path / "cache.geojson",))
    assert not source.present()
    (tmp_path / "cache.geojson").write_text("{}")
    assert source.present()


def test_missing_inputs_lists_only_what_is_absent(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "WORLD_PORT_INDEX_JSON", tmp_path / "wpi.json")
    monkeypatch.setattr(config, "OURAIRPORTS_CSV", tmp_path / "airports.csv")
    monkeypatch.setattr(config, "UNLOCODE_CSV", tmp_path / "locode.csv")
    monkeypatch.setattr(config, "HYDRORIVERS_ZIP", tmp_path / "rivers.zip")
    monkeypatch.setattr(config, "HYDRORIVERS_SHP", tmp_path / "rivers.shp")
    monkeypatch.setattr(config, "EXTRACTED_DIR", tmp_path / "extracted")
    (tmp_path / "airports.csv").write_text("x")
    assert {s.name for s in data_sources.missing_inputs()} == {"World Port Index", "UN/LOCODE", "HydroRIVERS v1.0"}
    (tmp_path / "extracted").mkdir()
    (tmp_path / "extracted" / "hydrorivers_navigable_ab12.geojson").write_text("{}")
    assert "HydroRIVERS v1.0" not in {s.name for s in data_sources.missing_inputs()}
