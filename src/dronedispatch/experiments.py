"""Experiment runners: policy benchmark (Monte Carlo) and one-at-a-time
sensitivity sweeps."""
from __future__ import annotations

import hashlib
import json
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import replace
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd

from .metrics import kpis
from .policies import FIFO, NearestNestPriority, PriorityGreedy, RollingCPSAT
from .scenario import make_scenario
from .simulation import simulate

POLICIES: dict[str, Callable[[], object]] = {
    "FIFO": lambda: FIFO(),
    "Priority": lambda: PriorityGreedy(),
    "Priority+Protect1": lambda: PriorityGreedy(protect=1),
    "Priority + nearest nest": lambda: NearestNestPriority(),
    "CP-SAT rolling": lambda: RollingCPSAT(time_limit_s=0.5),
    "CP-SAT rolling+Protect1": lambda: RollingCPSAT(time_limit_s=0.5, protect=1),
    "CP-SAT rolling+Protect2": lambda: RollingCPSAT(time_limit_s=0.5, protect=2),
    # same policy with 4x the solver budget per re-plan (overload check)
    "CP-SAT rolling, 4x budget": lambda: RollingCPSAT(time_limit_s=2.0),
    # thought experiments (perfect short-term demand forecast), clean days only
    "CP-SAT rolling, sees 30 min ahead": lambda: RollingCPSAT(time_limit_s=0.5, lookahead_min=30),
    "CP-SAT rolling, sees 60 min ahead": lambda: RollingCPSAT(time_limit_s=0.5, lookahead_min=60),
}


def _one_run(args) -> dict:
    cfg, seed, overrides, name = args
    scn = make_scenario(cfg, seed=seed, demand_scale=overrides.get("demand_scale", 1.0),
                        wind_scale=overrides.get("wind_scale", 1.0),
                        disruptions=overrides.get("disruptions", True))
    if "fleet" in overrides:
        scn = scn.with_fleet(**overrides["fleet"])
    if "spec" in overrides:
        scn = replace(scn, spec=replace(scn.spec, **overrides["spec"]))
    if "disruptions" in overrides and isinstance(overrides["disruptions"], dict):
        raise ValueError("use 'abort_model' for disruption parameters")
    if "abort_model" in overrides:
        scn = replace(scn, disruptions=replace(scn.disruptions, **overrides["abort_model"]))
    if "wind_margin_ms" in overrides:
        scn = replace(scn, wind_margin_ms=overrides["wind_margin_ms"])
    k = kpis(simulate(scn, POLICIES[name]()))
    return {m: (v.item() if hasattr(v, "item") else v) for m, v in k.items()}


def code_version() -> str:
    """Hash of the simulator, policy and experiment source. It is part of every
    cache key (here and in the dashboard), so a code change can never serve
    stale results: old entries simply stop matching."""
    h = hashlib.sha1()
    for f in sorted(Path(__file__).resolve().parent.glob("*.py")):
        h.update(f.name.encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:12]


def _cache_file(cache_dir: Path, cfg: dict, seed: int, overrides: dict, name: str) -> Path:
    key = json.dumps([cfg, seed, overrides, name, code_version()], sort_keys=True, default=str)
    return cache_dir / f"{hashlib.sha256(key.encode()).hexdigest()[:24]}.json"


def run_grid(cfg: dict, seeds, overrides_list: list[tuple[dict, dict]], policy_names, processes: int = 4,
             cache_dir: Path | None = None) -> pd.DataFrame:
    """overrides_list: [(overrides, tag_columns), ...]; every combination is
    run on the same seeds (common random numbers across policies and settings).

    With cache_dir, each (setting, seed, policy) run is saved as it finishes
    and reused on the next call with the same config and code, so a long
    experiment that is interrupted resumes where it stopped, and scripts that
    share runs (sensitivity base case, overload check) don't repeat them."""
    jobs = [(cfg, s, ov, name, tag) for ov, tag in overrides_list for s in seeds for name in policy_names]
    results: dict[int, dict] = {}
    pending = []
    for i, (c, s, ov, name, _) in enumerate(jobs):
        f = _cache_file(cache_dir, c, s, ov, name) if cache_dir else None
        if f is not None and f.exists():
            results[i] = json.loads(f.read_text())
        else:
            pending.append(i)
    if cache_dir:
        cache_dir.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(processes) as ex:
        futures = {ex.submit(_one_run, jobs[i][:4]): i for i in pending}
        for fut in as_completed(futures):
            i = futures[fut]
            results[i] = fut.result()
            if cache_dir:
                c, s, ov, name, _ = jobs[i]
                f = _cache_file(cache_dir, c, s, ov, name)
                tmp = f.with_suffix(".tmp")
                tmp.write_text(json.dumps(results[i]))
                tmp.replace(f)
    rows = []
    for i, (_, s, _, name, tag) in enumerate(jobs):
        rows.append({**results[i], "policy": name, **tag})
    return pd.DataFrame(rows)


_T975 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262,
         10: 2.228, 11: 2.201, 12: 2.179, 13: 2.160, 14: 2.145, 15: 2.131, 16: 2.120, 17: 2.110,
         18: 2.101, 19: 2.093, 20: 2.086, 21: 2.080, 22: 2.074, 23: 2.069, 24: 2.064, 25: 2.060,
         26: 2.056, 27: 2.052, 28: 2.048, 29: 2.045, 30: 2.042, 40: 2.021, 60: 2.000, 120: 1.980}


def t975(df: int) -> float:
    """97.5% quantile of Student's t (two-sided 95% CI); exact table to 30
    degrees of freedom, then the next tabulated value (conservative)."""
    for k in sorted(_T975):
        if df <= k:
            return _T975[k]
    return 1.96


def mean_ci(x: pd.Series) -> tuple[float, float]:
    """Mean and 95% CI half-width, Student t with n-1 degrees of freedom."""
    x = x.dropna()
    if len(x) < 2:
        return float(x.mean()), float("nan")
    return float(x.mean()), float(t975(len(x) - 1) * x.std(ddof=1) / np.sqrt(len(x)))


def paired_diff(df: pd.DataFrame, metric: str, a: str, b: str) -> tuple[float, float]:
    """Mean and 95% CI half-width of (a - b) over matched seeds."""
    pa = df[df.policy == a].set_index("seed")[metric]
    pb = df[df.policy == b].set_index("seed")[metric]
    d = (pa - pb).dropna()
    return mean_ci(d)
