"""On-disk cache of simulated days for the dashboard's default view.

The rolling CP-SAT policies take 1-3 minutes per simulated day, so the view a
visitor lands on is computed once by scripts/precompute_dashboard.py and
stored here; any other setting is simulated live.
"""
from __future__ import annotations

import hashlib
import pickle
from pathlib import Path

CACHE = Path(__file__).resolve().parent / "cache"
SRC = Path(__file__).resolve().parents[1] / "src" / "dronedispatch"


def code_version() -> str:
    """Hash of the simulator and policy source, part of every cache key, so a
    code change can never be served stale results: the old files simply stop
    matching and the view is simulated live until the cache is rebuilt."""
    h = hashlib.sha1()
    for f in sorted(SRC.glob("*.py")):
        h.update(f.name.encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:12]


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
