import json

import pytest

from transport import waterway

pytest.importorskip("geopandas")


def _write_fixture(tmp_path, features, main_rivs=None):
    """A tiny GeoJSON FeatureCollection of LineStrings with an ORD_FLOW
    property each, plus an extra irrelevant property - mirrors HydroRIVERS'
    real column shape closely enough for filter_navigable_rivers/
    build_waterway_geograph, without touching the real (~1.25 GB) shapefile."""
    path = tmp_path / "fixture.geojson"
    geojson = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "ORD_FLOW": ord_flow, "HYRIV_ID": i, "some_other_field": "noise",
                    "MAIN_RIV": (main_rivs[i] if main_rivs else 0), "DIS_AV_CMS": float(100 * (5 - ord_flow)),
                },
                "geometry": {"type": "LineString", "coordinates": coords},
            }
            for i, (coords, ord_flow) in enumerate(features)
        ],
    }
    path.write_text(json.dumps(geojson), encoding="utf-8")
    return path


def test_filter_navigable_rivers_keeps_only_rows_at_or_below_the_threshold(tmp_path):
    path = _write_fixture(
        tmp_path,
        [
            ([(0.0, 0.0), (0.0, 1.0)], 1),
            ([(1.0, 0.0), (1.0, 1.0)], 2),
            ([(2.0, 0.0), (2.0, 1.0)], 4),
            ([(3.0, 0.0), (3.0, 1.0)], 6),
        ],
    )
    result = waterway.filter_navigable_rivers(path, max_ord_flow=3)
    assert sorted(result["ORD_FLOW"]) == [1, 2]


def test_filter_navigable_rivers_reads_only_the_requested_column(tmp_path):
    path = _write_fixture(tmp_path, [([(0.0, 0.0), (0.0, 1.0)], 1)])
    result = waterway.filter_navigable_rivers(path, max_ord_flow=3)
    assert "some_other_field" not in result.columns
    assert "HYRIV_ID" not in result.columns
    assert list(result.columns) == ["ORD_FLOW", "geometry"]


def test_build_waterway_geograph_merges_connected_reaches_and_drops_the_rest(tmp_path):
    path = _write_fixture(
        tmp_path,
        [
            ([(0.0, 0.0), (0.0, 1.0)], 1),  # connects to the next reach at (0, 1)
            ([(0.0, 1.0), (0.0, 2.0)], 2),
            ([(5.0, 5.0), (5.0, 6.0)], 6),  # ORD_FLOW 6 > threshold - filtered out entirely
        ],
    )
    graph = waterway.build_waterway_geograph(
        shp_path=path,
        filtered_geojson_path=tmp_path / "filtered.geojson",
        max_ord_flow=3,
        precision=4,
        pct_to_keep=100,
        use_cache=False,
        selection="discharge",
    )
    assert len(graph.nodes) == 3  # the two connected reaches merge into a 3-node path; the isolated reach is gone
    edges = graph.graph_object.graph
    total_weight = sum(w for row in edges for w in row.values())
    # two 111.19km-ish (1 deg of great-circle at the equator-ish latitude) edges, each counted twice (undirected)
    assert 400 < total_weight < 460


def test_build_waterway_geograph_reuses_the_cached_geojson_on_a_second_call(tmp_path):
    shp_path = _write_fixture(tmp_path, [([(0.0, 0.0), (0.0, 1.0)], 1)])
    cache_path = tmp_path / "filtered.geojson"

    first = waterway.build_waterway_geograph(
        shp_path=shp_path, filtered_geojson_path=cache_path, max_ord_flow=3, use_cache=True, selection="discharge"
    )
    assert cache_path.exists()

    shp_path.unlink()  # if the second call re-reads shp_path, this raises
    second = waterway.build_waterway_geograph(
        shp_path=shp_path, filtered_geojson_path=cache_path, max_ord_flow=3, use_cache=True, selection="discharge"
    )
    assert second.nodes == first.nodes


# --- navigable-river whitelist ---


def _write_whitelist(tmp_path, rows):
    path = tmp_path / "navigable_rivers.csv"
    lines = ["system,anchor_lat,anchor_lon,max_ord_flow,source,note"] + rows
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_load_navigable_rivers_parses_rows_and_skips_commented_candidates(tmp_path):
    path = _write_whitelist(tmp_path, [
        "Rhine,51.45,6.75,4,UNECE,anchor Duisburg",
        "#Niger,13.5,2.1,4,excluded,left out on purpose",
    ])

    entries = waterway.load_navigable_rivers(path)

    assert entries == [{"system": "Rhine", "anchor_lat": 51.45, "anchor_lon": 6.75, "max_ord_flow": 4, "clip": None,
                        "source": "UNECE", "note": "anchor Duisburg"}]


def test_load_navigable_rivers_parses_the_optional_clip_box(tmp_path):
    path = tmp_path / "navigable_rivers.csv"
    path.write_text(
        "system,anchor_lat,anchor_lon,max_ord_flow,clip,source,note\n"
        "Congo,-4.3,15.3,2,15.0 -5.0 26.0 3.0,GIW,stretch\n"
        "Rhine,51.45,6.75,4,,GIW,whole\n",
        encoding="utf-8",
    )

    entries = waterway.load_navigable_rivers(path)

    assert entries[0]["clip"] == (15.0, -5.0, 26.0, 3.0)
    assert entries[1]["clip"] is None


@pytest.mark.parametrize("bad", ["1 2 3", "5 0 1 3", "a b c d"])
def test_load_navigable_rivers_rejects_a_malformed_clip(tmp_path, bad):
    path = tmp_path / "navigable_rivers.csv"
    path.write_text(f"system,anchor_lat,anchor_lon,max_ord_flow,clip,source,note\nX,0,0,4,{bad},s,n\n", encoding="utf-8")

    with pytest.raises(ValueError):
        waterway.load_navigable_rivers(path)


def _river_fixture(tmp_path):
    # system 7: a big main stem (ORD_FLOW 2) and a small tributary (ORD_FLOW 4), touching at (0, 1)
    # system 9: a navigable-sized river (ORD_FLOW 3) far away - not whitelisted
    return _write_fixture(
        tmp_path,
        [
            ([(0.0, 0.0), (0.0, 1.0)], 2),
            ([(0.0, 1.0), (1.0, 1.0)], 4),
            ([(20.0, 20.0), (20.0, 21.0)], 3),
        ],
        main_rivs=[7, 7, 9],
    )


def test_resolve_main_rivers_picks_the_highest_discharge_reach_near_the_anchor(tmp_path):
    path = _river_fixture(tmp_path)
    entries = [{"system": "A", "anchor_lat": 1.0, "anchor_lon": 0.0, "max_ord_flow": 4}]  # on the junction (lon 0, lat 1)

    assert waterway.resolve_main_rivers(path, entries) == {"A": 7}


def test_resolve_main_rivers_fails_loudly_when_the_anchor_is_nowhere_near_a_river(tmp_path):
    path = _river_fixture(tmp_path)
    entries = [{"system": "Nowhere", "anchor_lat": -50.0, "anchor_lon": -50.0, "max_ord_flow": 4}]

    with pytest.raises(ValueError, match="Nowhere"):
        waterway.resolve_main_rivers(path, entries)


def test_filter_whitelisted_rivers_keeps_only_whitelisted_systems_up_to_their_class(tmp_path):
    path = _river_fixture(tmp_path)
    entries = [{"system": "A", "anchor_lat": 1.0, "anchor_lon": 0.0, "max_ord_flow": 3}]

    kept = waterway.filter_whitelisted_rivers(path, entries)

    assert sorted(kept["ORD_FLOW"]) == [2]  # the ORD_FLOW 4 tributary is too small; system 9 is not listed
    assert set(kept.columns) == {"MAIN_RIV", "ORD_FLOW", "geometry"}  # only the needed columns
    assert set(kept["MAIN_RIV"]) == {7}


def test_filter_whitelisted_rivers_uses_the_loosest_class_when_two_rows_share_a_system(tmp_path):
    path = _river_fixture(tmp_path)
    entries = [
        {"system": "A", "anchor_lat": 0.0, "anchor_lon": 0.0, "max_ord_flow": 2},
        {"system": "A tributary", "anchor_lat": 1.0, "anchor_lon": 1.0, "max_ord_flow": 4},
    ]

    kept = waterway.filter_whitelisted_rivers(path, entries)

    assert sorted(kept["ORD_FLOW"]) == [2, 4]


def test_filter_whitelisted_rivers_clip_keeps_only_reaches_touching_the_box(tmp_path):
    path = _river_fixture(tmp_path)
    # the ORD_FLOW 2 reach runs (0,0)-(0,1) and the tributary (0,1)-(1,1); the box covers only lon > 0.5
    entries = [{"system": "A", "anchor_lat": 1.0, "anchor_lon": 0.0, "max_ord_flow": 4, "clip": (0.5, 0.5, 2.0, 2.0)}]

    kept = waterway.filter_whitelisted_rivers(path, entries)

    assert sorted(kept["ORD_FLOW"]) == [4]  # the main stem at lon 0 is outside the box


def test_filter_whitelisted_rivers_an_unclipped_entry_keeps_the_whole_system(tmp_path):
    path = _river_fixture(tmp_path)
    entries = [
        {"system": "A", "anchor_lat": 1.0, "anchor_lon": 0.0, "max_ord_flow": 4, "clip": (0.5, 0.5, 2.0, 2.0)},
        {"system": "A again", "anchor_lat": 0.0, "anchor_lon": 0.0, "max_ord_flow": 4, "clip": None},
    ]

    kept = waterway.filter_whitelisted_rivers(path, entries)

    assert sorted(kept["ORD_FLOW"]) == [2, 4]


def test_build_waterway_geograph_defaults_to_the_whitelist(tmp_path):
    shp = _river_fixture(tmp_path)
    csv_path = _write_whitelist(tmp_path, ["A,1.0,0.0,4,test,fixture"])

    graph = waterway.build_waterway_geograph(
        shp_path=shp, filtered_geojson_path=tmp_path / "navigable.geojson", navigable_rivers_path=csv_path,
        precision=4, pct_to_keep=100, use_cache=False,
    )

    assert len(graph.nodes) == 3  # system 7's two touching reaches; the far system 9 is not whitelisted


def test_build_waterway_geograph_rejects_an_unknown_selection(tmp_path):
    with pytest.raises(ValueError, match="selection"):
        waterway.build_waterway_geograph(shp_path=tmp_path / "x.shp", selection="everything")


def test_selection_fingerprint_follows_the_whitelist_file_and_the_selection(tmp_path):
    a = _write_whitelist(tmp_path, ["Rhine,51.45,6.75,4,UNECE,x"])
    before = waterway.selection_fingerprint("whitelist", a)
    assert before.startswith("whitelist:") and before == waterway.selection_fingerprint("whitelist", a)

    a.write_text(a.read_text(encoding="utf-8") + "Danube,47.5,19.05,4,UNECE,y\n", encoding="utf-8")
    assert waterway.selection_fingerprint("whitelist", a) != before  # an edited whitelist is a different network

    assert waterway.selection_fingerprint("discharge").startswith("discharge:")
