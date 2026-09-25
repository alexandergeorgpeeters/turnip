"""Everything the API needs, loaded once at startup."""
import hashlib
import json
import time
from dataclasses import dataclass, field

from transport import airports, config, country_list, country_points, inland_ports, journey, ports, route_service

from webapp import labels


@dataclass
class AppState:
    service: route_service.RouteService
    countries: list  # country_list.load_countries() dicts
    role_points: dict  # {(alpha_2, role): {"lat", "lon", "source"}}
    info: dict = field(default_factory=dict)
    by_code: dict = field(init=False)

    def __post_init__(self):
        self.by_code = {c["alpha_2"]: c for c in self.countries}


def model_id(params):
    """Short fingerprint of a parameter set, so a shared scenario says which numbers it means."""
    return hashlib.sha1(json.dumps(params.to_dict(), sort_keys=True).encode()).hexdigest()[:8]


def load_state(progress=print):
    """Load inputs and the cached real-km graph (a cold build, ~5 min, if there is none)."""
    started = time.time()
    countries = country_list.load_countries()
    role_points = country_points.load_role_points()
    port_list = ports.load_ports(countries=countries)
    airport_list = airports.load_airports()
    inland_list = inland_ports.load_inland_ports(existing_ports=port_list)
    cached = config.COMBINED_GRAPH_CACHE_PKL.exists()
    progress("Loading the routing graph" if cached else "Building the routing graph (about 5 minutes, once)...")
    km_graph = journey.load_or_build_km_graph(port_list, airport_list, inland_list)
    service = route_service.RouteService(*km_graph, hub_labeler=labels.make_hub_labeler(port_list, airport_list, inland_list))
    progress(f"Ready in {time.time() - started:.0f} s")
    return AppState(
        service, countries, role_points,
        info={
            "graph_nodes": len(km_graph[0].nodes),
            "graph_cache": str(config.COMBINED_GRAPH_CACHE_PKL.name),
            "default_model_id": model_id(config.DEFAULT_COST_PARAMS),
        },
    )
