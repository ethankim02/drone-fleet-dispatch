"""CMU ALFA loader and real-flight checks, on small synthetic flights with a
known answer (no download needed), plus the committed ALFA results."""
import json
import math
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from dronedispatch.alfa import engine_out, ground_speed_check, load_flight, wind_drift, wind_shift_quantiles
from dronedispatch.energy import Wind, ground_speed_ms, plan_sortie
from dronedispatch.geo import bearing_deg
from dronedispatch.metrics import kpis
from dronedispatch.policies import PriorityGreedy
from dronedispatch.scenario import make_scenario
from dronedispatch.simulation import shifted_wind, simulate

RES = Path(__file__).resolve().parents[1] / "results"


def _write_flight(folder: Path, *, airspeed=16.0, track_deg=90.0, wind_to_deg=270.0, wind=3.0,
                  seconds=120, hz=5, engine_cut_s=None, sink=2.0, wind_lag_s=0.0):
    """A straight flight that obeys the wind triangle exactly. ALFA's wind
    topic points to where the wind comes FROM, so it is written negated."""
    folder.mkdir(parents=True)
    t = np.arange(0, seconds, 1 / hz)
    ns = (1_600_000_000 + t) * 1e9
    gs = ground_speed_ms(airspeed, track_deg, Wind(wind, wind_to_deg))
    ge, gn = gs * math.sin(math.radians(track_deg)), gs * math.cos(math.radians(track_deg))
    we, wn = wind * math.sin(math.radians(wind_to_deg)), wind * math.cos(math.radians(wind_to_deg))
    alt = np.full_like(t, 400.0)
    climb = np.zeros_like(t)
    if engine_cut_s is not None:
        after = t >= engine_cut_s
        alt[after] = 400.0 - sink * (t[after] - engine_cut_s)
        climb[after] = -sink
    pd.DataFrame({"%time": ns.astype(np.int64), "field.airspeed": airspeed, "field.groundspeed": gs,
                  "field.heading": track_deg, "field.throttle": 0.5, "field.altitude": alt,
                  "field.climb": climb}).to_csv(folder / "mavros-vfr_hud.csv", index=False)
    pd.DataFrame({"%time": ns.astype(np.int64), "field.twist.linear.x": ge,
                  "field.twist.linear.y": gn}).to_csv(folder / "mavros-global_position-raw-gps_vel.csv", index=False)
    wt = ns + wind_lag_s * 1e9   # wind topic may start later than the others
    pd.DataFrame({"%time": wt.astype(np.int64), "field.twist.linear.x": -we,
                  "field.twist.linear.y": -wn}).to_csv(folder / "mavros-wind_estimation.csv", index=False)
    pd.DataFrame({"%time": ns.astype(np.int64), "field.commanded": airspeed,
                  "field.measured": airspeed}).to_csv(folder / "mavros-nav_info-airspeed.csv", index=False)
    pd.DataFrame({"%time": [int(ns[0]) - 1], "field.mode": ["AUTO"]}).to_csv(folder / "mavros-state.csv", index=False)
    if engine_cut_s is not None:
        on = ns[t >= engine_cut_s]
        pd.DataFrame({"%time": on.astype(np.int64), "field.data": 1}).to_csv(
            folder / "failure_status-engines.csv", index=False)


def test_loader_conventions(tmp_path):
    _write_flight(tmp_path / "f", track_deg=90, wind_to_deg=270, wind=3.0)
    fl = load_flight(tmp_path / "f")
    assert np.allclose(fl.track_deg, 90) and np.allclose(fl.wind_to_deg, 270)
    assert np.allclose(fl.gs, 13.0)     # straight headwind: 16 - 3
    assert fl.fault is None and fl.autonomous.all()


def test_consistent_flight_has_no_shortfall(tmp_path):
    _write_flight(tmp_path / "f", track_deg=40, wind_to_deg=200, wind=4.0)
    g = ground_speed_check([load_flight(tmp_path / "f")])
    assert len(g) > 5
    assert np.allclose(g.shortfall_takeoff, 0, atol=1e-9)
    assert np.allclose(g.shortfall_concurrent, 0, atol=1e-9)
    # the planner's margin lowers the prediction on a headwind leg
    assert (g.shortfall_takeoff_margin < 0).all()


def test_topics_are_trimmed_to_their_common_span(tmp_path):
    _write_flight(tmp_path / "f", wind_lag_s=20)
    fl = load_flight(tmp_path / "f")
    assert fl.t[-1] == pytest.approx(120 - 20 - 0.2, abs=0.25)


def test_wind_drift_zero_for_steady_wind(tmp_path):
    _write_flight(tmp_path / "f")
    d = wind_drift([load_flight(tmp_path / "f")], lags_s=(30, 60))
    assert set(d.lag_s) == {30, 60} and np.allclose(d.p95, 0)


def test_engine_out_glide_ratio(tmp_path):
    _write_flight(tmp_path / "f", track_deg=0, wind=0.0, engine_cut_s=60, sink=2.0)
    fl = load_flight(tmp_path / "f")
    assert fl.fault == "engine" and fl.fault_t == pytest.approx(60, abs=0.2)
    e = engine_out([fl])
    assert e.glide_ratio.iloc[0] == pytest.approx(16 / 2, rel=0.02)
    # pre-fault data only in the ground-speed check
    assert ground_speed_check([fl]).t_since_start_s.max() < 60


def test_propulsion_loss_beyond_glide_range_grounds_the_aircraft(cfg):
    scn = make_scenario(cfg, seed=4, demand_scale=0.4)
    dis = replace(scn.disruptions, abort_prob=0.3, abort_engine_frac=1.0, glide_ratio=1.0)
    k = kpis(simulate(replace(scn, disruptions=dis), PriorityGreedy()))
    assert k["aircraft_lost"] > 0
    res = simulate(replace(scn, disruptions=dis), PriorityGreedy())
    lost = {(s.nest, s.drone) for s in res.sorties if s.lost}
    for s in res.sorties:     # a lost aircraft never flies again that day
        if (s.nest, s.drone) in lost:
            first_loss = min(x.takeoff for x in res.sorties if x.lost and (x.nest, x.drone) == (s.nest, s.drone))
            assert s.takeoff <= first_loss
    assert all(s.aborted for s in res.sorties if s.lost)


def test_engine_share_zero_reproduces_the_benchmark_model(cfg):
    scn = make_scenario(cfg, seed=4, demand_scale=0.4)
    a = kpis(simulate(scn, PriorityGreedy()))
    b = kpis(simulate(replace(scn, disruptions=replace(scn.disruptions, abort_engine_frac=0.0)), PriorityGreedy()))
    assert a == b and a["aircraft_lost"] == 0


def test_shifted_wind_adds_vectors():
    w = shifted_wind(Wind(5.0, 90.0), 5.0, 0.0)          # east 5 + north 5
    assert w.speed_ms == pytest.approx(5 * math.sqrt(2)) and w.to_deg == pytest.approx(45.0)
    assert shifted_wind(Wind(4.0, 270.0), 4.0, 90.0).speed_ms == pytest.approx(0.0, abs=1e-9)


def test_wind_back_only_changes_the_return_leg(cfg):
    scn = make_scenario(cfg, seed=0)
    nest, site = scn.nests[0].latlon, scn.sites[0].latlon
    calm = plan_sortie(nest, site, 2.0, Wind(0, 0), scn.spec)
    assert plan_sortie(nest, site, 2.0, Wind(0, 0), scn.spec, wind_back=Wind(0, 0)) == calm
    head = bearing_deg(*nest, *site)    # blowing toward the site = headwind home
    windy = plan_sortie(nest, site, 2.0, Wind(0, 0), scn.spec, wind_back=Wind(8, head))
    assert windy.t_out_s == calm.t_out_s and windy.t_back_s > calm.t_back_s


def test_wind_shift_quantiles_on_steady_flights(tmp_path):
    # steady wind: no change at any quantile; too short for the lag: no table
    _write_flight(tmp_path / "a", track_deg=0, wind=3.0, seconds=200)
    _write_flight(tmp_path / "b", track_deg=90, wind=6.0, wind_to_deg=0.0, seconds=400)
    q = wind_shift_quantiles([load_flight(tmp_path / "a"), load_flight(tmp_path / "b")], lag_s=90)
    assert len(q) == 21 and max(q) == pytest.approx(0.0, abs=1e-9)
    assert wind_shift_quantiles([load_flight(tmp_path / "a")], lag_s=10_000) == []


def test_wind_shift_off_reproduces_the_benchmark_model(cfg):
    scn = make_scenario(cfg, seed=4, demand_scale=0.4)
    a = kpis(simulate(scn, PriorityGreedy()))
    off = replace(scn.disruptions, wind_shift_quantiles_ms=(1.0, 2.0), wind_shift_scale=0.0)
    assert kpis(simulate(replace(scn, disruptions=off), PriorityGreedy())) == a


def test_wind_shift_costs_energy_and_strands_aircraft_when_extreme(cfg):
    scn = make_scenario(cfg, seed=4, demand_scale=0.4)
    base = kpis(simulate(scn, PriorityGreedy()))
    mild = replace(scn.disruptions, wind_shift_quantiles_ms=(0.5, 1.0, 3.0))
    k = kpis(simulate(replace(scn, disruptions=mild), PriorityGreedy()))
    assert k["energy_kwh"] > base["energy_kwh"] * 0.99 and k["aircraft_lost"] == 0
    # a 30 m/s change exceeds the 25 m/s airspeed half the time: forced landings
    wild = replace(scn.disruptions, wind_shift_quantiles_ms=(30.0, 30.0))
    res = simulate(replace(scn, disruptions=wild), PriorityGreedy())
    stranded = [s for s in res.sorties if s.lost and not s.aborted]
    assert stranded and all(res.outcome[s.req] in ("served", "late") for s in stranded)
    for s in res.sorties:     # a stranded aircraft never flies again that day
        later = [x for x in stranded if (x.nest, x.drone) == (s.nest, s.drone) and x.takeoff < s.takeoff]
        assert not later


@pytest.mark.skipif(not (RES / "alfa_summary.json").exists(), reason="run scripts/run_alfa.py")
def test_committed_alfa_summary():
    j = json.loads((RES / "alfa_summary.json").read_text())
    assert j["flights"] == 47 and j["engine_out"]["flights"] >= 20
    g = pd.read_csv(RES / "alfa_groundspeed.csv")
    assert j["groundspeed"]["windows"] == len(g)
    assert j["groundspeed"]["share_shortfall_over_2ms"] == pytest.approx((g.shortfall_takeoff > 2).mean())
