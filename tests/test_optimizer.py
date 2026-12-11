"""Small hand-built instances where the right answer is obvious."""
from dataclasses import replace

import pytest

from dronedispatch.energy import Wind
from dronedispatch.geo import offset_point
from dronedispatch.optimizer import FixedBusy, assign_units, build_options, solve
from dronedispatch.scenario import Nest, Priority, Request, Site, make_scenario


def tiny(cfg, requests, drones=1, packs=1, chargers=1):
    base = make_scenario(cfg, seed=0, disruptions=False)
    nest = Nest("A", "Test nest", 30.27, -97.74, drones, packs, chargers)
    lat, lon = offset_point(30.27, -97.74, 10_000, 90)
    far_lat, far_lon = offset_point(30.27, -97.74, 60_000, 90)
    sites = (Site("S1", "Near", "hospital", lat, lon, 1.0), Site("S2", "Out of range", "clinic", far_lat, far_lon, 1.0))
    calm = replace(base.weather, forecast=(Wind(),) * 12, actual=(Wind(),) * 12, holds=())
    return replace(base, nests=(nest,), sites=sites, requests=tuple(requests), weather=calm, wind_margin_ms=0.0)


def req(i, release, pr=Priority.ROUTINE, site="S1", sla=180, w=1):
    return Request(i, site, release, pr, 1.0, release + sla, w)


def test_out_of_range_request_gets_no_option(cfg):
    scn = tiny(cfg, [req(0, 0, site="S2")])
    assert build_options(scn, scn.requests) == []


def test_one_drone_serves_conflicting_requests_in_sequence(cfg):
    scn = tiny(cfg, [req(0, 0), req(1, 0)], drones=1, packs=2, chargers=2)
    res = solve(scn, build_options(scn, scn.requests), time_limit_s=5)
    a, b = sorted(res.assignments.values(), key=lambda a: a.takeoff)
    opt = build_options(scn, scn.requests)[0]
    assert b.takeoff >= a.takeoff + opt.sortie + opt.turnaround


def test_single_pack_forces_a_recharge_between_sorties(cfg):
    scn = tiny(cfg, [req(0, 0), req(1, 0)], drones=2, packs=1, chargers=1)
    res = solve(scn, build_options(scn, scn.requests), time_limit_s=5)
    a, b = sorted(res.assignments.values(), key=lambda a: a.takeoff)
    assert b.takeoff >= a.charge_end


def test_stat_wins_when_only_one_can_be_served(cfg):
    # both requests have tight deadlines, one drone, one pack: only one fits
    reqs = [req(0, 0, Priority.ROUTINE, sla=20, w=1), req(1, 0, Priority.STAT, sla=20, w=10)]
    scn = tiny(cfg, reqs)
    res = solve(scn, build_options(scn, scn.requests), time_limit_s=5)
    assert set(res.assignments) == {1}


def test_deadlines_are_hard(cfg):
    reqs = [req(i, 0, Priority.URGENT, sla=60, w=4) for i in range(6)]
    scn = tiny(cfg, reqs, drones=2, packs=3, chargers=1)
    res = solve(scn, build_options(scn, scn.requests), time_limit_s=10)
    for a in res.assignments.values():
        assert a.deliver <= scn.requests[a.req].deadline
    assert 0 < len(res.assignments) < 6


def test_fixed_busy_units_are_respected(cfg):
    scn = tiny(cfg, [req(0, 0)], drones=1, packs=1, chargers=1)
    busy = FixedBusy(drones={"A": [(0, 50)]})
    res = solve(scn, build_options(scn, scn.requests), fixed=busy, time_limit_s=5)
    assert res.assignments[0].takeoff >= 50


def test_protection_level_holds_back_the_last_drone_for_routine(cfg):
    scn = tiny(cfg, [req(0, 0)], drones=1, packs=2, chargers=2)
    opts = build_options(scn, scn.requests)
    assert solve(scn, opts, time_limit_s=5).assignments
    assert not solve(scn, opts, time_limit_s=5, protect=1).assignments


def test_objective_bound_is_valid(cfg):
    scn = make_scenario(cfg, seed=1, demand_scale=0.3, disruptions=False)
    res = solve(scn, build_options(scn, scn.requests), time_limit_s=10, workers=4)
    assert res.objective <= res.best_bound + 1e-6
    assert 0 <= res.gap < 0.05


def test_assign_units_colours_intervals():
    ivs = [(0, 10, "a"), (5, 15, "b"), (10, 20, "c"), (12, 14, "d")]
    units = assign_units(ivs, 3)
    for (s1, e1, k1) in ivs:
        for (s2, e2, k2) in ivs:
            if k1 < k2 and units[k1] == units[k2]:
                assert e1 <= s2 or e2 <= s1
    with pytest.raises(ValueError):
        assign_units(ivs, 2)


def test_protection_still_binds_when_every_drone_is_busy(cfg):
    # 3 drones, protect 1: ROUTINE may hold at most 2 minus what is committed.
    # All three drones are out until 30, 40 and 50, so ROUTINE may only take
    # off once two of them are back (at 40), not as soon as the first is (30).
    scn = tiny(cfg, [req(0, 0)], drones=3, packs=6, chargers=6)
    busy = FixedBusy(drones={"A": [(0, 30), (0, 40), (0, 50)]})
    opts = build_options(scn, scn.requests)
    free = solve(scn, opts, fixed=busy, time_limit_s=5)
    protected = solve(scn, opts, fixed=busy, time_limit_s=5, protect=1)
    assert free.assignments[0].takeoff == 30
    assert protected.assignments[0].takeoff == 40


def test_options_are_split_by_forecast_hour(cfg):
    scn = tiny(cfg, [req(0, 30, sla=180)])
    opts = build_options(scn, scn.requests)
    assert len(opts) > 1
    for o in opts:
        assert o.es // 60 == o.ls // 60          # one forecast hour per option
    assert sorted(o.es for o in opts) == [30, 60, 120, 180][:len(opts)]
