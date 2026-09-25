"""The API and the static frontend. `create_app(state)` takes the loaded state, so tests
can serve a tiny synthetic graph."""
import time
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from transport import config, cost_model

from webapp import schema, state as state_module

STATIC_DIR = Path(__file__).parent / "static"
ROLES = ("cultivation", "processing", "consumption")
MIN_STOPS, MAX_STOPS = 2, 5


class StopIn(BaseModel):
    iso2: str
    role: Optional[str] = None  # None: cultivation first, consumption last, processing between


class RouteRequest(BaseModel):
    stops: list[StopIn] = Field(min_length=MIN_STOPS, max_length=MAX_STOPS)
    classes: list[str]  # one per leg
    params: dict = Field(default_factory=dict)  # partial CostParams.to_dict(); missing values are the defaults
    compare_default: bool = False
    points: str = "roles"  # "roles" (role points) or "centroid"


class TableRequest(BaseModel):
    params: dict = Field(default_factory=dict)


def default_role(index, n_stops):
    if index == 0:
        return "cultivation"
    return "consumption" if index == n_stops - 1 else "processing"


def create_app(state):
    app = FastAPI(title="Transport model", docs_url="/api/docs", openapi_url="/api/openapi.json")
    defaults = config.DEFAULT_COST_PARAMS

    def parse_params(payload):
        try:
            return defaults.from_dict(payload, defaults)
        except (ValueError, TypeError) as error:
            raise HTTPException(422, f"invalid parameters: {error}") from error

    def stop_point(stop, index, n_stops, points):
        country = state.by_code.get(stop.iso2)
        if country is None:
            raise HTTPException(422, f"unknown country {stop.iso2!r}")
        role = stop.role or default_role(index, n_stops)
        if role not in ROLES:
            raise HTTPException(422, f"unknown role {role!r}")
        found = state.role_points.get((stop.iso2, role)) if points == "roles" else None
        lat, lon, source = (found["lat"], found["lon"], found["source"]) if found else (country["lat"], country["lon"], "centroid")
        return {
            "iso2": stop.iso2, "name": country["name"], "role": role if points == "roles" else None,
            "lat": lat, "lon": lon, "source": source, "area_km2": country.get("area_km2"),
        }

    @app.get("/api/meta")
    def meta():
        countries = []
        for c in state.countries:
            points = {role: [p["lat"], p["lon"]] for role in ROLES if (p := state.role_points.get((c["alpha_2"], role)))}
            countries.append({"iso2": c["alpha_2"], "name": c["name"], "centroid": [c["lat"], c["lon"]], "points": points})
        return {
            "countries": countries,
            "classes": schema.product_classes(),
            "modes": schema.MODE_LABELS,
            "hub_types": schema.HUB_LABELS,
            "defaults": defaults.to_dict(),
            "param_groups": schema.param_groups(),
            "roles": ROLES,
            "max_stops": MAX_STOPS,
            "model": {**state.info, "default_model_id": state_module.model_id(defaults)},
        }

    @app.post("/api/cost-table")
    def cost_table(request: TableRequest):
        params = parse_params(request.params)
        return {
            "model_id": state_module.model_id(params),
            "classes": {
                c["id"]: cost_model.class_cost_table(params, c["urgency"], c["temperature"]) for c in schema.product_classes()
            },
        }

    @app.post("/api/route")
    def route(request: RouteRequest):
        started = time.time()
        if len(request.classes) != len(request.stops) - 1:
            raise HTTPException(422, "need exactly one product class per leg")
        for name in request.classes:
            if name not in config.PRODUCT_CLASSES:
                raise HTTPException(422, f"unknown product class {name!r}")
        if request.points not in ("roles", "centroid"):
            raise HTTPException(422, f"points must be 'roles' or 'centroid', not {request.points!r}")
        params = parse_params(request.params)
        edited = params != defaults
        points = [stop_point(s, i, len(request.stops), request.points) for i, s in enumerate(request.stops)]

        legs = []
        for (a, b), class_name in zip(zip(points, points[1:]), request.classes):
            bundle = config.PRODUCT_CLASSES[class_name]
            urgency, temperature = bundle["urgency"], bundle["temperature"]
            args = ((a["lat"], a["lon"]), (b["lat"], b["lon"]))
            areas = {"area_a": a["area_km2"], "area_b": b["area_km2"]}
            legs.append({
                "from": a, "to": b, "class": class_name,
                "result": state.service.route_leg(*args, params, urgency, temperature, **areas),
                "default": (
                    state.service.route_leg(*args, defaults, urgency, temperature, **areas)
                    if request.compare_default and edited else None
                ),
            })
        return {
            "legs": legs,
            "total": _totals([leg["result"] for leg in legs]),
            "default_total": _totals([leg["default"] for leg in legs]) if legs[0]["default"] else None,
            "edited": edited,
            "model_id": state_module.model_id(params),
            "elapsed_s": round(time.time() - started, 2),
        }

    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app


def _totals(results):
    """Sum of the legs, or None if any leg is undecidable."""
    if any(r is None or not r["ok"] for r in results):
        return None
    return {
        "cost": round(sum(r["total_cost_eur_per_tonne"] for r in results), 2),
        "km": round(sum(r["total_km"] for r in results), 1),
        "hours": sum(r["hours"] for r in results),
        "money": sum(r["breakdown"]["money"] for r in results),
        "time": sum(r["breakdown"]["time"] for r in results),
    }
