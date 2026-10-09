"""What the UI needs to know about the cost parameters and product classes: labels,
units, validity limits and plain-language help. The default VALUES are never repeated
here - they come from config.DEFAULT_COST_PARAMS - and neither are the plausible
ranges: `low`/`high` come from the registry (config.COST_PARAM_META), None where the
registry has none yet. `min`/`max` are the wide limits of what the input accepts."""
from transport import config

MODE_LABELS = {"road": "Road", "rail": "Rail", "sea": "Sea", "air": "Air", "waterway": "Inland waterway", "ferry": "Ro-Ro ferry"}
HUB_LABELS = {"sea_port": "Seaport", "hub": "Airport or inland port", "ferry_terminal": "Ferry terminal"}
URGENCY_LABELS = {
    "slow": ("Slow", "Does not spoil; waiting costs almost nothing (grain, sugar, green coffee)."),
    "medium": ("Medium", "Keeps for weeks (fruit, meat, dairy): time has a moderate price."),
    "fast": ("Fast", "Keeps for days (cut flowers, fresh fish, lettuce): every hour is expensive."),
}
TEMPERATURE_LABELS = {"ambient": "ambient", "refrigerated": "refrigerated"}


def product_classes():
    out = []
    for name, bundle in config.PRODUCT_CLASSES.items():
        urgency, temperature = bundle["urgency"], bundle["temperature"]
        title, help_text = URGENCY_LABELS[urgency]
        out.append({
            "id": name, "urgency": urgency, "temperature": temperature,
            "label": f"{title}, {TEMPERATURE_LABELS[temperature]}", "help": help_text,
        })
    return out


def _mode_params(key, unit, lo, hi, step):
    return [
        {"key": f"{key}.{mode}", "label": label, "unit": unit, "min": lo, "max": hi, "step": step}
        for mode, label in MODE_LABELS.items()
    ]


def param_groups():
    """The danger zone: groups of editable parameters. `key` is a dotted path into
    CostParams.to_dict() ("speed_kmh.road" -> {"speed_kmh": {"road": ...}})."""
    groups = _param_groups()
    for group in groups:
        for p in group["params"]:
            meta = config.COST_PARAM_META.get(p["key"], {})
            p["low"], p["high"] = meta.get("low"), meta.get("high")
    return groups


def _param_groups():
    return [
        {
            "id": "speed", "title": "Transport speed",
            "help": "Average door-to-door speed of each mode, waits excluded. Time in transit is priced at the value of time, so slower modes cost more per km for urgent goods.",
            "params": _mode_params("speed_kmh", "km/h", 1, 2000, 1),
        },
        {
            "id": "money", "title": "Freight rate",
            "help": "Money cost of moving one tonne one km, before any refrigeration surcharge. Air's rate is the all-in price at the air anchor distance (below).",
            "params": _mode_params("money_per_tkm", "EUR / tonne-km", 0, 5, 0.001),
        },
        {
            "id": "reefer", "title": "Refrigeration surcharge",
            "help": "Extra freight cost when the class is refrigerated, as a fraction of the freight rate (0.30 = +30%).",
            "params": _mode_params("reefer_surcharge", "fraction", 0, 5, 0.01),
        },
        {
            "id": "vot", "title": "Value of time",
            "help": "What one hour of one tonne in transit is worth, per urgency tier. The most judgment-heavy numbers in the model: raising fresh's makes fast modes win.",
            "params": [
                {"key": f"vot_eur_per_tonne_hour.{u}", "label": title, "unit": "EUR / tonne-hour", "min": 0, "max": 500, "step": 0.1}
                for u, (title, _help) in URGENCY_LABELS.items()
            ],
        },
        {
            "id": "transfer", "title": "Layover at hubs",
            "help": "Hours a shipment waits at every mode change (customs, vessel dwell, handling), priced at the value of time. Seaports are far slower than other hubs; a ferry terminal (check-in, next sailing, unloading) is charged at each end of a crossing.",
            "params": [
                {"key": f"transfer_hours.{h}", "label": label, "unit": "hours", "min": 0, "max": 1000, "step": 1}
                for h, label in HUB_LABELS.items()
            ],
        },
        {
            "id": "road_rule", "title": "Road rest rule",
            "help": "One continuous road run is driven at full speed for this many hours, then at a reduced speed (rest breaks, second driver). Only the time term changes.",
            "params": [
                {"key": "road_free_hours", "label": "Full-speed driving per run", "unit": "hours", "min": 0, "max": 100, "step": 1},
                {"key": "road_long_haul_speed_factor", "label": "Speed factor after that", "unit": "x road speed", "min": 0.05, "max": 1, "step": 0.05},
            ],
        },
        {
            "id": "air", "title": "Air freight",
            "help": "Every flight leg pays a fixed cost (landing, handling, ground time). The per-km air rate is derived so a flight of the anchor distance still costs the freight rate above.",
            "params": [
                {"key": "air_fixed_eur_per_tonne", "label": "Fixed cost per flight", "unit": "EUR / tonne", "min": 0, "max": 5000, "step": 10},
                {"key": "air_anchor_km", "label": "Anchor distance", "unit": "km", "min": 500, "max": 20000, "step": 100},
            ],
        },
    ]
