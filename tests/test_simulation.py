"""Invariants every simulated day must satisfy, for every policy."""
from collections import defaultdict

import pytest

import math
from dataclasses import replace

from dronedispatch.experiments import hindsight
from dronedispatch.metrics import kpis
from dronedispatch.policies import FIFO, NearestNestPriority, PriorityGreedy, RollingCPSAT
from dronedispatch.scenario import make_scenario
from dronedispatch.simulation import simulate

POLICIES = [FIFO, PriorityGreedy, NearestNestPriority, lambda: PriorityGreedy(protect=1),
            lambda: RollingCPSAT(time_limit_s=0.3)]


@pytest.fixture(scope="module")
def days(cfg):
    scn = make_scenario(cfg, seed=2, demand_scale=0.6)
    return scn, [simulate(scn, p()) for p in POLICIES]


def _no_overlap(intervals):
    intervals = sorted(intervals)
    return all(a[1] <= b[0] + 1e-6 for a, b in zip(intervals, intervals[1:]))


def test_units_are_never_double_booked(days):
    scn, results = days
    for res in results:
        drone, pack = defaultdict(list), defaultdict(list)
        for s in res.sorties:
            # a drone is busy from takeoff until its turnaround after landing
            drone[(s.nest, s.drone)].append((s.takeoff, s.land + scn.spec.turnaround_min))
            pack[(s.nest, s.pack)].append((s.takeoff, s.charge_end))
        assert all(_no_overlap(v) for v in drone.values()), res.policy
        assert all(_no_overlap(v) for v in pack.values()), res.policy


def test_chargers_never_exceed_capacity(days):
    scn, results = days
    for res in results:
        for n in scn.nests:
            ev = []
            for s in res.sorties:
                if s.nest == n.id:
                    ev += [(s.charge_start, 1), (s.charge_end, -1)]
            level = 0
            for _, d in sorted(ev, key=lambda e: (e[0], e[1])):
                level += d
                assert level <= n.chargers


def test_every_request_has_an_outcome(days):
    scn, results = days
    for res in results:
        assert set(res.outcome) == {r.id for r in scn.requests}
        for rid, o in res.outcome.items():
            if o == "served":
                assert res.deliver_time[rid] <= scn.requests[rid].deadline + 1e-6


def test_no_takeoff_during_hold_or_before_release(days):
    scn, results = days
    for res in results:
        for s in res.sorties:
            assert s.takeoff >= s.release
            assert not scn.weather.on_hold(s.takeoff)
            assert s.takeoff < scn.horizon


def test_priority_protects_stat_better_than_fifo(cfg):
    stat = {"FIFO": [], "Priority": []}
    for seed in range(3):
        scn = make_scenario(cfg, seed=seed, demand_scale=1.3)
        stat["FIFO"].append(kpis(simulate(scn, FIFO()))["sla_STAT"])
        stat["Priority"].append(kpis(simulate(scn, PriorityGreedy()))["sla_STAT"])
    assert sum(stat["Priority"]) > sum(stat["FIFO"])


def test_simulation_is_reproducible(cfg):
    scn = make_scenario(cfg, seed=9, demand_scale=0.5)
    a, b = kpis(simulate(scn, PriorityGreedy())), kpis(simulate(scn, PriorityGreedy()))
    assert a == b


def test_hindsight_plan_and_bound(cfg):
    scn = replace(make_scenario(cfg, seed=4, demand_scale=0.5, disruptions=False), wind_margin_ms=0.0)
    day, info = hindsight(scn, time_limit_s=10)
    hs = kpis(day)["weighted_service"]
    greedy = kpis(simulate(scn, PriorityGreedy()))["weighted_service"]
    assert hs >= greedy - 0.02             # warm-started from the better policy
    assert info["ub_weighted_service"] <= 1.0
    # the bound holds for the plan it was computed from (small slack for the
    # continuous-time simulator vs the integer-minute model)
    assert hs <= info["ub_weighted_service"] + 0.02


def test_abort_draws_are_common_across_policies(cfg):
    """Common random numbers: the same request gets the same abort outcome
    whichever policy flies it."""
    scn = make_scenario(cfg, seed=3)
    a, b = simulate(scn, FIFO()), simulate(scn, PriorityGreedy())
    def first_attempt(day):
        out = {}
        for s in day.sorties:
            out.setdefault(s.req, s.aborted)
        return out
    fa, fb = first_attempt(a), first_attempt(b)
    both = fa.keys() & fb.keys()
    assert len(both) > 100
    assert all(fa[r] == fb[r] for r in both)


def test_rolling_planner_does_not_read_the_hold_schedule(cfg):
    """The first plan of the day must not depend on when a storm will hit or
    end: that is information the operations center does not have."""
    scn = make_scenario(cfg, seed=4)
    assert scn.weather.holds
    no_holds = replace(scn, weather=replace(scn.weather, holds=()))
    plans = []
    for s in (scn, no_holds):
        pol = RollingCPSAT(time_limit_s=0.3)
        from dronedispatch.simulation import Simulator
        sim = Simulator(s, pol)
        for r in s.requests:
            if r.release <= 60:
                sim.pending[r.id] = r
        pol.reset(sim)
        pol._replan(sim, 60.0)
        plans.append(pol.plan)
    assert plans[0] == plans[1]


def test_rolling_cpsat_is_deterministic(cfg):
    scn = make_scenario(cfg, seed=9, demand_scale=0.5)
    a = kpis(simulate(scn, RollingCPSAT(time_limit_s=0.3)))
    b = kpis(simulate(scn, RollingCPSAT(time_limit_s=0.3)))
    a.pop("solver_s"), b.pop("solver_s")
    assert a == b


def test_nearest_nest_rule_flies_from_the_nearest_nest_mostly(cfg):
    scn = make_scenario(cfg, seed=1)
    k = kpis(simulate(scn, NearestNestPriority()))
    assert k["share_not_nearest"] < kpis(simulate(scn, PriorityGreedy()))["share_not_nearest"]


def test_replans_reserve_chargers_for_packs_in_the_air(cfg):
    """Committed charger time (including packs still flying) never exceeds the
    chargers a nest has, so the planner never double-books a charger."""
    from dronedispatch.optimizer import _max_overlap
    scn = make_scenario(cfg, seed=0)
    pol = RollingCPSAT(time_limit_s=0.3)
    seen = []
    orig = pol._fixed

    def checked(sim, now):
        fb = orig(sim, now)
        for n in scn.nests:
            assert _max_overlap(fb.chargers[n.id]) <= n.chargers
        flying = [s for s in sim.in_flight.values()]
        if flying:
            seen.append(sum(len(v) for v in fb.chargers.values()))
        return fb

    pol._fixed = checked
    simulate(scn, pol)
    assert seen and max(seen) > 0


def test_planner_sees_sorties_in_the_air_only_as_planned(cfg):
    """While a sortie is flying, the planner must not know whether it will
    abort, when it will really land or how much energy it really used."""
    scn = make_scenario(cfg, seed=2)
    pol = RollingCPSAT(time_limit_s=0.3)
    orig = pol._fixed
    checks = []

    def checked(sim, now):
        fb = orig(sim, now)
        flying = list(sim.in_flight.values())
        if flying:
            saved = [(s.aborted, s.land, s.energy_wh) for s in flying]
            for s in flying:
                s.aborted, s.land, s.energy_wh = not s.aborted, s.land + 37, s.energy_wh * 0.5
            assert orig(sim, now) == fb
            for s, (a, l, e) in zip(flying, saved):
                s.aborted, s.land, s.energy_wh = a, l, e
            checks.append(len(flying))
        return fb

    pol._fixed = checked
    simulate(scn, pol)
    assert checks
