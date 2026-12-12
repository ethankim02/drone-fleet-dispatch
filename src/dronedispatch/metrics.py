"""KPIs for one simulated day."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .geo import haversine_m
from .simulation import DayResult


def sorties_frame(res: DayResult) -> pd.DataFrame:
    rows = [s.__dict__ for s in res.sorties]
    return pd.DataFrame(rows)


def kpis(res: DayResult) -> dict:
    scn = res.scenario
    reqs = scn.requests
    by_id = {r.id: r for r in reqs}
    w_total = sum(r.weight for r in reqs)
    served = [r for r in reqs if res.outcome.get(r.id) == "served"]
    out = {
        "policy": res.policy,
        "seed": scn.seed,
        "requests": len(reqs),
        "sla_rate": len(served) / max(len(reqs), 1),
        "weighted_service": sum(r.weight for r in served) / max(w_total, 1),
    }
    # requests that were not on time: delivered late, or never delivered
    out["late"] = sum(1 for r in reqs if res.outcome.get(r.id) == "late")
    out["missed"] = sum(1 for r in reqs if res.outcome.get(r.id, "missed") == "missed")
    for pr in ("STAT", "URGENT", "ROUTINE"):
        rs = [r for r in reqs if r.priority.value == pr]
        ok = [r for r in rs if res.outcome.get(r.id) == "served"]
        out[f"sla_{pr}"] = len(ok) / len(rs) if rs else math.nan
        waits = [res.deliver_time[r.id] - r.release for r in rs if r.id in res.deliver_time]
        out[f"p95_min_{pr}"] = float(np.percentile(waits, 95)) if waits else math.nan
    # request -> delivery over every delivered request, late ones included
    # (counting only on-time deliveries would reward a policy for letting
    # its slowest orders go late); never-delivered requests are in `missed`
    waits = [res.deliver_time[r.id] - r.release for r in reqs if r.id in res.deliver_time]
    out["mean_min"] = float(np.mean(waits)) if waits else math.nan
    out["p95_min"] = float(np.percentile(waits, 95)) if waits else math.nan
    flown = [s for s in res.sorties]
    fleet = sum(n.drones for n in scn.nests)
    air_min = sum(s.land - s.takeoff for s in flown)
    out["drone_utilization"] = air_min / (fleet * scn.horizon)
    out["sorties"] = len(flown)
    out["aborts"] = sum(s.aborted for s in flown)
    out["aircraft_lost"] = sum(getattr(s, "lost", False) for s in flown)
    out["reserve_breaches"] = sum(s.energy_wh > scn.spec.usable_wh for s in flown)
    out["min_landing_soc"] = min((s.landing_soc for s in flown), default=math.nan)
    out["energy_kwh"] = sum(s.energy_wh for s in flown) / 1000
    # nest choice: how far each sortie flew compared with the closest nest
    extra = []
    for s in flown:
        site = scn.site(by_id[s.req].site_id)
        nearest = min(haversine_m(*n.latlon, *site.latlon) for n in scn.nests) / 1000
        extra.append(s.distance_km - nearest)
    out["mean_km"] = float(np.mean([s.distance_km for s in flown])) if flown else math.nan
    out["extra_km_vs_nearest"] = float(np.mean(extra)) if extra else math.nan
    out["share_not_nearest"] = float(np.mean([e > 0.5 for e in extra])) if extra else math.nan
    far = [e for e in extra if e > 0.5]
    out["extra_km_when_not_nearest"] = float(np.mean(far)) if far else 0.0
    out["solver_calls"] = res.solver_calls
    out["solver_s"] = res.solver_time_s
    # wall time of one re-plan: what a dispatcher would wait for a new plan
    out["solver_s_per_call"] = res.solver_time_s / res.solver_calls if res.solver_calls else math.nan
    out["solver_no_solution"] = res.solver_failures
    # re-plans cut short by the wall-clock safety net rather than the
    # deterministic budget; any non-zero value means the day may not replay
    out["solver_wall_cap_hits"] = res.solver_wall_cap_hits
    return out
