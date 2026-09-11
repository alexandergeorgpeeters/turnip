"""Build the canonical country list: all ISO 3166-1 countries (via
`pycountry`), joined to centroid + area data from `countryinfo`.

Writes:
- data/raw/country_list.csv          resolved alpha2/alpha3/name/lat/lon/area_km2
- data/raw/reconciliation_report.json mismatches between the two sources
"""

import csv
import json

import pycountry
from countryinfo import CountryInfo, CountryNotFoundError, all_countries

from transport import config


def _lookup_countryinfo(alpha_2):
    """Return a CountryInfo for this alpha-2 code, or None if unresolvable."""
    try:
        return CountryInfo(alpha_2)
    except (CountryNotFoundError, ValueError):
        return None


def build_country_list():
    """Return (resolved_countries, report).

    resolved_countries: list of dicts with alpha_2, alpha_3, name, lat, lon,
    area_km2 (float or None) - only countries with both a centroid and a
    pycountry<->countryinfo match are included (missing area alone does not
    exclude a country).

    report: dict with 'missing_from_countryinfo' (pycountry alpha-2 codes with
    no countryinfo match), 'missing_latlng' (matched but no centroid data),
    'missing_area' (resolved but no area data even after MANUAL_AREAS
    backfill), and 'extras_in_countryinfo' (countryinfo alpha-2 codes not in
    pycountry).
    """
    pycountry_codes = {c.alpha_2 for c in pycountry.countries}

    resolved = []
    missing_from_countryinfo = []
    missing_latlng = []
    missing_area = []

    for country in pycountry.countries:
        info = _lookup_countryinfo(country.alpha_2)
        if info is None:
            missing_from_countryinfo.append(country.alpha_2)
            continue

        latlng = info.latlng()
        if not latlng or len(latlng) != 2:
            manual = config.MANUAL_CENTROIDS.get(country.alpha_2)
            if manual is None:
                missing_latlng.append(country.alpha_2)
                continue
            latlng = manual

        area_km2 = info.info().get("area")
        if area_km2 is None:
            area_km2 = config.MANUAL_AREAS.get(country.alpha_2)
        if area_km2 is None:
            missing_area.append(country.alpha_2)

        resolved.append(
            {
                "alpha_2": country.alpha_2,
                "alpha_3": country.alpha_3,
                "name": country.name,
                "lat": latlng[0],
                "lon": latlng[1],
                "area_km2": area_km2,
            }
        )

    countryinfo_codes = {c.iso(2) for c in all_countries() if c.iso(2)}
    extras_in_countryinfo = sorted(countryinfo_codes - pycountry_codes)

    report = {
        "pycountry_total": len(pycountry_codes),
        "countryinfo_total": len(countryinfo_codes),
        "resolved_total": len(resolved),
        "missing_from_countryinfo": sorted(missing_from_countryinfo),
        "missing_latlng": sorted(missing_latlng),
        "missing_area": sorted(missing_area),
        "extras_in_countryinfo": extras_in_countryinfo,
    }
    return resolved, report


def write_country_list(resolved, path=config.COUNTRY_LIST_CSV):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["alpha_2", "alpha_3", "name", "lat", "lon", "area_km2"])
        writer.writeheader()
        for row in resolved:
            writer.writerow(row)


def write_reconciliation_report(report, path=config.RECONCILIATION_REPORT_JSON):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)


def load_countries(path=config.COUNTRY_LIST_CSV):
    """Read country_list.csv back into a list of {alpha_2, alpha_3, name,
    lat, lon, area_km2} dicts (lat/lon/area_km2 parsed to float)."""
    with open(path, newline="", encoding="utf-8") as f:
        countries = [
            {
                "alpha_2": row["alpha_2"],
                "alpha_3": row["alpha_3"],
                "name": row["name"],
                "lat": float(row["lat"]),
                "lon": float(row["lon"]),
                "area_km2": float(row["area_km2"]) if row["area_km2"] else None,
            }
            for row in csv.DictReader(f)
        ]
    countries.sort(key=lambda c: c["alpha_2"])
    return countries


if __name__ == "__main__":
    resolved, report = build_country_list()
    write_country_list(resolved)
    write_reconciliation_report(report)

    print(f"pycountry total: {report['pycountry_total']}")
    print(f"countryinfo total: {report['countryinfo_total']}")
    print(f"resolved (usable) total: {report['resolved_total']}")
    print(f"missing from countryinfo: {report['missing_from_countryinfo']}")
    print(f"missing latlng: {report['missing_latlng']}")
    print(f"missing area: {report['missing_area']}")
    print(f"extras in countryinfo (ignored): {report['extras_in_countryinfo']}")

    n_missing = len(report["missing_from_countryinfo"]) + len(report["missing_latlng"])
    if n_missing > 10:
        print(
            f"\nWARNING: {n_missing} countries skipped - review "
            f"{config.RECONCILIATION_REPORT_JSON} before proceeding."
        )
