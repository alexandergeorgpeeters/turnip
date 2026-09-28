"""Parametric generalized-cost model (docs/explanation/generalized-cost.md).

`config.py` holds the default numbers and builds `PRODUCT_CLASSES` from them;
this module holds the arithmetic, taking every number as an explicit
`CostParams` so the webapp can price the same graph under edited parameters
without patching module globals. It must not import `config` (config imports
it).
"""
from dataclasses import dataclass, fields, replace

MODES = ("road", "rail", "sea", "air", "waterway", "ferry")


@dataclass(frozen=True)
class CostParams:
    """Every editable cost number. Units: speed km/h; money EUR/tonne-km;
    vot EUR/tonne-hour; transfer_hours hours; air_fixed EUR/tonne per flight;
    air_anchor_km km; reefer_surcharge fraction of the money term."""
    speed_kmh: dict
    money_per_tkm: dict
    reefer_surcharge: dict
    vot_eur_per_tonne_hour: dict
    transfer_hours: dict
    air_fixed_eur_per_tonne: float
    air_anchor_km: float
    road_free_hours: float
    road_long_haul_speed_factor: float

    def replace(self, **changes):
        return replace(self, **changes)

    def to_dict(self):
        return {f.name: dict(v) if isinstance(v := getattr(self, f.name), dict) else v for f in fields(self)}

    @classmethod
    def from_dict(cls, data, base):
        """`base` overridden by `data`; nested dicts are merged key by key, so a
        partial payload ({"speed_kmh": {"road": 70}}) keeps every other value.
        Unknown keys and unknown nested keys are rejected."""
        known = {f.name for f in fields(cls)}
        unknown = set(data) - known
        if unknown:
            raise ValueError(f"unknown cost parameters: {sorted(unknown)}")
        merged = base.to_dict()
        for name, value in data.items():
            if isinstance(merged[name], dict):
                if not isinstance(value, dict):
                    raise ValueError(f"{name} must be an object of values")
                bad = set(value) - set(merged[name])
                if bad:
                    raise ValueError(f"unknown keys in {name}: {sorted(bad)}")
                merged[name].update(value)
            else:
                merged[name] = value
        params = cls(**merged)
        params.validate()
        return params

    def validate(self):
        """Raise ValueError for numbers the router cannot use: a non-positive speed
        (division), a negative rate, fee or time (a negative edge weight silently
        breaks Dijkstra), a road speed factor outside (0, 1], or an air per-flight
        cost above the whole anchor-distance price (the marginal air rate would go
        negative)."""
        for name in ("speed_kmh", "money_per_tkm", "reefer_surcharge", "vot_eur_per_tonne_hour", "transfer_hours"):
            for key, value in getattr(self, name).items():
                if not isinstance(value, (int, float)) or value != value:
                    raise ValueError(f"{name}.{key} must be a number")
        if any(v <= 0 for v in self.speed_kmh.values()):
            raise ValueError("speeds must be positive")
        for name in ("money_per_tkm", "reefer_surcharge", "vot_eur_per_tonne_hour", "transfer_hours"):
            if any(v < 0 for v in getattr(self, name).values()):
                raise ValueError(f"{name} cannot be negative")
        if not 0 < self.road_long_haul_speed_factor <= 1:
            raise ValueError("road_long_haul_speed_factor must be in (0, 1]")
        if self.road_free_hours < 0 or self.air_fixed_eur_per_tonne < 0:
            raise ValueError("road_free_hours and air_fixed_eur_per_tonne cannot be negative")
        if self.air_anchor_km <= 0:
            raise ValueError("air_anchor_km must be positive")
        for temperature_multiplier in (1.0, 1.0 + self.reefer_surcharge["air"]):
            if self.money_per_tkm["air"] * temperature_multiplier * self.air_anchor_km < self.air_fixed_eur_per_tonne:
                raise ValueError("air_fixed_eur_per_tonne exceeds the air price at air_anchor_km: the per-km air rate would be negative")


def mode_money_and_time_per_km(params, mode, urgency, temperature):
    """(money, time) EUR/tonne per real km for one mode under one (urgency,
    temperature). money is the freight rate incl. the reefer surcharge (for air
    the marginal rate; the per-flight cost is added per edge in
    journey.scale_combined_graph); time is the value of the hours the km take."""
    reefer_mult = 1.0 + params.reefer_surcharge[mode] if temperature == "refrigerated" else 1.0
    money = params.money_per_tkm[mode] * reefer_mult
    if mode == "air":
        money = (money * params.air_anchor_km - params.air_fixed_eur_per_tonne) / params.air_anchor_km
    return money, params.vot_eur_per_tonne_hour[urgency] / params.speed_kmh[mode]


def mode_cost_per_km(params, mode, urgency, temperature):
    """EUR/tonne per real km for one mode under one (urgency, temperature): the
    per-km term of the generalized-cost formula. The km factor itself is applied
    later, per edge, in journey.scale_combined_graph."""
    return sum(mode_money_and_time_per_km(params, mode, urgency, temperature))


def build_class_bundle(params, urgency, temperature):
    """The `cost_factors` dict that scale_combined_graph and
    journey._edge_modes_and_km take, for one product class (keys documented in
    docs/reference/parameters.md)."""
    per_km = {mode: mode_cost_per_km(params, mode, urgency, temperature) for mode in params.speed_kmh}
    vot = params.vot_eur_per_tonne_hour[urgency]
    # HALF the one-time transfer fee per hub type. journey.scale_combined_graph
    # adds this to EVERY approach edge (the edge connecting a hub "connector"
    # node to its own mode's real network) touching a hub of that type - so
    # any single physical hub-crossing, which always consumes exactly two
    # approach edges regardless of how many zero-weight connector<->connector
    # edges lie topologically in between (see the implementation plan's "star
    # topology" finding), collects exactly one full transfer_cost, not
    # double/triple-counted. See journey._compute_hub_type_ranges.
    half_transfer_cost = {ht: hours * vot / 2 for ht, hours in params.transfer_hours.items()}
    # "road" stays the short-haul rate (self-distance, road-fallback approach
    # km); "road_long" is what the graph's road edges are priced at, and the
    # rebate hands back the difference for the first road_free_km of each run.
    road_speed = params.speed_kmh["road"]
    road_rebate_per_km = vot / road_speed * (1 / params.road_long_haul_speed_factor - 1)
    return {
        **per_km,
        "road_long": per_km["road"] + road_rebate_per_km,
        "road_free_km": params.road_free_hours * road_speed,
        "road_rebate_per_km": road_rebate_per_km,
        "air_fixed": params.air_fixed_eur_per_tonne,
        "half_transfer_cost": half_transfer_cost, "urgency": urgency, "temperature": temperature,
    }


def class_cost_table(params, urgency, temperature):
    """The per-class numbers behind the routes, for display: EUR/tonne per 1,000 km
    by mode split into money and time (air: the marginal rate; the per-flight cost
    is listed separately), the full one-time cost of a hub stop by hub type, and
    the road rest rule."""
    bundle = build_class_bundle(params, urgency, temperature)
    modes = {}
    for mode in MODES:
        money, time = mode_money_and_time_per_km(params, mode, urgency, temperature)
        modes[mode] = {"money": money * 1000, "time": time * 1000, "total": (money + time) * 1000}
    return {
        "modes": modes,
        "hub_stop": {hub: 2 * fee for hub, fee in bundle["half_transfer_cost"].items()},
        "air_fixed": bundle["air_fixed"],
        "road_free_km": bundle["road_free_km"],
        "road_long_extra": bundle["road_rebate_per_km"] * 1000,
    }
