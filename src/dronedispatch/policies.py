"""Dispatch policies evaluated by the simulator.

FIFO            first come, first served; nearest nest that can launch now
Priority        highest clinical priority first, earliest deadline within a class
Nearest nest    Priority, but fly from the nearest nest unless waiting for it
                would miss the deadline (ablation for the optimizer's gain)
Priority+Prot   Priority, but ROUTINE sorties may not take the last `protect`
                drones/packs at a nest unless the request is about to expire
CP-SAT rolling  re-solve the CP-SAT model over open requests every few minutes
                (and immediately on a STAT/URGENT arrival or a disruption),
                then execute the plan; optional protection level
Planned         replay a fixed plan, e.g. the whole-day hindsight plan computed with
                the whole day's demand known in advance
"""
from __future__ import annotations

import math

from .optimizer import FixedBusy, build_options, solve
from .simulation import Simulator


def _best_nest(sim: Simulator, r, t: float, nests: list[str]) -> str:
    """Nest giving the earliest delivery; ties go to the nest with more ready packs."""
    def key(nid):
        p = sim.planned(r, nid, t)
        return (p.delivery_offset_min(sim.scn.spec), -len(sim.nests[nid].ready_packs(t)))
    return min(nests, key=key)


class _Greedy:
    name = "greedy"

    def __init__(self, protect: int = 0, slack_min: float = 15.0):
        self.protect = protect
        self.slack_min = slack_min

    def reset(self, sim): ...

    def on_event(self, sim, t, kind, payload): ...

    def order(self, sim, t):
        raise NotImplementedError

    def _allowed(self, sim: Simulator, r, nid: str, t: float) -> bool:
        if self.protect <= 0 or r.priority.value != "ROUTINE":
            return True
        ns = sim.nests[nid]
        spare = min(len(ns.free_drones(t)), len(ns.ready_packs(t))) - 1
        if spare >= self.protect:
            return True
        # close to its deadline: serve it anyway rather than lose it
        p = sim.planned(r, nid, t)
        latest = r.deadline - p.delivery_offset_min(sim.scn.spec)
        return latest - t <= self.slack_min

    def decide(self, sim: Simulator, t: float):
        for r in self.order(sim, t):
            cands = [nid for nid in sim.launchable_nests(r, t) if self._allowed(sim, r, nid, t)]
            if cands:
                # one launch per call: the simulator calls again with fresh state
                return [(r.id, _best_nest(sim, r, t, cands))]
        return []


class FIFO(_Greedy):
    name = "FIFO"

    def order(self, sim, t):
        return sorted(sim.pending.values(), key=lambda r: (r.release, r.id))


class PriorityGreedy(_Greedy):
    def __init__(self, protect: int = 0, slack_min: float = 15.0):
        super().__init__(protect, slack_min)
        self.name = "Priority" if protect == 0 else f"Priority+Protect{protect}"

    def order(self, sim, t):
        return sorted(sim.pending.values(), key=lambda r: (-r.weight, r.deadline, r.id))


class NearestNestPriority(PriorityGreedy):
    """Ablation baseline: the Priority rule, but a request is only flown from
    its nearest nest. It waits for that nest's drone or pack unless waiting
    any longer would miss the deadline, and only then borrows another nest.
    Tests how much of the optimizer's gain is just "don't fly from far away"."""

    def __init__(self, slack_min: float = 5.0):
        super().__init__()
        self.slack_min = slack_min
        self.name = "Priority + nearest nest"

    def pick(self, sim: Simulator, r, t: float) -> str | None:
        """Nest to launch r from right now, or None to keep it waiting."""
        cands = sim.launchable_nests(r, t)
        if not cands:
            return None
        home = [nid for nid in sim.nests if sim.can_meet(r, nid, t)]
        nearest = min(home, key=lambda nid: sim.planned(r, nid, t).distance_m)
        if nearest in cands:
            return nearest
        latest = r.deadline - sim.planned(r, nearest, t).delivery_offset_min(sim.scn.spec)
        if latest - t <= self.slack_min:
            return _best_nest(sim, r, t, cands)
        return None

    def decide(self, sim: Simulator, t: float):
        for r in self.order(sim, t):
            nest = self.pick(sim, r, t)
            if nest:
                return [(r.id, nest)]
        return []


class RollingCPSAT:
    """Rolling-horizon optimisation: plan over all open requests, commit only
    the sorties whose takeoff time has come, re-plan as information arrives."""

    def __init__(self, period_min: float = 10.0, time_limit_s: float = 1.0, protect: int = 0, workers: int = 1):
        self.period = period_min
        self.time_limit = time_limit_s
        self.protect = protect
        self.workers = workers
        self.name = "CP-SAT rolling" if protect == 0 else f"CP-SAT rolling+Protect{protect}"

    def reset(self, sim):
        self.plan: dict[int, tuple[str, int]] = {}
        self.last = -math.inf
        self.dirty = True

    def on_event(self, sim, t, kind, payload):
        if kind == "arrive" and sim.req[payload].priority.value != "ROUTINE":
            self.dirty = True
        elif kind in ("hold_end", "charger_fault", "repaired"):
            self.dirty = True
        elif kind == "land" and payload.aborted:
            self.dirty = True

    def _fixed(self, sim: Simulator, now: int) -> FixedBusy:
        """Resources already committed at `now`. A sortie in the air is seen
        the way the dispatcher sees it: as planned at takeoff (forecast wind,
        no abort). Its true landing time, energy and abort only become known
        at the `land` event, which triggers a re-plan."""
        spec = sim.scn.spec
        fb = FixedBusy()
        expected_land = {rid: max(s.plan_land, now + 1) for rid, s in sim.in_flight.items()}
        for nid, ns in sim.nests.items():
            flying = {s.drone: s for s in sim.in_flight.values() if s.nest == nid}
            dr, pk, ch = [], [], []
            for i in range(len(ns.drone_free)):
                until = max(ns.drone_free[i], ns.drone_down_until[i])
                if math.isinf(until):
                    until = expected_land[flying[i].req] + spec.turnaround_min
                if until > now:
                    dr.append((now, math.ceil(until)))
            # Packs still in the air will need a charger when they land. Replay
            # the simulator's first-come-first-served charging for them so the
            # plan reserves that charger time instead of double-booking it.
            charger_free = list(ns.charger_free)
            for f in charger_free:
                if f > now:
                    ch.append((now, math.ceil(f)))
            landing = sorted((expected_land[s.req], s.pack, s.plan_energy_wh) for s in flying.values())
            pack_back = {}
            for land, pack, wh in landing:
                c = min(range(len(charger_free)), key=lambda j: charger_free[j])
                start = max(land, charger_free[c])
                end = start + spec.charge_minutes(wh)
                charger_free[c] = end
                pack_back[pack] = end
                ch.append((math.ceil(start), math.ceil(end)))   # ceil both ends: back-to-back never overlaps
            for i, rdy in enumerate(ns.pack_ready):
                if math.isinf(rdy):
                    rdy = pack_back[i]
                if rdy > now:
                    pk.append((now, math.ceil(rdy)))
            fb.drones[nid], fb.packs[nid], fb.chargers[nid] = dr, pk, ch
        return fb

    def _replan(self, sim: Simulator, t: float) -> None:
        # The planner never reads the weather-hold schedule: the simulator
        # only asks for decisions outside holds, and when a hold lifts the
        # `hold_end` event triggers a fresh plan.
        now = math.ceil(t - 1e-9)
        opts = build_options(sim.scn, list(sim.pending.values()), now)
        if opts:
            res = solve(sim.scn, opts, self._fixed(sim, now), time_limit_s=self.time_limit,
                        workers=self.workers, hint=self.plan, seed=sim.scn.seed, protect=self.protect)
            sim.solver_calls += 1
            sim.solver_time_s += res.wall_s
            self.plan = {a.req: (a.nest, a.takeoff) for a in res.assignments.values()}
        else:
            self.plan = {}
        self.last = t
        self.dirty = False
        sim.schedule_wakeup(t + self.period)
        for nest, tk in self.plan.values():
            sim.schedule_wakeup(tk)

    def decide(self, sim: Simulator, t: float):
        if self.dirty or t - self.last >= self.period - 1e-9:
            self._replan(sim, t)
        due = sorted((tk, rid, nest) for rid, (nest, tk) in self.plan.items() if tk <= t + 1e-9 and rid in sim.pending)
        for tk, rid, nest in due:
            if nest in sim.launchable_nests(sim.pending[rid], t):
                del self.plan[rid]
                return [(rid, nest)]
        if due:
            # the plan is out of date (resource not there yet); look again soon
            sim.schedule_wakeup(t + 1.0)
            if t - self.last >= 2.0:
                self.dirty = True
        return []


class Planned:
    """Execute a precomputed plan {req: (nest, takeoff)} as closely as the
    physical resources allow. Requests the plan leaves out, or whose planned
    sortie is more than `give_up_min` late because the resources are not
    there, fall back to the Priority + nearest-nest rule, so one stale entry
    cannot strand a request for the rest of the day."""

    def __init__(self, plan: dict[int, tuple[str, int]], name: str = "Hindsight CP-SAT", give_up_min: float = 15.0):
        self.plan = dict(plan)
        self.name = name
        self.give_up = give_up_min

    def reset(self, sim):
        self.todo = dict(self.plan)
        for nest, tk in self.todo.values():
            sim.schedule_wakeup(tk)
        self.fallback = NearestNestPriority()
        self.fallback_used = 0

    def on_event(self, sim, t, kind, payload): ...

    def decide(self, sim: Simulator, t: float):
        due = sorted((tk, rid, nest) for rid, (nest, tk) in self.todo.items() if tk <= t + 1e-9 and rid in sim.pending)
        for tk, rid, nest in due:
            if nest in sim.launchable_nests(sim.pending[rid], t):
                del self.todo[rid]
                return [(rid, nest)]
            if t - tk > self.give_up:
                del self.todo[rid]
        if due:
            sim.schedule_wakeup(t + 1.0)
        for r in self.fallback.order(sim, t):
            if r.id in self.todo:
                continue
            out = self.fallback.pick(sim, r, t)
            if out:
                self.fallback_used += 1
                return [(r.id, out)]
        return []
