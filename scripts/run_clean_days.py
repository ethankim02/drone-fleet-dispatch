"""Clean days: what is a demand forecast worth?

On disruption-free days (forecast wind == actual wind, no holds, aborts or
charger faults) every policy plans with the true wind and no margin. The
only thing left to learn is demand, so comparing the real-time CP-SAT
policy with copies that see requests 30 or 60 minutes before they arrive
measures what a perfect short-term demand forecast would buy.

    python scripts/run_clean_days.py --seeds 10
"""
import argparse
from pathlib import Path

from dronedispatch.experiments import paired_diff, run_grid
from dronedispatch.scenario import load_config

ROOT = Path(__file__).resolve().parents[1]
# protection levels only matter when disruptions take capacity away
CLEAN_DAY_POLICIES = ["FIFO", "Priority", "Priority + nearest nest", "CP-SAT rolling",
                      "CP-SAT rolling, sees 30 min ahead", "CP-SAT rolling, sees 60 min ahead"]

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=ROOT / "configs/austin_medical.yaml")
    ap.add_argument("--seeds", type=int, default=10)
    ap.add_argument("--processes", type=int, default=4)
    a = ap.parse_args()
    cfg = load_config(a.config)
    clean = {"disruptions": False, "wind_margin_ms": 0.0}
    df = run_grid(cfg, range(a.seeds), [(clean, {})], CLEAN_DAY_POLICIES, a.processes,
                  cache_dir=ROOT / "results/.runs")
    out = ROOT / "results/clean_days.csv"
    out.parent.mkdir(exist_ok=True)
    df.to_csv(out, index=False)
    cols = ["sla_rate", "weighted_service", "sla_STAT", "sla_ROUTINE", "p95_min"]
    print(df.groupby("policy")[cols].mean().round(4).to_string())
    for name in CLEAN_DAY_POLICIES[-2:]:
        for m in ("weighted_service", "sla_rate", "p95_min"):
            mean, ci = paired_diff(df, m, name, "CP-SAT rolling")
            print(f"{name} - CP-SAT rolling  {m}: {mean:+.4f} +/- {ci:.4f}")
