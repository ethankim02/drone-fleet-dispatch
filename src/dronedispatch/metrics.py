"""KPIs for one simulated day."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .simulation import DayResult


def sorties_frame(res: DayResult) -> pd.DataFrame:
    rows = [s.__dict__ for s in res.sorties]
    return pd.DataFrame(rows)


def kpis(res: DayResult) -> dict:
    scn = res.scenario
    reqs = scn.requests
    w_total = sum(r.weight for r in reqs)
    served = [r for r in reqs if res.outcome.get(r.id) == "served"]
    out = {
        "policy": res.policy,
        "seed": scn.seed,
        "requests": len(reqs),
        "sla_rate": len(served) / max(len(reqs), 1),
        "weighted_service": sum(r.weight for r in served) / max(w_total, 1),
    }
    for pr in ("STAT", "URGENT", "ROUTINE"):
        rs = [r for r in reqs if r.priority.value == pr]
        ok = [r for r in rs if res.outcome.get(r.id) == "served"]
        out[f"sla_{pr}"] = len(ok) / len(rs) if rs else math.nan
        waits = [res.deliver_time[r.id] - r.release for r in ok]
        out[f"p95_min_{pr}"] = float(np.percentile(waits, 95)) if waits else math.nan
    waits = [res.deliver_time[r.id] - r.release for r in served]
    out["mean_min"] = float(np.mean(waits)) if waits else math.nan
    out["p95_min"] = float(np.percentile(waits, 95)) if waits else math.nan
    flown = [s for s in res.sorties]
    fleet = sum(n.drones for n in scn.nests)
    air_min = sum(s.land - s.takeoff for s in flown)
    out["drone_utilization"] = air_min / (fleet * scn.horizon)
    out["sorties"] = len(flown)
    out["aborts"] = sum(s.aborted for s in flown)
    out["reserve_breaches"] = sum(s.energy_wh > scn.spec.usable_wh for s in flown)
    out["min_landing_soc"] = min((s.landing_soc for s in flown), default=math.nan)
    out["energy_kwh"] = sum(s.energy_wh for s in flown) / 1000
    out["solver_calls"] = res.solver_calls
    out["solver_s"] = res.solver_time_s
    return out
