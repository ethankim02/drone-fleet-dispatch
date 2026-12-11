"""Experiment runners: policy benchmark (Monte Carlo), hindsight plan with an
upper bound, and one-at-a-time sensitivity sweeps."""
from __future__ import annotations

import math
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from typing import Callable

import numpy as np
import pandas as pd

from .metrics import kpis
from .optimizer import build_options, solve
from .policies import FIFO, NearestNestPriority, Planned, PriorityGreedy, RollingCPSAT
from .scenario import Scenario, make_scenario
from .simulation import DayResult, simulate

POLICIES: dict[str, Callable[[], object]] = {
    "FIFO": lambda: FIFO(),
    "Priority": lambda: PriorityGreedy(),
    "Priority + nearest nest": lambda: NearestNestPriority(),
    "CP-SAT rolling": lambda: RollingCPSAT(time_limit_s=0.5),
    "CP-SAT rolling+Protect1": lambda: RollingCPSAT(time_limit_s=0.5, protect=1),
}


def hindsight(scn: Scenario, time_limit_s: float = 60.0, workers: int = 1) -> tuple[DayResult, dict]:
    """Perfect-information benchmark on a disruption-free day.

    1. Hindsight plan: solve the whole day with every request (and the true
       wind) known at 08:00, warm-started from the better real-time policy,
       then execute the plan in the simulator. This is a strong *solution*,
       not a bound: the solver stops at its time limit, and the simulator's
       continuous clock can occasionally do slightly better than the
       integer-minute plan.
    2. Upper bound: the same model with the objective "weighted on-time
       deliveries only". CP-SAT's proven bound divided by the total weight
       bounds the weighted service any schedule can reach within the planning
       model (integer minutes, worst-hour wind inside each takeoff window).

    The scenario must be disruption-free (forecast == actual, no holds,
    aborts or faults); the plan uses no wind margin, and the caller should
    run the real-time policies with wind_margin_ms=0 as well, so every
    policy sees the same wind information.
    """
    assert not scn.weather.holds and not scn.charger_faults, "use a disruption-free scenario"
    assert scn.disruptions.abort_prob == 0, "use a disruption-free scenario"
    scn = replace(scn, wind_margin_ms=0.0)
    best, hint = -1.0, {}
    for make in (PriorityGreedy, lambda: RollingCPSAT(time_limit_s=0.5)):
        day = simulate(scn, make())
        score = kpis(day)["weighted_service"]
        if score > best:
            best = score
            hint = {s.req: (s.nest, math.ceil(s.takeoff)) for s in day.sorties if not s.aborted}
    opts = build_options(scn, scn.requests, 0)
    res = solve(scn, opts, time_limit_s=time_limit_s, workers=workers, hint=hint, seed=scn.seed)
    plan = {a.req: (a.nest, a.takeoff) for a in res.assignments.values()}
    ub = solve(scn, opts, time_limit_s=time_limit_s / 2, workers=workers, hint=plan, seed=scn.seed,
               objective="service")
    w_total = sum(r.weight for r in scn.requests)
    info = {"plan_status": res.status, "plan_gap": res.gap, "ub_status": ub.status,
            "ub_weighted_service": min(ub.best_bound, w_total) / w_total}
    return simulate(scn, Planned(plan, name="Hindsight CP-SAT")), info


def _one_day(args) -> list[dict]:
    cfg, seed, overrides, policy_names, tag = args
    scn = make_scenario(cfg, seed=seed, demand_scale=overrides.get("demand_scale", 1.0),
                        wind_scale=overrides.get("wind_scale", 1.0),
                        disruptions=overrides.get("disruptions", True))
    if "fleet" in overrides:
        scn = scn.with_fleet(**overrides["fleet"])
    if "spec" in overrides:
        scn = replace(scn, spec=replace(scn.spec, **overrides["spec"]))
    if "wind_margin_ms" in overrides:
        scn = replace(scn, wind_margin_ms=overrides["wind_margin_ms"])
    rows = []
    for name in policy_names:
        k = kpis(simulate(scn, POLICIES[name]()))
        k["policy"] = name
        k.update(tag)
        rows.append(k)
    return rows


def run_grid(cfg: dict, seeds, overrides_list: list[tuple[dict, dict]], policy_names, processes: int = 4) -> pd.DataFrame:
    """overrides_list: [(overrides, tag_columns), ...]; every combination is
    run on the same seeds (common random numbers across policies and settings)."""
    jobs = [(cfg, s, ov, list(policy_names), tag) for ov, tag in overrides_list for s in seeds]
    with ProcessPoolExecutor(processes) as ex:
        rows = [r for rs in ex.map(_one_day, jobs) for r in rs]
    return pd.DataFrame(rows)


def mean_ci(x: pd.Series, z: float = 1.96) -> tuple[float, float]:
    x = x.dropna()
    if len(x) < 2:
        return float(x.mean()), float("nan")
    return float(x.mean()), float(z * x.std(ddof=1) / np.sqrt(len(x)))


def paired_diff(df: pd.DataFrame, metric: str, a: str, b: str) -> tuple[float, float]:
    """Mean and 95% CI half-width of (a - b) over matched seeds."""
    pa = df[df.policy == a].set_index("seed")[metric]
    pb = df[df.policy == b].set_index("seed")[metric]
    d = (pa - pb).dropna()
    return mean_ci(d)
