"""One-at-a-time sensitivity of service level to fleet, battery, charger,
demand, reserve and wind parameters (same seeds at every point).

    python scripts/run_sensitivity.py --seeds 6
"""
import argparse
import time
from pathlib import Path

import pandas as pd

from dronedispatch.experiments import run_grid
from dronedispatch.scenario import load_config

ROOT = Path(__file__).resolve().parents[1]
POLICIES = ["Priority", "Priority + nearest nest", "CP-SAT rolling"]


def fleet_delta(cfg, key, delta):
    return {n["id"]: {key: max(1, n[key] + delta)} for n in cfg["nests"]}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=ROOT / "configs/austin_medical.yaml")
    ap.add_argument("--seeds", type=int, default=6)
    ap.add_argument("--processes", type=int, default=4)
    a = ap.parse_args()
    cfg = load_config(a.config)
    # every sweep shares one base case (value 0 / 1.0 / 0.20), run once and
    # reused for each parameter, so the sweeps cost no duplicate simulations
    grid = [({}, {"param": "base", "value": 0})]
    for d in (-1, 1, 2):
        grid.append(({"fleet": fleet_delta(cfg, "drones", d)}, {"param": "drones per nest (+/-)", "value": d}))
    for d in (-1, 1, 2):
        grid.append(({"fleet": fleet_delta(cfg, "packs", d)}, {"param": "battery packs per nest (+/-)", "value": d}))
    for d in (-1, 1):
        grid.append(({"fleet": fleet_delta(cfg, "chargers", d)}, {"param": "chargers per nest (+/-)", "value": d}))
    for s in (0.8, 1.2, 1.4):
        grid.append(({"demand_scale": s}, {"param": "demand multiplier", "value": s}))
    for r in (0.15, 0.25, 0.30):
        grid.append(({"spec": {"reserve_frac": r}}, {"param": "battery reserve fraction", "value": r}))
    for w in (1.5, 2.0):
        grid.append(({"wind_scale": w}, {"param": "mean wind multiplier", "value": w}))
    t0 = time.time()
    df = run_grid(cfg, range(a.seeds), grid, POLICIES, a.processes, cache_dir=ROOT / "results/.runs")
    base = df[df.param == "base"]
    base_value = {"drones per nest (+/-)": 0, "battery packs per nest (+/-)": 0, "chargers per nest (+/-)": 0,
                  "demand multiplier": 1.0, "battery reserve fraction": 0.20, "mean wind multiplier": 1.0}
    df = pd.concat([df[df.param != "base"]] + [base.assign(param=k, value=v) for k, v in base_value.items()],
                   ignore_index=True)
    out = ROOT / "results/sensitivity.csv"
    out.parent.mkdir(exist_ok=True)
    df.to_csv(out, index=False)
    print(df.groupby(["param", "value", "policy"])[["sla_rate", "weighted_service", "sla_STAT"]].mean().round(3).to_string())
    print(f"wrote {out} in {time.time() - t0:.0f}s")
