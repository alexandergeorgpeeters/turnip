# The local webapp

> **What this is:** how to run the map app that shows a route and lets you change every cost parameter, how it is built, and how to share it.
> **Read this when:** you want to look at a journey instead of a CSV row, tune the cost model interactively, or hand the tool to someone else.

## Run it

```
python -m venv .venv
.venv/Scripts/activate              # or source .venv/bin/activate
pip install -r requirements-web.txt
pip install -e .
python scripts/fetch_data.py       # the four graph inputs, ~570 MB, skips what you already have
python -m webapp                   # from the repository root; opens http://localhost:8000
```

The first run has no cached routing graph and builds it (about 5 minutes, once, with `geopandas` from `requirements-web.txt`); every later start loads it in about 20 seconds. Afterwards the raw HydroRIVERS files (`data/external/HydroRIVERS_v10_shp.zip` and `data/external/extracted/HydroRIVERS_v10_shp/`, ~2.7 GB) are no longer needed and can be deleted. Options: `--port`, `--no-browser`, `--host 0.0.0.0` (serves your network with **no authentication**; use only on a trusted network). Needs about 2 GB of RAM. The role-point rasters are not needed: the committed `data/raw/country_role_points.csv` holds the points.

## What you see

- **Route bar.** Country 1, product class, country 2, product class, country 3. Up to five stops; each leg has its own class. Type a country or click it on the map. "Points in a country" chooses the representative points (where the crop grows, is processed, is eaten, from the committed role points) or the country centre.
- **Map and panel.** The cheapest route per leg, coloured by mode (also dashed differently), the hubs it changes mode at with their names and waiting hours, and where the cost goes: freight versus time, per mode, per leg.
- **Danger zone.** Every cost parameter: speeds, freight rates, refrigeration surcharge, value of time, layover hours, the road rest rule, air fixed cost. Changed values are highlighted; the grey line on the map and the "vs defaults" figure show what the default parameters give. "Copy link" puts the whole scenario in the URL; "Save scenario" writes a JSON file another user can load.
- **What the parameters add up to.** EUR per tonne per 1,000 km for each mode and class, and the cost of a hub stop: the numbers the router compares.

## How it works

`webapp/app.py` (FastAPI) serves `webapp/static/` (plain JS and vendored Leaflet, no build step, works offline) and three endpoints: `GET /api/meta`, `POST /api/route`, `POST /api/cost-table` (interactive docs at `/api/docs`). Routing is `src/transport/route_service.py`:

1. `cost_model.CostParams` (defaults from the registry `data/params/cost_parameters.csv`, whose `low`/`high` are shown as the plausible range of a parameter once filled in) is merged with the request's overrides, validated, and turned into the per-class price bundle (`cost_model.build_class_bundle`, the same code that builds `config.PRODUCT_CLASSES`).
2. `routing_engine` prices the shared real-km graph under that bundle with one numpy expression (~0.2 s) and searches it with scipy's Dijkstra (~0.2 s from a new origin, instant from a repeated one). Priced graphs are kept per parameter set.
3. `journey.journey_for_pair_with_road_fallback(with_path=True)` snaps the points, searches, adds the approach legs and does the no-path retry, exactly as the pipeline does, and returns the path.
4. `route_service` turns the path into simplified polylines, hub stops and a cost breakdown that **must add up to the journey's own cost** (checked on every leg; a mismatch raises instead of showing a wrong chart).

The scgraph engine (`RouteService(engine="scgraph")`) is kept as the reference; both give identical routes and costs ([decision 0018](../decisions/0018-webapp-and-vectorised-engine.md), `scripts/spike_fast_engine.py`).

## What it will not do

Parameters that change the graph itself (`HUB_CONNECT_MAX_KM`, which ports and airports are hubs, the waterway whitelist) are not in the danger zone: they need the graph rebuilt (~5 minutes, [parameters](../reference/parameters.md)). The webapp reads the real-km graph cache and never writes checkpoints or outputs, so it cannot make the committed CSVs stale, but the CSVs are not the app's data either: it recomputes every route.

## Sharing it

The repository is the distribution: others clone it, run the four commands above, and get the same app on their machine (no data is redistributed; `fetch_data.py` downloads from the original sources, [setup](setup.md) lists licences). To pass on a scenario, send the link's `#...` part or a saved scenario file; a scenario names only the parameters that differ from the defaults, so it stays valid if the defaults are retuned (the header shows how many parameters differ).

## Regenerating the map outlines

`webapp/static/data/countries.json` (committed, 1 MB, Natural Earth) is built by `scripts/build_webapp_geo.py` from the boundaries zip in [setup](setup.md); you only need it to change the outlines.

## Tests

`python -m pytest -q` covers the cost model, the route service on both engines, the API (FastAPI test client on a tiny synthetic graph) and the downloader (mocked). The frontend has no automated tests; it was exercised in a browser against the real graph.
