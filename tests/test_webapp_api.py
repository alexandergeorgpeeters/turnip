import pytest

pytest.importorskip("fastapi")
pytest.importorskip("scipy")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402
from scgraph.geograph import GeoGraph  # noqa: E402

from transport import config, journey, route_service  # noqa: E402
from webapp import app as app_module, labels, schema, state as state_module  # noqa: E402


def _corridor():
    """road A0-A1 = sea port = sea ~~~ sea = sea port = road B0-B1 (see test_route_service)."""
    nodes = [[0.0, 0.0], [0.0, 1.0], [0.0, 20.1], [0.0, 21.0], [0.0, 1.0], [0.0, 20.0], [0.0, 1.1], [0.0, 20.0]]
    graph = [
        {1: 110.0}, {0: 110.0, 4: 5.0}, {3: 100.0, 5: 5.0}, {2: 100.0},
        {1: 5.0, 6: 5.0}, {2: 5.0, 7: 5.0}, {4: 5.0, 7: 2000.0}, {5: 5.0, 6: 2000.0},
    ]
    ranges = [journey.ModeRange(0, 4, "road"), journey.ModeRange(4, 6, "connector"), journey.ModeRange(6, 8, "sea")]
    return GeoGraph(graph=graph, nodes=nodes), ranges, journey.compute_components(graph), [journey.HubTypeRange(4, 6, "sea_port")]


@pytest.fixture(scope="module")
def client():
    countries = [
        {"alpha_2": "AA", "alpha_3": "AAA", "name": "Aland", "lat": 0.0, "lon": 0.0, "area_km2": 1e6},
        {"alpha_2": "BB", "alpha_3": "BBB", "name": "Bland", "lat": 0.0, "lon": 21.0, "area_km2": 1e6},
        {"alpha_2": "CC", "alpha_3": "CCC", "name": "Cland", "lat": 0.0, "lon": 20.1, "area_km2": 1e6},
    ]
    role_points = {
        ("AA", "cultivation"): {"lat": 0.0, "lon": 0.0, "source": "raster_medoid"},
        ("BB", "processing"): {"lat": 0.0, "lon": 21.0, "source": "raster_medoid"},
        ("CC", "consumption"): {"lat": 0.0, "lon": 20.1, "source": "centroid_fallback"},
    }
    service = route_service.RouteService(*_corridor())
    return TestClient(app_module.create_app(state_module.AppState(service, countries, role_points, info={"graph_nodes": 8})))


def route(client, **body):
    body.setdefault("stops", [{"iso2": "AA"}, {"iso2": "BB"}, {"iso2": "CC"}])
    body.setdefault("classes", ["medium_ambient", "fast_ambient"])
    return client.post("/api/route", json=body)


def test_meta_lists_countries_classes_defaults_and_the_parameter_schema(client):
    meta = client.get("/api/meta").json()
    assert [c["iso2"] for c in meta["countries"]] == ["AA", "BB", "CC"]
    assert meta["countries"][0]["points"]["cultivation"] == [0.0, 0.0]
    assert {c["id"] for c in meta["classes"]} == set(config.PRODUCT_CLASSES)
    assert meta["defaults"]["speed_kmh"]["road"] == 65
    keys = [p["key"] for group in meta["param_groups"] for p in group["params"]]
    assert "transfer_hours.sea_port" in keys and "vot_eur_per_tonne_hour.fast" in keys
    assert meta["model"]["default_model_id"]


def test_every_schema_key_is_a_real_parameter_and_its_default_is_inside_its_range():
    defaults = config.DEFAULT_COST_PARAMS.to_dict()
    for group in schema.param_groups():
        for p in group["params"]:
            value = defaults
            for part in p["key"].split("."):
                value = value[part]
            assert p["min"] <= value <= p["max"], p["key"]


def test_three_country_route_has_two_legs_with_their_own_class(client):
    body = route(client).json()
    assert [leg["class"] for leg in body["legs"]] == ["medium_ambient", "fast_ambient"]
    first, second = body["legs"]
    assert first["result"]["ok"] and first["result"]["mode_sequence"] == "road,sea,road"
    assert second["result"]["ok"] and second["result"]["mode_sequence"] == "road"
    assert (first["from"]["role"], first["to"]["role"], second["to"]["role"]) == ("cultivation", "processing", "consumption")
    assert second["to"]["source"] == "centroid_fallback"
    assert body["total"]["cost"] == pytest.approx(first["result"]["total_cost_eur_per_tonne"] + second["result"]["total_cost_eur_per_tonne"])
    assert not body["edited"] and body["default_total"] is None


def test_editing_a_parameter_changes_the_cost_and_reports_the_default_route(client):
    body = route(client, params={"transfer_hours": {"sea_port": 0}}, compare_default=True).json()
    assert body["edited"]
    leg = body["legs"][0]
    assert leg["result"]["total_cost_eur_per_tonne"] < leg["default"]["total_cost_eur_per_tonne"]
    assert body["total"]["cost"] < body["default_total"]["cost"]
    assert body["model_id"] != route(client).json()["model_id"]


def test_compare_default_is_skipped_when_nothing_was_edited(client):
    assert route(client, compare_default=True).json()["legs"][0]["default"] is None


def test_centroid_mode_ignores_role_points(client):
    body = route(client, points="centroid").json()
    assert body["legs"][0]["to"]["source"] == "centroid" and body["legs"][0]["to"]["role"] is None


def test_an_explicit_role_overrides_the_default(client):
    stops = [{"iso2": "AA", "role": "cultivation"}, {"iso2": "CC", "role": "consumption"}]
    body = route(client, stops=stops, classes=["slow_ambient"]).json()
    assert body["legs"][0]["result"]["ok"]


@pytest.mark.parametrize("body, message", [
    ({"classes": ["medium_ambient"]}, "one product class per leg"),
    ({"classes": ["medium_ambient", "warm_soggy"]}, "unknown product class"),
    ({"stops": [{"iso2": "AA"}, {"iso2": "ZZ"}], "classes": ["medium_ambient"]}, "unknown country"),
    ({"stops": [{"iso2": "AA", "role": "boss"}, {"iso2": "BB"}], "classes": ["medium_ambient"]}, "unknown role"),
    ({"params": {"speed_kmh": {"road": 0}}}, "invalid parameters"),
    ({"params": {"warp_drive": 9}}, "invalid parameters"),
    ({"points": "vibes"}, "points must be"),
])
def test_bad_requests_are_422_with_a_reason(client, body, message):
    response = route(client, **body)
    assert response.status_code == 422
    assert message in str(response.json()["detail"])


def test_a_single_stop_or_too_many_are_rejected(client):
    assert route(client, stops=[{"iso2": "AA"}], classes=[]).status_code == 422
    six = [{"iso2": "AA"}] * 6
    assert route(client, stops=six, classes=["medium_ambient"] * 5).status_code == 422


def test_undecidable_leg_is_reported_and_the_total_is_null():
    combined_km, ranges, _components, hub_types = _corridor()
    combined_km.graph_object.graph[4] = {}
    combined_km.graph_object.graph[1] = {0: 110.0}
    combined_km.graph_object.graph[6] = {7: 2000.0}
    service = route_service.RouteService(combined_km, ranges, journey.compute_components(combined_km.graph_object.graph), hub_types)
    countries = [{"alpha_2": "AA", "name": "A", "lat": 0.0, "lon": 0.0}, {"alpha_2": "BB", "name": "B", "lat": 0.0, "lon": 21.0}]
    client = TestClient(app_module.create_app(state_module.AppState(service, countries, {})))
    body = route(client, stops=[{"iso2": "AA"}, {"iso2": "BB"}], classes=["medium_ambient"]).json()
    assert body["legs"][0]["result"] == {"ok": False, "reason": "no_path"}
    assert body["total"] is None


def test_cost_table_follows_the_parameters(client):
    base = client.post("/api/cost-table", json={}).json()["classes"]["medium_ambient"]
    fast_rail = client.post("/api/cost-table", json={"params": {"speed_kmh": {"rail": 60}}}).json()["classes"]["medium_ambient"]
    assert base["modes"]["rail"]["total"] > fast_rail["modes"]["rail"]["total"]
    assert base["hub_stop"]["sea_port"] == pytest.approx(config.TRANSFER_TIME_HOURS["sea_port"] * config.URGENCY_VOT_EUR_PER_TONNE_HOUR["medium"])


def test_index_page_is_served(client):
    response = client.get("/")
    assert response.status_code == 200 and "<html" in response.text.lower()


def test_hub_labeler_names_the_nearest_matching_hub_within_range():
    label = labels.make_hub_labeler(
        [{"name": "RIO DE JANEIRO", "alpha_2": "BR", "lat": -22.9, "lon": -43.2}],
        [{"name": "Dubai International Airport", "alpha_2": "AE", "lat": 25.25, "lon": 55.36}],
        [{"name": "Duisburg", "alpha_2": "DE", "lat": 51.43, "lon": 6.76}],
    )
    assert label(-22.9, -43.2, "sea_port") == "Rio de Janeiro (BR) seaport"
    assert label(25.25, 55.37, "hub") == "Dubai International Airport (AE)"
    assert label(51.44, 6.75, "hub") == "Duisburg (DE) inland port"
    assert label(25.25, 55.37, "sea_port") is None  # an airport is not a seaport
    assert label(0.0, 0.0, "hub") is None


def test_schema_takes_the_plausible_range_from_the_registry(monkeypatch):
    params = {p["key"]: p for group in schema.param_groups() for p in group["params"]}
    assert set(params) == set(config.COST_PARAM_META)  # every registry key is editable, and nothing else
    meta = {**config.COST_PARAM_META, "speed_kmh.sea": {"low": 20, "high": 40}}
    monkeypatch.setattr(config, "COST_PARAM_META", meta)
    params = {p["key"]: p for group in schema.param_groups() for p in group["params"]}
    assert (params["speed_kmh.sea"]["low"], params["speed_kmh.sea"]["high"]) == (20, 40)
    assert (params["speed_kmh.sea"]["min"], params["speed_kmh.sea"]["max"]) == (1, 2000)  # the hard limits stay
    assert params["speed_kmh.road"]["low"] == config.COST_PARAM_META["speed_kmh.road"]["low"]
