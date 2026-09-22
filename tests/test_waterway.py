import json

import pytest

from transport import waterway

pytest.importorskip("geopandas")


def _write_fixture(tmp_path, features):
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
                "properties": {"ORD_FLOW": ord_flow, "HYRIV_ID": i, "some_other_field": "noise"},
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
        shp_path=shp_path, filtered_geojson_path=cache_path, max_ord_flow=3, use_cache=True
    )
    assert cache_path.exists()

    shp_path.unlink()  # if the second call re-reads shp_path, this raises
    second = waterway.build_waterway_geograph(
        shp_path=shp_path, filtered_geojson_path=cache_path, max_ord_flow=3, use_cache=True
    )
    assert second.nodes == first.nodes
