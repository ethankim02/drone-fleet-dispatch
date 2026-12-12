"""What if the wind changes during the sortie? (CMU ALFA wind-change check)

The benchmark flies each sortie in the wind of its takeoff hour. In ALFA's
autonomous flights the estimated wind vector moved by more than 2 m/s within
90 s about a quarter of the time (flight-weighted). Here the wind changes at
the drop point by a random-direction vector whose size is drawn from ALFA's
90-s change distribution, times a scale. A sortie is ~11 min out, far longer
than ALFA's 90 s, so scale 1 is a lower bound and 2-3 are the stress cases.

    python scripts/run_alfa.py      # writes the quantile table
    python scripts/run_wind_shift.py --seeds 30
"""
import argparse
import json
import time
from pathlib import Path

from dronedispatch.experiments import run_grid
from dronedispatch.scenario import load_config

ROOT = Path(__file__).resolve().parents[1]
POLICIES = ["Priority", "Priority + nearest nest", "CP-SAT rolling"]
SCALES = (0.0, 1.0, 2.0, 3.0)

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=ROOT / "configs/austin_medical.yaml")
    ap.add_argument("--alfa-summary", default=ROOT / "results/alfa_summary.json")
    ap.add_argument("--seeds", type=int, default=30)
    ap.add_argument("--first-seed", type=int, default=0, help="run seeds first-seed .. first-seed+seeds-1")
    ap.add_argument("--processes", type=int, default=4)
    ap.add_argument("--out", default=ROOT / "results/wind_shift.csv")
    a = ap.parse_args()
    cfg = load_config(a.config)
    q = tuple(json.loads(Path(a.alfa_summary).read_text())["wind_shift_90s_quantiles_ms"])
    # scale 0 is the benchmark day itself, so it shares its cached runs
    grid = [({"abort_model": {"wind_shift_quantiles_ms": q, "wind_shift_scale": s}} if s else {},
             {"param": "in-flight wind change, x ALFA 90 s", "value": s}) for s in SCALES]
    t0 = time.time()
    df = run_grid(cfg, range(a.first_seed, a.first_seed + a.seeds), grid, POLICIES, a.processes,
                  cache_dir=ROOT / "results/.runs")
    Path(a.out).parent.mkdir(exist_ok=True)
    df.to_csv(a.out, index=False)
    cols = ["weighted_service", "sla_rate", "reserve_breaches", "aircraft_lost", "min_landing_soc", "energy_kwh"]
    print(df.groupby(["value", "policy"])[cols].mean().round(3).to_string())
    print(f"wrote {a.out} in {time.time() - t0:.0f}s")
