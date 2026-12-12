"""Monte Carlo policy benchmark under disruptions.

    python scripts/run_benchmark.py --seeds 30
"""
import argparse
import time
from pathlib import Path

from dronedispatch.experiments import run_grid
from dronedispatch.scenario import load_config

ROOT = Path(__file__).resolve().parents[1]
BENCHMARK = ["FIFO", "Priority", "Priority+Protect1", "Priority + nearest nest", "CP-SAT rolling",
             "CP-SAT rolling+Protect1", "CP-SAT rolling+Protect2"]

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=ROOT / "configs/austin_medical.yaml")
    ap.add_argument("--seeds", type=int, default=30)
    ap.add_argument("--processes", type=int, default=4)
    ap.add_argument("--out", default=ROOT / "results/benchmark.csv")
    a = ap.parse_args()
    cfg = load_config(a.config)
    t0 = time.time()
    df = run_grid(cfg, range(a.seeds), [({}, {})], BENCHMARK, a.processes,
                  cache_dir=ROOT / "results/.runs")
    out = Path(a.out)
    out.parent.mkdir(exist_ok=True)
    df.to_csv(out, index=False)
    cols = ["sla_rate", "weighted_service", "sla_STAT", "sla_URGENT", "sla_ROUTINE", "p95_min", "drone_utilization", "share_not_nearest", "extra_km_when_not_nearest", "reserve_breaches"]
    print(df.groupby("policy")[cols].mean().round(3).to_string())
    print(f"wrote {out} in {time.time() - t0:.0f}s")
