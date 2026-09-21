import json

from transport import ports

FAKE_COUNTRIES = [
    {"alpha_2": "FR", "alpha_3": "FRA", "name": "France", "lat": 46.0, "lon": 2.0},
    {"alpha_2": "AW", "alpha_3": "ABW", "name": "Aruba", "lat": 12.5, "lon": -69.97},
    {"alpha_2": "CW", "alpha_3": "CUW", "name": "Curacao", "lat": 12.17, "lon": -68.99},
    {"alpha_2": "SX", "alpha_3": "SXM", "name": "Sint Maarten", "lat": 18.04, "lon": -63.05},
    {"alpha_2": "BQ", "alpha_3": "BES", "name": "Bonaire", "lat": 12.18, "lon": -68.25},
]


def _write_fixture(tmp_path, records):
    path = tmp_path / "wpi.json"
    path.write_text(
        json.dumps({"metadata": {}, "ports": records}, ensure_ascii=False), encoding="utf-8"
    )
    return path


def test_filters_by_port_size(tmp_path):
    records = [
        {"wpi_port_id": 1, "wpi_port_name": "Big Port", "country": "France", "latitude": 46.1, "longitude": 2.1, "port_size": "Major"},
        {"wpi_port_id": 2, "wpi_port_name": "Tiny Port", "country": "France", "latitude": 46.2, "longitude": 2.2, "port_size": "Very Small"},
    ]
    path = _write_fixture(tmp_path, records)
    result = ports.load_ports(path=path, countries=FAKE_COUNTRIES)
    assert len(result) == 1
    assert result[0]["name"] == "Big Port"


def test_direct_country_name_match(tmp_path):
    records = [
        {"wpi_port_id": 1, "wpi_port_name": "Big Port", "country": "France", "latitude": 46.1, "longitude": 2.1, "port_size": "Major"},
    ]
    path = _write_fixture(tmp_path, records)
    result = ports.load_ports(path=path, countries=FAKE_COUNTRIES)
    assert result[0]["alpha_2"] == "FR"


def test_manual_alias_match(tmp_path):
    records = [
        {"wpi_port_id": 1, "wpi_port_name": "Turk Port", "country": "Turkey", "latitude": 41.0, "longitude": 29.0, "port_size": "Minor"},
        {"wpi_port_id": 2, "wpi_port_name": "DRC Port", "country": "Democratic Republic of the Congo", "latitude": -6.0, "longitude": 12.3, "port_size": "Small"},
        {"wpi_port_id": 3, "wpi_port_name": "USVI Port", "country": "U.S. Virgin Islands", "latitude": 18.3, "longitude": -64.9, "port_size": "Small"},
    ]
    path = _write_fixture(tmp_path, records)
    result = ports.load_ports(path=path, countries=FAKE_COUNTRIES)
    by_name = {r["name"]: r["alpha_2"] for r in result}
    assert by_name["Turk Port"] == "TR"
    assert by_name["DRC Port"] == "CD"
    assert by_name["USVI Port"] == "VI"


def test_netherlands_antilles_resolves_by_nearest_centroid(tmp_path):
    # coordinates close to Bonaire (12.18, -68.25), not Aruba/Curacao/Sint Maarten
    records = [
        {"wpi_port_id": 1, "wpi_port_name": "Old Antilles Port", "country": "Netherlands Antilles", "latitude": 12.19, "longitude": -68.26, "port_size": "Minor"},
    ]
    path = _write_fixture(tmp_path, records)
    result = ports.load_ports(path=path, countries=FAKE_COUNTRIES)
    assert result[0]["alpha_2"] == "BQ"


def test_unassigned_country_resolves_to_none(tmp_path):
    records = [
        {"wpi_port_id": 1, "wpi_port_name": "Mystery Port", "country": "Unassigned", "latitude": 0.0, "longitude": 0.0, "port_size": "Major"},
    ]
    path = _write_fixture(tmp_path, records)
    result = ports.load_ports(path=path, countries=FAKE_COUNTRIES)
    assert result[0]["alpha_2"] is None


def test_unrecognized_country_name_resolves_to_none(tmp_path):
    records = [
        {"wpi_port_id": 1, "wpi_port_name": "Nowhere Port", "country": "Definitely Not A Country", "latitude": 0.0, "longitude": 0.0, "port_size": "Major"},
    ]
    path = _write_fixture(tmp_path, records)
    result = ports.load_ports(path=path, countries=FAKE_COUNTRIES)
    assert result[0]["alpha_2"] is None
