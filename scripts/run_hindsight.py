"""Value of information on disruption-free days: real-time policies vs a
hindsight plan that knows the whole day's demand at 08:00, plus a proven
upper bound on weighted service. Every policy plans with the true wind
(no margin), so the only difference is knowing demand in advance.

    python scripts/run_hindsight.py --seeds 10
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

import pandas as pd

from dronedispatch.experiments import POLICIES, hindsight
from dronedispatch.metrics import kpis
from dronedispatch.scenario import load_config, make_scenario
from dronedispatch.simulation import simulate

ROOT = Path(__file__).resolve().parents[1]
# protection levels only matter when disruptions take capacity away
CLEAN_DAY_POLICIES = ["FIFO", "Priority", "Priority + nearest nest", "CP-SAT rolling"]


def one_seed(args):
    cfg, seed, time_limit = args
    scn = replace(make_scenario(cfg, seed=seed, disruptions=False), wind_margin_ms=0.0)
    rows = []
    for name in CLEAN_DAY_POLICIES:
        k = kpis(simulate(scn, POLICIES[name]()))
        k["policy"] = name
        rows.append(k)
    day, info = hindsight(scn, time_limit)
    k = kpis(day)
    k.update(policy="Hindsight CP-SAT", **info)
    rows.append(k)
    print(seed, info, flush=True)
    return rows


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=ROOT / "configs/austin_medical.yaml")
    ap.add_argument("--seeds", type=int, default=10)
    ap.add_argument("--time-limit", type=float, default=60.0)
    ap.add_argument("--processes", type=int, default=4)
    a = ap.parse_args()
    cfg = load_config(a.config)
    with ProcessPoolExecutor(a.processes) as ex:
        rows = [r for rs in ex.map(one_seed, [(cfg, s, a.time_limit) for s in range(a.seeds)]) for r in rs]
    df = pd.DataFrame(rows)
    out = ROOT / "results/hindsight.csv"
    out.parent.mkdir(exist_ok=True)
    df.to_csv(out, index=False)
    print(df.groupby("policy")[["sla_rate", "weighted_service", "sla_STAT", "p95_min"]].mean().round(3).to_string())
    ub = df[df.policy == "Hindsight CP-SAT"].ub_weighted_service
    print(f"upper bound on weighted service: mean {ub.mean():.3f}, min {ub.min():.3f}")
