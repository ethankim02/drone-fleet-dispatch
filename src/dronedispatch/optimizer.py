"""CP-SAT dispatch & charging model.

Decision: for every open request, whether to serve it, from which nest, and at
what minute the aircraft takes off.

Each candidate (request r, nest n) is an *option* that, if chosen, occupies
three per-nest resources at once:

    drone    [takeoff, landing + turnaround)        capacity = drones at n
    pack     [takeoff, end of recharge)             capacity = battery packs at n
    charger  [charge start, charge start + recharge) capacity = chargers at n

and the recharge may only start after landing (it may wait for a free charger,
in which case the pack stays busy longer). Drones, packs and chargers inside a
nest are interchangeable, so a `cumulative` constraint per resource is an
*exact* model, not a relaxation: for unit-demand intervals, "never more than k
overlapping" is equivalent to "can be assigned to k individual machines"
(interval graphs are perfect, so their chromatic number equals their max
clique). Individual tail numbers can be recovered afterwards by greedy
interval colouring, see `assign_units`.

Hard constraints: delivery no later than the request deadline (SLA), energy
within the reserve-protected battery budget (options that violate it are never
created), at most one option per request.

Objective (lexicographic through weights):
    maximise  sum_r  w_r * SERVE_BONUS * served_r  -  sum_r w_r * wait_r
where wait_r is minutes from request release to delivery. Because every
feasible wait is shorter than SERVE_BONUS minutes, serving one more request of
a class always beats any amount of waiting, and a STAT (w=10) outranks ten
ROUTINE (w=1) requests.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

from ortools.sat.python import cp_model

from .energy import Wind, plan_sortie
from .scenario import Request, Scenario

SERVE_BONUS = 1000          # minutes; must exceed the longest SLA
CHARGE_TAIL = 360           # allow recharges to run past the end of operations


@dataclass(frozen=True)
class Option:
    req: int
    nest: str
    es: int            # earliest takeoff
    ls: int            # latest takeoff that still meets the deadline
    sortie: int        # takeoff -> back on the pad (minutes, rounded up)
    deliver: int       # takeoff -> package delivered (minutes, rounded up)
    turnaround: int
    charge: int        # recharge duration for the energy this sortie uses
    energy_wh: float
    landing_soc: float
    weight: int
    release: int
    priority: str = "ROUTINE"


@dataclass
class FixedBusy:
    """Intervals that are already committed when we (re)plan: aircraft in the
    air, packs on chargers, units down for maintenance."""
    drones: dict[str, list[tuple[int, int]]] = field(default_factory=dict)
    packs: dict[str, list[tuple[int, int]]] = field(default_factory=dict)
    chargers: dict[str, list[tuple[int, int]]] = field(default_factory=dict)


@dataclass(frozen=True)
class Assignment:
    req: int
    nest: str
    takeoff: int
    deliver: int
    land: int
    charge_start: int
    charge_end: int


@dataclass
class PlanResult:
    assignments: dict[int, Assignment]
    status: str
    objective: float
    bound: float
    wall_s: float
    n_options: int
    relaxed_bound: float = math.inf

    @property
    def best_bound(self) -> float:
        """Tighter of CP-SAT's own bound and the capacity-free bound."""
        return min(self.bound, self.relaxed_bound)

    @property
    def gap(self) -> float:
        """Relative optimality gap: (bound - incumbent) / bound."""
        if not self.assignments or self.best_bound <= 0:
            return 0.0
        return max(0.0, (self.best_bound - self.objective) / self.best_bound)


def _max_overlap(intervals: list[tuple[int, int]]) -> int:
    ev = sorted([(a, 1) for a, b in intervals if b > a] + [(b, -1) for a, b in intervals if b > a])
    cur = best = 0
    for _, d in ev:
        cur += d
        best = max(best, cur)
    return best


def capacity_free_bound(options: list[Option]) -> float:
    """Upper bound with unlimited drones, packs and chargers: every request is
    served from its best nest at its earliest takeoff. Often much tighter than
    the LP bound CP-SAT reports for cumulative scheduling models."""
    best: dict[int, float] = {}
    for o in options:
        v = o.weight * (SERVE_BONUS - (o.es - o.release) - o.deliver)
        best[o.req] = max(best.get(o.req, 0.0), v)
    return float(sum(best.values()))


def planning_wind(scn: Scenario, t: float) -> Wind:
    """Forecast wind with the planner's safety margin on top."""
    f = scn.weather.forecast_at(t)
    return Wind(f.speed_ms + scn.wind_margin_ms, f.to_deg)


def _hour_blocks(es: int, last: int) -> list[tuple[int, int]]:
    """Split takeoff minutes [es, last] at forecast-hour boundaries."""
    starts = [es] + [h * 60 for h in range(es // 60 + 1, last // 60 + 1)]
    ends = [b - 1 for b in starts[1:]] + [last]
    return list(zip(starts, ends))


def build_options(scn: Scenario, requests: list[Request] | tuple[Request, ...], now: int = 0) -> list[Option]:
    """One option per (request, nest, forecast hour of takeoff). The wind
    forecast changes by the hour, so each option carries the durations and
    energy of a sortie that takes off in that hour, planned with that hour's
    wind plus the margin. The solver picks at most one option per request,
    which keeps the plan exact with respect to the forecast instead of
    planning every takeoff with the worst hour of a long window."""
    spec = scn.spec
    opts: list[Option] = []
    for r in requests:
        site = scn.site(r.site_id)
        es0 = max(r.release, now)
        last = min(r.deadline, scn.horizon - 1)
        if last < es0:
            continue
        for n in scn.nests:
            for es, end in _hour_blocks(es0, last):
                p = plan_sortie(n.latlon, site.latlon, r.payload_kg, planning_wind(scn, es), spec)
                if not p.feasible:
                    continue
                deliver = math.ceil(p.delivery_offset_min(spec))
                ls = min(end, r.deadline - deliver)    # meet the deadline
                if ls < es:
                    continue
                opts.append(Option(
                    req=r.id, nest=n.id, es=es, ls=ls,
                    sortie=math.ceil(p.sortie_minutes(spec)),
                    deliver=deliver,
                    turnaround=math.ceil(spec.turnaround_min),
                    charge=math.ceil(spec.charge_minutes(p.energy_wh)),
                    energy_wh=p.energy_wh,
                    landing_soc=p.landing_soc,
                    weight=r.weight,
                    release=r.release,
                    priority=r.priority.value,
                ))
    return opts


def solve(
    scn: Scenario,
    options: list[Option],
    fixed: FixedBusy | None = None,
    capacity: dict[str, dict[str, int]] | None = None,
    time_limit_s: float = 10.0,
    workers: int = 8,
    hint: dict[int, tuple[str, int]] | None = None,
    seed: int = 0,
    protect: int = 0,
    objective: str = "service_then_wait",
    fix_hint: bool = False,
) -> PlanResult:
    """Solve the dispatch model over `options`.

    capacity: optional per-nest override {nest: {"drones": k, ...}}; defaults
    to the scenario fleet. fixed: already-committed busy intervals.
    hint: {req: (nest, takeoff)} warm start, e.g. from a greedy policy.
    time_limit_s: CP-SAT *deterministic* time budget (roughly seconds on one
    core), so a run gives the same plan on any machine; a wall-clock cap of
    10x is kept only as a safety net.
    objective: "service_then_wait" (default) or "service", which maximises
    weighted on-time deliveries only; its bound / total weight is then an
    upper bound on weighted service for the planning model.
    fix_hint: fix every hinted variable to its hint (used to check that a
    warm start is a feasible schedule of this model).
    protect: protection level. ROUTINE sorties may never hold more than
    (capacity - protect) drones or packs at a nest, so `protect` units stay
    available for STAT/URGENT demand that has not arrived yet (the same idea
    as a booking limit in airline revenue management).
    """
    t0 = time.perf_counter()
    fixed = fixed or FixedBusy()
    m = cp_model.CpModel()
    horizon_end = scn.horizon + CHARGE_TAIL

    x, start, chg = {}, {}, {}
    routine_drone: dict[str, list] = {n.id: [] for n in scn.nests}
    routine_pack: dict[str, list] = {n.id: [] for n in scn.nests}
    drone_iv: dict[str, list] = {n.id: [] for n in scn.nests}
    pack_iv: dict[str, list] = {n.id: [] for n in scn.nests}
    chg_iv: dict[str, list] = {n.id: [] for n in scn.nests}
    by_req: dict[int, list[int]] = {}

    for k, o in enumerate(options):
        xk = m.NewBoolVar(f"x_{k}")
        sk = m.NewIntVar(o.es, o.ls, f"s_{k}")
        ck = m.NewIntVar(o.es + o.sortie, horizon_end, f"c_{k}")
        m.Add(ck >= sk + o.sortie).OnlyEnforceIf(xk)
        pack_end = m.NewIntVar(o.es + o.sortie + o.charge, horizon_end + o.charge, f"pe_{k}")
        m.Add(pack_end == ck + o.charge)
        pack_size = m.NewIntVar(o.sortie + o.charge, horizon_end, f"ps_{k}")
        drone_iv[o.nest].append(m.NewOptionalFixedSizeIntervalVar(sk, o.sortie + o.turnaround, xk, f"d_{k}"))
        chg_iv[o.nest].append(m.NewOptionalFixedSizeIntervalVar(ck, o.charge, xk, f"c_{k}"))
        pack_iv[o.nest].append(m.NewOptionalIntervalVar(sk, pack_size, pack_end, xk, f"p_{k}"))
        if o.priority == "ROUTINE":
            routine_drone[o.nest].append(drone_iv[o.nest][-1])
            routine_pack[o.nest].append(pack_iv[o.nest][-1])
        x[k], start[k], chg[k] = xk, sk, ck
        by_req.setdefault(o.req, []).append(k)

    for ks in by_req.values():
        m.AddAtMostOne(x[k] for k in ks)

    def fixed_ivs(lst, tag):
        return [m.NewIntervalVar(a, b - a, b, f"{tag}_{i}") for i, (a, b) in enumerate(lst) if b > a]

    for n in scn.nests:
        cap = {"drones": n.drones, "packs": n.packs, "chargers": n.chargers}
        if capacity and n.id in capacity:
            cap.update(capacity[n.id])
        for name, ivs, fx in (
            ("drones", drone_iv[n.id], fixed.drones.get(n.id, [])),
            ("packs", pack_iv[n.id], fixed.packs.get(n.id, [])),
            ("chargers", chg_iv[n.id], fixed.chargers.get(n.id, [])),
        ):
            fx_ivs = fixed_ivs(fx, f"fx_{name}_{n.id}")
            all_iv = ivs + fx_ivs
            if all_iv:
                # committed work is a fact, not a choice: if rounding or an
                # outage leaves it above nominal capacity, plan around it
                # instead of declaring the whole model infeasible
                m.AddCumulative(all_iv, [1] * len(all_iv), max(cap[name], _max_overlap(fx), 0))
            routine = {"drones": routine_drone, "packs": routine_pack}.get(name, {}).get(n.id, [])
            if protect > 0 and routine:
                lim = max(cap[name] - protect, 0)
                # ROUTINE may use at most max(0, lim - committed(tau)) units
                # at any time tau. Every committed drone/pack interval starts
                # at `now`, so committed(tau) is non-increasing and keeping
                # only the `lim` latest-ending ones gives exactly
                # routine(tau) + min(lim, committed(tau)) <= lim,
                # which is always feasible for the committed work itself.
                keep = sorted(fx, key=lambda ab: ab[1])[-lim:] if lim > 0 else []
                cap_ivs = routine + fixed_ivs(keep, f"fxr_{name}_{n.id}")
                m.AddCumulative(cap_ivs, [1] * len(cap_ivs), lim)

    # Objective: serve value minus weighted wait, with
    #   wait = (takeoff - es) + (es - release) + deliver   for the chosen option.
    # `delay` is takeoff - es when chosen and pinned to 0 otherwise. Keeping
    # every cost coefficient non-negative matters: it keeps the LP relaxation
    # (and therefore the reported optimality gap) honest.
    terms = []
    for k, o in enumerate(options):
        delay = m.NewIntVar(0, o.ls - o.es, f"delay_{k}")
        m.Add(delay == start[k] - o.es).OnlyEnforceIf(x[k])
        m.Add(delay == 0).OnlyEnforceIf(x[k].Not())
        if objective == "service":
            terms.append(o.weight * x[k])
            continue
        fixed_wait = (o.es - o.release) + o.deliver
        terms.append(o.weight * (SERVE_BONUS - fixed_wait) * x[k])
        terms.append(-o.weight * delay)
    m.Maximize(sum(terms))

    if hint:
        for k, o in enumerate(options):
            h = hint.get(o.req)
            chosen = h is not None and h[0] == o.nest and o.es <= h[1] <= o.ls
            m.AddHint(x[k], 1 if chosen else 0)
            if chosen:
                m.AddHint(start[k], h[1])

    solver = cp_model.CpSolver()
    solver.parameters.max_deterministic_time = time_limit_s
    solver.parameters.max_time_in_seconds = 10 * time_limit_s
    solver.parameters.num_workers = workers
    # parallel search is only reproducible when the workers are interleaved
    solver.parameters.interleave_search = workers > 1
    solver.parameters.random_seed = seed
    solver.parameters.fix_variables_to_their_hinted_value = fix_hint
    status = solver.Solve(m)

    out: dict[int, Assignment] = {}
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        for k, o in enumerate(options):
            if solver.Value(x[k]):
                s = solver.Value(start[k])
                c = solver.Value(chg[k])
                out[o.req] = Assignment(o.req, o.nest, s, s + o.deliver, s + o.sortie, c, c + o.charge)
        obj, bnd = solver.ObjectiveValue(), solver.BestObjectiveBound()
    else:
        obj, bnd = float("nan"), float("nan")
    relaxed = (float(sum({o.req: o.weight for o in options}.values())) if objective == "service"
               else capacity_free_bound(options))
    return PlanResult(out, solver.StatusName(status), obj, bnd, time.perf_counter() - t0, len(options), relaxed)


def assign_units(intervals: list[tuple[int, int, object]], capacity: int) -> dict[object, int]:
    """Greedy interval colouring: give each (start, end, key) a unit index in
    [0, capacity). Sorting by start and reusing the unit that freed up
    earliest is optimal for interval graphs, so it succeeds whenever the
    cumulative constraint held."""
    free_at = [-math.inf] * capacity
    out = {}
    for s, e, key in sorted(intervals, key=lambda t: (t[0], t[1])):
        u = min(range(capacity), key=lambda i: free_at[i])
        if free_at[u] > s:
            raise ValueError("capacity exceeded; schedule violates the cumulative constraint")
        out[key] = u
        free_at[u] = e
    return out
