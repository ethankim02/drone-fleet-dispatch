"""Precompute the dashboard's default view (median benchmark day, default
fleet, every policy) so the page opens without a multi-minute wait.

    python scripts/precompute_dashboard.py
"""
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

import day_cache  # noqa: E402

from dronedispatch.experiments import POLICIES  # noqa: E402
from dronedispatch.metrics import kpis, sorties_frame  # noqa: E402
from dronedispatch.scenario import load_config, make_scenario  # noqa: E402
from dronedispatch.simulation import simulate  # noqa: E402

SEED = 17         # median day of the 30-day benchmark (see make_figures.median_day)
DASHBOARD_POLICIES = ["FIFO", "Priority", "Priority + nearest nest", "CP-SAT rolling", "CP-SAT rolling+Protect1"]


def one(policy):
    cfg = load_config(ROOT / "configs/austin_medical.yaml")
    res = simulate(make_scenario(cfg, seed=SEED), POLICIES[policy]())
    key = (SEED, 1.0, 1.0, True, day_cache.default_fleet_items(cfg), policy)
    return day_cache.save((kpis(res), sorties_frame(res), dict(res.outcome), res.events), *key)


if __name__ == "__main__":
    for old in day_cache.CACHE.glob("*.pkl"):     # keys from older code never match again
        old.unlink()
    with ProcessPoolExecutor(4) as ex:
        for f in ex.map(one, DASHBOARD_POLICIES):
            print("wrote", f.relative_to(ROOT))
