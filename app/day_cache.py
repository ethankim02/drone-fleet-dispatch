"""On-disk cache of simulated days for the dashboard's default view.

The rolling CP-SAT policies take 1-3 minutes per simulated day, so the view a
visitor lands on is computed once by scripts/precompute_dashboard.py and
stored here; any other setting is simulated live.
"""
from __future__ import annotations

import hashlib
import pickle
from pathlib import Path

from dronedispatch.experiments import code_version

CACHE = Path(__file__).resolve().parent / "cache"


def default_fleet_items(cfg: dict) -> tuple:
    """Fleet in the same form the sidebar builds it."""
    fleet = {n["id"]: {"drones": n["drones"], "packs": n["packs"], "chargers": n["chargers"]} for n in cfg["nests"]}
    return tuple((k, tuple(sorted(v.items()))) for k, v in sorted(fleet.items()))


def cache_file(seed, demand, wind, disruptions, fleet_items, policy) -> Path:
    key = repr((code_version(), int(seed), float(demand), float(wind), bool(disruptions), fleet_items,
                policy)).encode()
    return CACHE / f"{hashlib.sha1(key).hexdigest()[:16]}.pkl"


def load(*key):
    f = cache_file(*key)
    if not f.exists():
        return None
    with open(f, "rb") as fh:
        return pickle.load(fh)


def save(value, *key) -> Path:
    f = cache_file(*key)
    f.parent.mkdir(exist_ok=True)
    with open(f, "wb") as fh:
        pickle.dump(value, fh)
    return f
