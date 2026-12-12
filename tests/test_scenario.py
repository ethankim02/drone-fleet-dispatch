from dronedispatch.energy import Wind, plan_sortie
from dronedispatch.scenario import Priority, make_scenario


def test_same_seed_same_day(cfg):
    a, b = make_scenario(cfg, seed=11), make_scenario(cfg, seed=11)
    assert a.requests == b.requests and a.weather == b.weather and a.charger_faults == b.charger_faults


def test_different_seed_different_demand_same_network(cfg):
    a, b = make_scenario(cfg, seed=1), make_scenario(cfg, seed=2)
    assert a.requests != b.requests
    assert a.sites == b.sites and a.nests == b.nests


def test_requests_are_consistent(cfg):
    scn = make_scenario(cfg, seed=3)
    rel = [r.release for r in scn.requests]
    assert rel == sorted(rel)
    for r in scn.requests:
        c = scn.classes[r.priority]
        assert r.deadline - r.release == c.sla_min
        assert c.payload_kg[0] <= r.payload_kg <= c.payload_kg[1]
        assert 0 <= r.release < scn.horizon


def test_labs_never_order_stat(cfg):
    scn = make_scenario(cfg, seed=4, demand_scale=2.0)
    for r in scn.requests:
        if scn.site(r.site_id).kind == "lab":
            assert r.priority != Priority.STAT


def test_every_site_is_reachable_from_some_nest(cfg):
    scn = make_scenario(cfg, seed=0)
    for s in scn.sites:
        assert any(plan_sortie(n.latlon, s.latlon, 2.2, Wind(), scn.spec).feasible for n in scn.nests)


def test_disruption_free_day_has_perfect_forecast(cfg):
    scn = make_scenario(cfg, seed=5, disruptions=False)
    assert scn.weather.actual == scn.weather.forecast
    assert scn.weather.holds == () and scn.charger_faults == ()
    assert scn.disruptions.abort_prob == 0


def test_demand_levels_are_nested_and_leave_weather_alone(cfg):
    """A demand sweep must compare like with like: the 1.0x day's requests
    are a subset of the 1.4x day's, and weather and charger faults do not
    change with demand."""
    lo, hi = make_scenario(cfg, seed=7), make_scenario(cfg, seed=7, demand_scale=1.4)
    key = lambda scn: {(r.release, r.site_id, r.priority, r.payload_kg) for r in scn.requests}
    assert key(lo) < key(hi)
    assert lo.weather == hi.weather and lo.charger_faults == hi.charger_faults
