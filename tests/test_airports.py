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


def test_large_airports_are_hubs_and_only_isolated_medium_airports_become_spokes(tmp_path):
    rows = [
        {"ident": "HUB", "type": "large_airport", "name": "Big Intl", "latitude_deg": "48.85", "longitude_deg": "2.35", "iso_country": "FR"},
        # ~60 km from the hub -> redundant, dropped
        {"ident": "NEAR", "type": "medium_airport", "name": "Regional", "latitude_deg": "49.3", "longitude_deg": "2.5", "iso_country": "FR"},
        # ~1,100 km from any large airport -> kept as a spoke
        {"ident": "FAR", "type": "medium_airport", "name": "Remote", "latitude_deg": "58.0", "longitude_deg": "2.35", "iso_country": "FR"},
        # near the hub but its country has NO large airport -> kept
        {"ident": "NOLARGE", "type": "medium_airport", "name": "Island", "latitude_deg": "49.0", "longitude_deg": "2.4", "iso_country": "JE"},
        {"ident": "SMALL", "type": "small_airport", "name": "Small Strip", "latitude_deg": "44.0", "longitude_deg": "0.5", "iso_country": "FR"},
        {"ident": "HELI", "type": "heliport", "name": "Heli Pad", "latitude_deg": "46.0", "longitude_deg": "2.0", "iso_country": "FR"},
    ]
    path = _write_fixture(tmp_path, rows)
    result = airports.load_airports(path=path, spoke_min_km=300)
    roles = {r["ident"]: r["role"] for r in result}
    assert roles == {"HUB": "hub", "FAR": "spoke", "NOLARGE": "spoke"}
    hub = next(r for r in result if r["ident"] == "HUB")
    assert hub["lat"] == 48.85
    assert hub["alpha_2"] == "FR"
    assert result[0]["role"] == "hub"  # hubs first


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
