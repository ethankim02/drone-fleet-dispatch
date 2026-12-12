"""What if some in-flight aborts are propulsion losses? (CMU ALFA glide check)

The benchmark treats every abort as "fly back, inspect for 1-2 h". ALFA's
engine-cut flights glide about 7.4 m per metre of height, i.e. ~0.9 km from
120 m AGL, so a propulsion loss farther out than that puts the aircraft down
off-site: it and its pack are gone for the day. ALFA cannot say what share
of aborts are propulsion losses (its faults were injected), so this sweeps it.

    python scripts/run_engine_out.py --seeds 30
"""
import argparse
import time
from pathlib import Path

from dronedispatch.experiments import run_grid
from dronedispatch.scenario import load_config

ROOT = Path(__file__).resolve().parents[1]
POLICIES = ["Priority", "Priority + nearest nest", "CP-SAT rolling"]

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=ROOT / "configs/austin_medical.yaml")
    ap.add_argument("--seeds", type=int, default=30)
    ap.add_argument("--processes", type=int, default=4)
    ap.add_argument("--out", default=ROOT / "results/engine_out.csv")
    a = ap.parse_args()
    cfg = load_config(a.config)
    grid = []
    for frac in (0.0, 0.5, 1.0):
        # the 0 setting is the benchmark day itself, so it shares its cached runs
        grid.append(({"abort_model": {"abort_engine_frac": frac}} if frac else {},
                     {"param": "share of aborts that are propulsion losses", "value": frac}))
    # same, with aborts three times as frequent (4.5% of sorties)
    for frac in (0.0, 1.0):
        grid.append(({"abort_model": {"abort_engine_frac": frac, "abort_prob": 0.045}},
                     {"param": "propulsion-loss share, abort rate 4.5%", "value": frac}))
    t0 = time.time()
    df = run_grid(cfg, range(a.seeds), grid, POLICIES, a.processes, cache_dir=ROOT / "results/.runs")
    Path(a.out).parent.mkdir(exist_ok=True)
    df.to_csv(a.out, index=False)
    print(df.groupby(["param", "value", "policy"])[["weighted_service", "sla_rate", "aborts", "aircraft_lost"]]
          .mean().round(3).to_string())
    print(f"wrote {a.out} in {time.time() - t0:.0f}s")
