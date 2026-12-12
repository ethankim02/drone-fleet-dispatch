"""Overload check: at 1.4x demand the nearest-nest rule beats rolling CP-SAT
in the sensitivity sweep. Is that the model or the solver budget? Re-run the
same days with 4x the CP-SAT budget per re-plan.

    python scripts/run_overload.py --seeds 6
"""
import argparse
from pathlib import Path

from dronedispatch.experiments import paired_diff, run_grid
from dronedispatch.scenario import load_config

ROOT = Path(__file__).resolve().parents[1]
NAMES = ["Priority + nearest nest", "CP-SAT rolling", "CP-SAT rolling, 4x budget"]

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=ROOT / "configs/austin_medical.yaml")
    ap.add_argument("--seeds", type=int, default=6)
    ap.add_argument("--demand", type=float, default=1.4)
    ap.add_argument("--processes", type=int, default=4)
    a = ap.parse_args()
    cfg = load_config(a.config)
    df = run_grid(cfg, range(a.seeds), [({"demand_scale": a.demand}, {"demand_scale": a.demand})], NAMES,
                  a.processes, cache_dir=ROOT / "results/.runs")
    df.to_csv(ROOT / "results/overload.csv", index=False)
    print(df.groupby("policy")[["sla_rate", "weighted_service", "sla_STAT", "solver_s_per_call"]].mean().round(4))
    for name in NAMES[1:]:
        for m in ("weighted_service", "sla_rate"):
            mean, ci = paired_diff(df, m, name, "Priority + nearest nest")
            print(f"{name} - nearest  {m}: {mean:+.4f} +/- {ci:.4f}")
