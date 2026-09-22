from transport import inland_ports

UNLOCODE_HEADER = "Change,Country,Location,Name,NameWoDiacritics,Subdivision,Status,Function,Date,IATA,Coordinates,Remarks"


def _row(country="DE", location="XXX", name="Test", function="1-------", coordinates="5128N 00645E"):
    return f",{country},{location},{name},{name},,RL,{function},0207,,{coordinates},"


def _write_fixture(tmp_path, rows):
    path = tmp_path / "unlocode.csv"
    path.write_text("\n".join([UNLOCODE_HEADER, *rows]) + "\n", encoding="utf-8")
    return path


# --- parse_unlocode_coordinates ---


def test_parse_unlocode_coordinates_north_east():
    assert inland_ports.parse_unlocode_coordinates("4230N 00131E") == (42.5, 1.5166666666666666)


def test_parse_unlocode_coordinates_south_west():
    lat, lon = inland_ports.parse_unlocode_coordinates("3345S 07023W")
    assert lat < 0 and lon < 0
    assert abs(lat - (-33.75)) < 1e-9
    assert abs(lon - (-70.38333333333334)) < 1e-9


def test_parse_unlocode_coordinates_blank_is_none():
    assert inland_ports.parse_unlocode_coordinates("") is None
    assert inland_ports.parse_unlocode_coordinates(None) is None
    assert inland_ports.parse_unlocode_coordinates("   ") is None


def test_parse_unlocode_coordinates_malformed_is_none():
    assert inland_ports.parse_unlocode_coordinates("not a coordinate") is None
    assert inland_ports.parse_unlocode_coordinates("4230N") is None


# --- load_inland_port_candidates ---


def test_candidates_keeps_only_port_flagged_rows_with_coordinates(tmp_path):
    rows = [
        _row(location="POR", function="1-------", coordinates="5128N 00645E"),  # port + coords -> kept
        _row(location="NOC", function="1-------", coordinates=""),  # port, no coords -> dropped
        _row(location="NOP", function="-2345---", coordinates="4812N 01622E"),  # no port flag -> dropped
    ]
    candidates = inland_ports.load_inland_port_candidates(_write_fixture(tmp_path, rows))
    assert [c["locode"] for c in candidates] == ["DEPOR"]
    assert candidates[0]["alpha_2"] == "DE"
    assert candidates[0]["name"] == "Test"


def test_candidates_country_code_is_used_directly_no_fuzzy_matching(tmp_path):
    rows = [_row(country="NL", location="RTM", name="Rotterdam", function="1-------", coordinates="5155N 00430E")]
    candidates = inland_ports.load_inland_port_candidates(_write_fixture(tmp_path, rows))
    assert candidates[0]["alpha_2"] == "NL"


# --- load_inland_ports ---


def _line_geograph(nodes):
    from scgraph.geograph import GeoGraph

    graph = [{} for _ in nodes]
    for i in range(len(nodes) - 1):
        graph[i][i + 1] = 1.0
        graph[i + 1][i] = 1.0
    return GeoGraph(graph=graph, nodes=[list(n) for n in nodes])


def test_load_inland_ports_keeps_a_candidate_near_the_waterway_network(tmp_path):
    rows = [_row(location="NBY", function="1-------", coordinates="5100N 00700E")]  # ~51.0, 7.0
    waterway = _line_geograph([(51.0, 7.02), (51.5, 7.5)])  # ~1.4km from the candidate
    result = inland_ports.load_inland_ports(waterway_geograph=waterway, path=_write_fixture(tmp_path, rows))
    assert len(result) == 1


def test_load_inland_ports_drops_a_candidate_far_from_the_waterway_network(tmp_path):
    rows = [_row(location="FAR", function="1-------", coordinates="0000N 00000E")]  # equator, far from anything
    waterway = _line_geograph([(51.0, 7.0), (51.5, 7.5)])
    result = inland_ports.load_inland_ports(waterway_geograph=waterway, path=_write_fixture(tmp_path, rows))
    assert result == []


def test_load_inland_ports_drops_a_candidate_coincident_with_an_existing_port(tmp_path):
    rows = [_row(location="DUP", function="1-------", coordinates="5100N 00700E")]  # ~51.0, 7.0
    waterway = _line_geograph([(51.0, 7.0), (51.5, 7.5)])
    existing = [{"lat": 51.001, "lon": 7.001}]  # ~0.1km away - essentially the same hub
    result = inland_ports.load_inland_ports(
        waterway_geograph=waterway, existing_ports=existing, path=_write_fixture(tmp_path, rows)
    )
    assert result == []


def test_load_inland_ports_respects_a_custom_snap_km(tmp_path):
    rows = [_row(location="MID", function="1-------", coordinates="5100N 00700E")]  # ~51.0, 7.0
    waterway = _line_geograph([(51.5, 7.5), (52.0, 8.0)])  # ~70km from the candidate
    far = inland_ports.load_inland_ports(waterway_geograph=waterway, snap_km=15, path=_write_fixture(tmp_path, rows))
    near = inland_ports.load_inland_ports(waterway_geograph=waterway, snap_km=100, path=_write_fixture(tmp_path, rows))
    assert far == []
    assert len(near) == 1
