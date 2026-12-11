"""One-at-a-time sensitivity of service level to fleet, battery, charger,
demand, reserve and wind parameters (same seeds at every point).

    python scripts/run_sensitivity.py --seeds 8
"""
import argparse
import time
from pathlib import Path

from dronedispatch.experiments import run_grid
from dronedispatch.scenario import load_config

ROOT = Path(__file__).resolve().parents[1]
POLICIES = ["Priority", "CP-SAT rolling+Protect1"]


def fleet_delta(cfg, key, delta):
    return {n["id"]: {key: max(1, n[key] + delta)} for n in cfg["nests"]}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=ROOT / "configs/austin_medical.yaml")
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--processes", type=int, default=4)
    a = ap.parse_args()
    cfg = load_config(a.config)
    grid = []
    for d in (-1, 0, 1, 2):
        grid.append(({"fleet": fleet_delta(cfg, "drones", d)}, {"param": "drones per nest (+/-)", "value": d}))
    for d in (-1, 0, 1, 2, 3):
        grid.append(({"fleet": fleet_delta(cfg, "packs", d)}, {"param": "battery packs per nest (+/-)", "value": d}))
    for d in (-1, 0, 1, 2):
        grid.append(({"fleet": fleet_delta(cfg, "chargers", d)}, {"param": "chargers per nest (+/-)", "value": d}))
    for s in (0.8, 1.0, 1.2, 1.4):
        grid.append(({"demand_scale": s}, {"param": "demand multiplier", "value": s}))
    for r in (0.10, 0.15, 0.20, 0.25, 0.30):
        grid.append(({"spec": {"reserve_frac": r}}, {"param": "battery reserve fraction", "value": r}))
    for w in (0.5, 1.0, 1.5, 2.0):
        grid.append(({"wind_scale": w}, {"param": "mean wind multiplier", "value": w}))
    t0 = time.time()
    df = run_grid(cfg, range(a.seeds), grid, POLICIES, a.processes)
    out = ROOT / "results/sensitivity.csv"
    out.parent.mkdir(exist_ok=True)
    df.to_csv(out, index=False)
    print(df.groupby(["param", "value", "policy"])[["sla_rate", "weighted_service", "sla_STAT"]].mean().round(3).to_string())
    print(f"wrote {out} in {time.time() - t0:.0f}s")
