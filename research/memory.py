"""Read the canonical worker's classified memory, without storing device IDs."""
from __future__ import annotations

FIELDS = ("model_bytes", "context_bytes", "compute_bytes", "auxiliary_bytes")


def _bytes(n):
    if type(n) is not int or n < 0:
        raise ValueError("invalid memory census")
    return n


def summarize(observation):
    """A standing charge is neither a peak nor a promise of physical release."""
    census = observation["census"]
    serving = census["serving"]
    allocations, headroom = census["stores"], observation["stores"]
    if not allocations or not headroom:
        raise ValueError("missing memory reading")
    stores = []
    for entry in allocations:
        name = entry["store"]
        if name == "HostRam":
            kind = "host"
        elif isinstance(name, dict) and "DeviceMemory" in name:
            kind = "device"
        elif isinstance(name, dict) and "Volume" in name:
            kind = "volume"
        else:
            raise ValueError("unknown store type")
        free = [s["headroom_bytes"] for s in headroom if s["store"] == name]
        if len(free) != 1:
            raise ValueError("missing or ambiguous store observation")
        charged = {k: _bytes(entry[k]) for k in FIELDS}
        stores.append({"kind": kind, **charged, "charged": sum(charged.values()),
                       "headroom": _bytes(free[0]), "proven_reclaimable": None})
    return dict(stores=stores, group_places=_bytes(serving["group_places"]),
                group_capacity=_bytes(serving["group_capacity"]))


def snapshot(get, port, key):
    try:
        code, body = get(port, key, "/v1/memory")
        if code != 200:
            return {"http": code}
        return summarize(body)
    except Exception as exc:
        # Failure to observe one source is never a zero reading or free space.
        return {"error": type(exc).__name__}
