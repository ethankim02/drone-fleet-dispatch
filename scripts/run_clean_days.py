"""Clean days: what is a demand forecast worth?

On disruption-free days (forecast wind == actual wind, no holds, aborts or
charger faults) every policy plans with the true wind and no margin. The
only thing left to learn is demand, so comparing the real-time CP-SAT
policy with copies that see requests 30 or 60 minutes before they arrive
measures what a perfect short-term demand forecast would buy.

    python scripts/run_clean_days.py --seeds 10
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

import pandas as pd

from dronedispatch.experiments import POLICIES, paired_diff
from dronedispatch.metrics import kpis
from dronedispatch.scenario import load_config, make_scenario
from dronedispatch.simulation import simulate

ROOT = Path(__file__).resolve().parents[1]
# protection levels only matter when disruptions take capacity away
CLEAN_DAY_POLICIES = ["FIFO", "Priority", "Priority + nearest nest", "CP-SAT rolling",
                      "CP-SAT rolling, sees 30 min ahead", "CP-SAT rolling, sees 60 min ahead"]


def one_run(args):
    cfg, seed, name = args
    scn = replace(make_scenario(cfg, seed=seed, disruptions=False), wind_margin_ms=0.0)
    k = kpis(simulate(scn, POLICIES[name]()))
    k["policy"] = name
    print(seed, name, round(k["weighted_service"], 4), flush=True)
    return k


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=ROOT / "configs/austin_medical.yaml")
    ap.add_argument("--seeds", type=int, default=10)
    ap.add_argument("--processes", type=int, default=4)
    a = ap.parse_args()
    cfg = load_config(a.config)
    jobs = [(cfg, s, n) for s in range(a.seeds) for n in CLEAN_DAY_POLICIES]
    with ProcessPoolExecutor(a.processes) as ex:
        rows = list(ex.map(one_run, jobs))
    df = pd.DataFrame(rows)
    out = ROOT / "results/clean_days.csv"
    out.parent.mkdir(exist_ok=True)
    df.to_csv(out, index=False)
    cols = ["sla_rate", "weighted_service", "sla_STAT", "sla_ROUTINE", "p95_min"]
    print(df.groupby("policy")[cols].mean().round(4).to_string())
    for name in CLEAN_DAY_POLICIES[-2:]:
        for m in ("weighted_service", "sla_rate", "p95_min"):
            mean, ci = paired_diff(df, m, name, "CP-SAT rolling")
            print(f"{name} - CP-SAT rolling  {m}: {mean:+.4f} +/- {ci:.4f}")
