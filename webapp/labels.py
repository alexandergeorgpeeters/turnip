"""Display names for the hubs a route passes through."""
import numpy as np

from transport import geo

LABEL_MAX_KM = 30.0
_SMALL_WORDS = {"de", "da", "do", "dos", "das", "del", "of", "the", "la", "le", "el", "y", "and"}


def pretty_name(name):
    """'RIO DE JANEIRO' -> 'Rio de Janeiro' (World Port Index names are upper case)."""
    words = name.strip().lower().split()
    return " ".join(w if (i and w in _SMALL_WORDS) else w.capitalize() for i, w in enumerate(words))


def make_hub_labeler(port_list, airport_list, inland_port_list):
    """(lat, lon, hub_type) -> "Rotterdam (NL) seaport", "Dubai International Airport (AE)",
    or None when nothing is within LABEL_MAX_KM. A "sea_port" hub is a seaport (the
    inland-port candidates fill in for river hubs); a "hub" is an airport or an inland port."""
    def pack(items, kind, name_of):
        if not items:
            return np.empty((0, 2)), []
        return (
            np.array([[i["lat"], i["lon"]] for i in items], dtype=float),
            [f"{name_of(i)} ({i['alpha_2']}) {kind}".strip() if kind else f"{name_of(i)} ({i['alpha_2']})" for i in items],
        )

    seaports = pack(port_list, "seaport", lambda i: pretty_name(i["name"]))
    airports = pack(airport_list, "", lambda i: i["name"])
    inland = pack(inland_port_list, "inland port", lambda i: i["name"])
    pools = {"sea_port": [seaports, inland], "hub": [airports, inland], "ferry_terminal": [seaports]}

    def label(lat, lon, hub_type):
        best, best_km = None, LABEL_MAX_KM
        for coords, names in pools.get(hub_type, [seaports, airports, inland]):
            if not len(names):
                continue
            km = geo.haversine_km_matrix([[lat, lon]], coords)[0]
            k = int(np.argmin(km))
            if km[k] <= best_km:
                best, best_km = names[k], km[k]
        return best

    return label
