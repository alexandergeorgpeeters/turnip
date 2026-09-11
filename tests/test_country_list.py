from transport import config, country_list


def test_resolves_almost_all_iso_countries():
    resolved, report = country_list.build_country_list()
    # Regression guard: only AQ/BV/UM (uninhabited, no trade relevance) should
    # ever be skipped for missing centroid data - everything else must resolve.
    assert set(report["missing_latlng"]) == {"AQ", "BV", "UM"}
    assert report["missing_from_countryinfo"] == []
    assert len(resolved) == report["pycountry_total"] - 3


def test_manually_backfilled_countries_are_present():
    resolved, _ = country_list.build_country_list()
    codes = {c["alpha_2"] for c in resolved}
    # These had no countryinfo centroid but were manually backfilled
    # (config.MANUAL_CENTROIDS) since they're real, populated trade partners.
    for code in ["PS", "CW", "VG", "VI", "TC", "BQ", "SX", "MF", "BL", "AX"]:
        assert code in codes


def test_each_resolved_country_has_valid_coordinates():
    resolved, _ = country_list.build_country_list()
    for country in resolved:
        assert -90 <= country["lat"] <= 90
        assert -180 <= country["lon"] <= 180


def test_every_resolved_country_has_area():
    resolved, report = country_list.build_country_list()
    assert report["missing_area"] == []
    for country in resolved:
        assert country["area_km2"] is not None
        assert country["area_km2"] > 0


def test_manually_backfilled_areas_are_present():
    resolved, _ = country_list.build_country_list()
    area_by_code = {c["alpha_2"]: c["area_km2"] for c in resolved}
    for code, area in config.MANUAL_AREAS.items():
        assert area_by_code[code] == area
