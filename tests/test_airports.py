import csv

from transport import airports

FIELDNAMES = [
    "id", "ident", "type", "name", "latitude_deg", "longitude_deg", "elevation_ft",
    "continent", "iso_country", "iso_region", "municipality", "scheduled_service",
    "icao_code", "iata_code", "gps_code", "local_code", "home_link", "wikipedia_link", "keywords",
]


def _write_fixture(tmp_path, rows):
    path = tmp_path / "airports.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        writer.writeheader()
        for row in rows:
            full_row = {name: "" for name in FIELDNAMES}
            full_row.update(row)
            writer.writerow(full_row)
    return path


def test_filters_to_large_and_medium_airport_only(tmp_path):
    rows = [
        {"ident": "AAA", "type": "large_airport", "name": "Big Intl", "latitude_deg": "48.85", "longitude_deg": "2.35", "iso_country": "FR"},
        {"ident": "BBB", "type": "medium_airport", "name": "Regional", "latitude_deg": "45.0", "longitude_deg": "1.0", "iso_country": "FR"},
        {"ident": "CCC", "type": "small_airport", "name": "Small Strip", "latitude_deg": "44.0", "longitude_deg": "0.5", "iso_country": "FR"},
        {"ident": "DDD", "type": "heliport", "name": "Heli Pad", "latitude_deg": "46.0", "longitude_deg": "2.0", "iso_country": "FR"},
    ]
    path = _write_fixture(tmp_path, rows)
    result = airports.load_airports(path=path)
    idents = {r["ident"] for r in result}
    assert idents == {"AAA", "BBB"}
    big = next(r for r in result if r["ident"] == "AAA")
    assert big["lat"] == 48.85
    assert big["alpha_2"] == "FR"


def test_missing_coords_are_dropped(tmp_path):
    rows = [
        {"ident": "AAA", "type": "large_airport", "name": "No Coords", "latitude_deg": "", "longitude_deg": "", "iso_country": "FR"},
        {"ident": "BBB", "type": "large_airport", "name": "Has Coords", "latitude_deg": "48.85", "longitude_deg": "2.35", "iso_country": "FR"},
    ]
    path = _write_fixture(tmp_path, rows)
    result = airports.load_airports(path=path)
    assert len(result) == 1
    assert result[0]["ident"] == "BBB"


def test_unassigned_iso_country_kept_as_is(tmp_path):
    rows = [
        {"ident": "AAA", "type": "large_airport", "name": "Kosovo Intl", "latitude_deg": "42.57", "longitude_deg": "21.04", "iso_country": "XK"},
    ]
    path = _write_fixture(tmp_path, rows)
    result = airports.load_airports(path=path)
    assert result[0]["alpha_2"] == "XK"
