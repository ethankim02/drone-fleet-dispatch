"""Discrete-event simulation of one operating day.

The simulator owns the *physical* truth: actual wind (forecast + error),
weather holds, in-flight aborts and charger faults. Dispatch policies only see
what an operations center would see at time t (released requests, resource
states, the forecast) and decide which sorties to launch now.

Resources are tracked per individual unit, so every schedule the simulator
produces is physically feasible by construction:

* drone   - busy from takeoff until landing + turnaround (or until repaired)
* pack    - busy from takeoff until its recharge finishes
* charger - charges one pack at a time, first come first served on landing
"""
from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np

from .energy import Wind, plan_sortie
from .optimizer import planning_wind
from .scenario import Request, Scenario


def shifted_wind(wind: Wind, size_ms: float, dir_deg: float) -> Wind:
    """`wind` plus a vector of `size_ms` pointing toward `dir_deg`."""
    e = wind.speed_ms * math.sin(math.radians(wind.to_deg)) + size_ms * math.sin(math.radians(dir_deg))
    n = wind.speed_ms * math.cos(math.radians(wind.to_deg)) + size_ms * math.cos(math.radians(dir_deg))
    return Wind(math.hypot(e, n), math.degrees(math.atan2(e, n)) % 360.0)


class Policy(Protocol):
    name: str

    def reset(self, sim: "Simulator") -> None: ...

    def decide(self, sim: "Simulator", t: float) -> list[tuple[int, str]]: ...

    def on_event(self, sim: "Simulator", t: float, kind: str, payload) -> None: ...


@dataclass
class NestState:
    drone_free: list[float]
    drone_down_until: list[float]
    pack_ready: list[float]
    charger_free: list[float]

    def free_drones(self, t: float) -> list[int]:
        return [i for i, (f, d) in enumerate(zip(self.drone_free, self.drone_down_until)) if f <= t + 1e-9 and d <= t + 1e-9]

    def ready_packs(self, t: float) -> list[int]:
        return [i for i, r in enumerate(self.pack_ready) if r <= t + 1e-9]


@dataclass
class Sortie:
    req: int
    nest: str
    drone: int
    pack: int
    priority: str
    release: float
    deadline: float
    takeoff: float
    deliver: float           # nan if aborted
    land: float
    charge_start: float = math.nan
    charge_end: float = math.nan
    energy_wh: float = 0.0
    landing_soc: float = 1.0
    aborted: bool = False
    lost: bool = False       # propulsion-loss abort beyond glide range: aircraft down off-site
    wind_ms: float = 0.0
    distance_km: float = 0.0
    # what the planner expected at takeoff (forecast wind + margin, no abort);
    # dispatch policies may only read these while the sortie is in the air
    plan_land: float = math.nan
    plan_energy_wh: float = 0.0


@dataclass
class DayResult:
    scenario: Scenario
    policy: str
    sorties: list[Sortie]
    outcome: dict[int, str]          # req -> served | late | missed
    deliver_time: dict[int, float]
    events: list[tuple[float, str, str]] = field(default_factory=list)
    solver_calls: int = 0
    solver_time_s: float = 0.0
    solver_failures: int = 0
    solver_wall_cap_hits: int = 0


class Simulator:
    def __init__(self, scn: Scenario, policy: Policy, seed: int | None = None):
        self.scn = scn
        self.policy = policy
        # Random events tied to a sortie (abort, where it turns back, repair
        # time) are drawn from a stream keyed by (request, attempt), not from
        # one sequential RNG. Every policy therefore faces the same disruption
        # for the same request: common random numbers across policies.
        self._base_seed = scn.seed + 10_007 if seed is None else seed
        self.t = 0.0
        self.nests = {
            n.id: NestState([0.0] * n.drones, [0.0] * n.drones, [0.0] * n.packs, [0.0] * n.chargers)
            for n in scn.nests
        }
        self.req = {r.id: r for r in scn.requests}
        self.pending: dict[int, Request] = {}
        self.in_flight: dict[int, Sortie] = {}
        self.sorties: list[Sortie] = []
        self.outcome: dict[int, str] = {}
        self.deliver_time: dict[int, float] = {}
        self.events: list[tuple[float, str, str]] = []
        self._heap: list = []
        self._seq = 0
        self.solver_calls = 0
        self.solver_time_s = 0.0
        self.solver_failures = 0
        self.solver_wall_cap_hits = 0
        self._attempts: dict[int, int] = {}

    # ------------------------------------------------------------------ events
    def push(self, t: float, kind: str, payload=None) -> None:
        self._seq += 1
        heapq.heappush(self._heap, (t, self._seq, kind, payload))

    def schedule_wakeup(self, t: float) -> None:
        if t > self.t + 1e-9:
            self.push(t, "wake")

    def log(self, msg: str, kind: str = "info") -> None:
        self.events.append((self.t, kind, msg))

    # ------------------------------------------------------------ observations
    def on_hold(self, t: float) -> bool:
        return self.scn.weather.on_hold(t)

    def planned(self, r: Request, nest_id: str, t: float):
        """Planner's view of a sortie launched at t (forecast wind + margin)."""
        n = self.scn.nest(nest_id)
        p = plan_sortie(n.latlon, self.scn.site(r.site_id).latlon, r.payload_kg, planning_wind(self.scn, t), self.scn.spec)
        return p

    def can_meet(self, r: Request, nest_id: str, t: float) -> bool:
        p = self.planned(r, nest_id, t)
        return p.feasible and t + p.delivery_offset_min(self.scn.spec) <= r.deadline + 1e-9

    def launchable_nests(self, r: Request, t: float) -> list[str]:
        """Nests that could launch r right now and meet its deadline."""
        if self.on_hold(t):
            return []
        out = []
        for nid, ns in self.nests.items():
            if ns.free_drones(t) and ns.ready_packs(t) and self.can_meet(r, nid, t):
                out.append(nid)
        return out

    # ------------------------------------------------------------------ actions
    def launch(self, rid: int, nest_id: str) -> Sortie:
        t = self.t
        r = self.pending[rid]
        ns = self.nests[nest_id]
        drones, packs = ns.free_drones(t), ns.ready_packs(t)
        assert drones and packs and not self.on_hold(t), "policy launched without resources"
        # take the drone/pack that has been idle longest (spreads wear evenly)
        d = min(drones, key=lambda i: ns.drone_free[i])
        p = min(packs, key=lambda i: ns.pack_ready[i])
        spec = self.scn.spec
        site = self.scn.site(r.site_id)
        nest = self.scn.nest(nest_id)
        wind = self.scn.weather.actual_at(t)
        act = plan_sortie(nest.latlon, site.latlon, r.payload_kg, wind, spec)

        attempt = self._attempts.get(rid, 0)
        self._attempts[rid] = attempt + 1
        draw = self.sortie_draws(rid, attempt)
        dis = self.scn.disruptions
        aborted = draw["abort"] < dis.abort_prob
        lost = False
        if aborted:
            # turn back after a random fraction of the planned flight time
            u = draw["turn_back"]
            flight_s = u * (act.t_out_s + act.t_back_s)
            land = t + (2 * spec.vtol_s + flight_s) / 60.0
            energy = spec.p_hover_w * 2 * spec.vtol_s / 3600 + u * (act.energy_wh - spec.p_hover_w * (2 * spec.vtol_s + spec.drop_hover_s) / 3600)
            deliver = math.nan
            # a propulsion loss happens where it would have turned back, about
            # u x distance from the nest; beyond glide range it lands off-site
            if draw["engine"] < dis.abort_engine_frac and u * act.distance_m / 1000 > dis.glide_range_km:
                lost = True
                land = t + (spec.vtol_s + flight_s / 2) / 60.0 + dis.cruise_agl_m / dis.glide_sink_ms / 60.0
                energy = spec.p_hover_w * spec.vtol_s / 3600 + u / 2 * (act.energy_wh - spec.p_hover_w * (2 * spec.vtol_s + spec.drop_hover_s) / 3600)
        else:
            deliver = t + act.delivery_offset_min(spec)   # the outbound leg is unchanged
            shift = dis.wind_shift_ms(draw["shift_size"])
            if shift > 0:
                # the wind changes at the drop point; the return leg flies in it
                back = shifted_wind(wind, shift, 360.0 * draw["shift_dir"])
                act = plan_sortie(nest.latlon, site.latlon, r.payload_kg, wind, spec, wind_back=back)
            if shift == 0 or act.energy_wh <= spec.battery_wh:
                land = t + act.sortie_minutes(spec)
                energy = act.energy_wh
            else:
                # cannot get home in the new wind (no headway, or the pack
                # runs flat): forced landing off-site after the drop, counted
                # like a propulsion loss
                lost = True
                land = deliver + dis.cruise_agl_m / dis.glide_sink_ms / 60.0
                energy = spec.battery_wh

        expect = self.planned(r, nest_id, t)
        s = Sortie(rid, nest_id, d, p, r.priority.value, r.release, r.deadline, t, deliver, land,
                   energy_wh=energy, landing_soc=1 - energy / spec.battery_wh, aborted=aborted, lost=lost,
                   wind_ms=wind.speed_ms, distance_km=act.distance_m / 1000,
                   plan_land=t + expect.sortie_minutes(spec), plan_energy_wh=expect.energy_wh)
        ns.drone_free[d] = math.inf
        ns.pack_ready[p] = math.inf
        del self.pending[rid]
        self.in_flight[rid] = s
        self.sorties.append(s)
        if not aborted:
            self.push(deliver, "deliver", s)
        self.push(land, "land", s)
        return s

    def sortie_draws(self, rid: int, attempt: int) -> dict[str, float]:
        g = np.random.default_rng([self._base_seed, rid, attempt])
        a, b = self.scn.disruptions.abort_repair_min
        # new draws go last so that earlier ones keep their values
        return {"abort": g.random(), "turn_back": g.random(), "repair": g.uniform(a, b),
                "engine": g.random(), "shift_size": g.random(), "shift_dir": g.random()}

    # --------------------------------------------------------------- main loop
    def run(self) -> DayResult:
        scn = self.scn
        for r in scn.requests:
            self.push(r.release, "arrive", r.id)
        for a, b in scn.weather.holds:
            self.push(a, "hold_start", (a, b))
            self.push(b, "hold_end", (a, b))
        for nest_id, a, b in scn.charger_faults:
            self.push(a, "charger_fault", (nest_id, b - a))
        self.policy.reset(self)

        while self._heap:
            t = self._heap[0][0]
            self.t = t
            while self._heap and self._heap[0][0] <= t + 1e-9:
                _, _, kind, payload = heapq.heappop(self._heap)
                self._handle(kind, payload)
                self.policy.on_event(self, t, kind, payload)
            self._expire(t)
            if t < scn.horizon and not self.on_hold(t):
                # ask the policy repeatedly so each choice sees the resources
                # left over by the previous launch at the same instant
                for _ in range(1000):
                    launched = False
                    for rid, nest_id in self.policy.decide(self, t):
                        if rid in self.pending and nest_id in self.launchable_nests(self.pending[rid], t):
                            self.launch(rid, nest_id)
                            launched = True
                    if not launched:
                        break
        for rid in list(self.pending):
            self.outcome[rid] = "missed"
        return DayResult(scn, self.policy.name, self.sorties, self.outcome, self.deliver_time, self.events,
                         self.solver_calls, self.solver_time_s, self.solver_failures,
                         self.solver_wall_cap_hits)

    def _handle(self, kind: str, payload) -> None:
        scn = self.scn
        if kind == "arrive":
            r = self.req[payload]
            self.pending[r.id] = r
        elif kind == "deliver":
            s: Sortie = payload
            self.deliver_time[s.req] = s.deliver
            self.outcome[s.req] = "served" if s.deliver <= s.deadline + 1e-9 else "late"
        elif kind == "land":
            s: Sortie = payload
            ns = self.nests[s.nest]
            spec = scn.spec
            if s.lost:
                # down off-site: drone and pack are out for the rest of the day
                out_until = float(scn.horizon + 600)
                ns.drone_down_until[s.drone] = ns.drone_free[s.drone] = out_until
                ns.pack_ready[s.pack] = out_until
                self.in_flight.pop(s.req, None)
                if not s.aborted:
                    # delivered, then could not get home in the changed wind
                    self.log(f"{s.nest} drone {s.drone} could not return from request {s.req} "
                             f"in the changed wind; forced landing, aircraft and pack out for the day", "abort")
                    return
                self.log(f"{s.nest} drone {s.drone} lost propulsion on request {s.req} "
                         f"beyond glide range; aircraft and pack out for the day", "abort")
                r = self.req[s.req]
                if self.t < r.deadline:
                    self.pending[r.id] = r
                else:
                    self.outcome[r.id] = "missed"
                self.in_flight.pop(s.req, None)
                return
            if s.aborted:
                repair = self.sortie_draws(s.req, self._attempts[s.req] - 1)["repair"]
                ns.drone_down_until[s.drone] = s.land + repair
                ns.drone_free[s.drone] = s.land + repair
                self.push(s.land + repair, "repaired", (s.nest, s.drone))
                self.log(f"{s.nest} drone {s.drone} aborted request {s.req}; inspection {repair:.0f} min", "abort")
                r = self.req[s.req]
                if self.t < r.deadline:
                    self.pending[r.id] = r     # back in the queue if it can still be saved
                else:
                    self.outcome[r.id] = "missed"
            else:
                ns.drone_free[s.drone] = s.land + spec.turnaround_min
                self.push(ns.drone_free[s.drone], "drone_free", s.nest)
            if s.energy_wh > spec.usable_wh:
                self.log(f"request {s.req} landed below reserve (SOC {s.landing_soc:.0%})", "reserve")
            # recharge: first available charger at this nest
            c = min(range(len(ns.charger_free)), key=lambda i: ns.charger_free[i])
            start = max(s.land, ns.charger_free[c])
            end = start + spec.charge_minutes(s.energy_wh)
            ns.charger_free[c] = end
            ns.pack_ready[s.pack] = end
            s.charge_start, s.charge_end = start, end
            self.push(end, "pack_ready", s.nest)
            self.in_flight.pop(s.req, None)
        elif kind == "repaired":
            self.log(f"{payload[0]} drone {payload[1]} back in service", "repair")
        elif kind == "charger_fault":
            nest_id, dur = payload
            ns = self.nests[nest_id]
            # the fault takes the charger that frees up first; a pack already
            # on it finishes its cycle (the fault is found when it is swapped)
            c = min(range(len(ns.charger_free)), key=lambda i: ns.charger_free[i])
            ns.charger_free[c] = max(ns.charger_free[c], self.t) + dur
            self.log(f"{nest_id} charger {c} offline for {dur} min", "fault")
        elif kind == "hold_start":
            self.log(f"weather hold until {scn.clock(payload[1])}: no takeoffs", "hold")
        elif kind == "hold_end":
            self.log("weather hold lifted", "hold")

    def _expire(self, t: float) -> None:
        """Drop requests that no nest could still deliver on time."""
        for rid, r in list(self.pending.items()):
            if not any(self.can_meet(r, nid, t) for nid in self.nests):
                del self.pending[rid]
                self.outcome[rid] = "missed"


def simulate(scn: Scenario, policy: Policy, seed: int | None = None) -> DayResult:
    return Simulator(scn, policy, seed).run()
