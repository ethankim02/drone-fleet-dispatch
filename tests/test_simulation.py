"""Invariants every simulated day must satisfy, for every policy."""
from collections import defaultdict

import pytest

from dronedispatch.experiments import clairvoyant
from dronedispatch.metrics import kpis
from dronedispatch.policies import FIFO, PriorityGreedy, RollingCPSAT
from dronedispatch.scenario import make_scenario
from dronedispatch.simulation import simulate

POLICIES = [FIFO, PriorityGreedy, lambda: PriorityGreedy(protect=1), lambda: RollingCPSAT(time_limit_s=0.3)]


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
            drone[(s.nest, s.drone)].append((s.takeoff, s.land))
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


def test_clairvoyant_is_not_worse_than_greedy(cfg):
    scn = make_scenario(cfg, seed=4, demand_scale=0.5, disruptions=False)
    day, res = clairvoyant(scn, time_limit_s=10, workers=2)
    assert kpis(day)["weighted_service"] >= kpis(simulate(scn, PriorityGreedy()))["weighted_service"] - 1e-9
