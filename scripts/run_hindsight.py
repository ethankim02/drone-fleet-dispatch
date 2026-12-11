"""Value of information: real-time policies vs the clairvoyant optimum on
disruption-free days (demand and wind known exactly in advance).

    python scripts/run_clairvoyant.py --seeds 5
"""
import argparse
from pathlib import Path

import pandas as pd

from dronedispatch.experiments import POLICIES, clairvoyant
from dronedispatch.metrics import kpis
from dronedispatch.scenario import load_config, make_scenario
from dronedispatch.simulation import simulate

ROOT = Path(__file__).resolve().parents[1]

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=ROOT / "configs/austin_medical.yaml")
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--time-limit", type=float, default=60.0)
    a = ap.parse_args()
    cfg = load_config(a.config)
    rows = []
    for seed in range(a.seeds):
        scn = make_scenario(cfg, seed=seed, disruptions=False)
        for name, make in POLICIES.items():
            k = kpis(simulate(scn, make()))
            k["policy"] = name
            rows.append(k)
        day, res = clairvoyant(scn, a.time_limit)
        k = kpis(day)
        k.update(policy="Clairvoyant CP-SAT", plan_gap=res.gap, plan_status=res.status)
        rows.append(k)
        print(seed, res.status, f"gap={res.gap:.3%}", f"served={len(res.assignments)}/{len(scn.requests)}")
    df = pd.DataFrame(rows)
    out = ROOT / "results/clairvoyant.csv"
    out.parent.mkdir(exist_ok=True)
    df.to_csv(out, index=False)
    print(df.groupby("policy")[["sla_rate", "weighted_service", "sla_STAT", "p95_min"]].mean().round(3).to_string())
