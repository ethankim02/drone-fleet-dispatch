import math

import pytest

from dronedispatch.energy import AircraftSpec, Wind, ground_speed_ms, max_radius_km, plan_sortie
from dronedispatch.geo import bearing_deg, haversine_m, offset_point

SPEC = AircraftSpec()
NEST = (30.2747, -97.7404)


def test_haversine_known_distance():
    # Austin downtown -> Round Rock is about 27 km
    d = haversine_m(30.2747, -97.7404, 30.5083, -97.6789) / 1000
    assert 25 < d < 28


def test_offset_point_roundtrip():
    lat, lon = offset_point(*NEST, 20_000, 135)
    assert haversine_m(*NEST, lat, lon) == pytest.approx(20_000, rel=1e-6)
    assert bearing_deg(*NEST, lat, lon) == pytest.approx(135, abs=0.1)


def test_ground_speed_head_and_tail_wind():
    w = Wind(5, 0)  # air moving north
    assert ground_speed_ms(25, 0, w) == pytest.approx(30)     # flying north: tailwind
    assert ground_speed_ms(25, 180, w) == pytest.approx(20)   # flying south: headwind
    assert ground_speed_ms(25, 90, w) == pytest.approx(math.sqrt(25**2 - 25))  # pure crosswind


@pytest.mark.parametrize("to_deg", [0, 45, 90, 200, 310])
def test_any_wind_costs_energy_on_a_round_trip(to_deg):
    dest = offset_point(*NEST, 15_000, 60)
    calm = plan_sortie(NEST, dest, 1.0, Wind(0, 0), SPEC)
    windy = plan_sortie(NEST, dest, 1.0, Wind(8, to_deg), SPEC)
    assert windy.flight_s > calm.flight_s
    assert windy.energy_wh > calm.energy_wh


def test_payload_and_distance_increase_energy():
    near = offset_point(*NEST, 10_000, 0)
    far = offset_point(*NEST, 20_000, 0)
    assert plan_sortie(NEST, far, 1, Wind(), SPEC).energy_wh > plan_sortie(NEST, near, 1, Wind(), SPEC).energy_wh
    assert plan_sortie(NEST, near, 2, Wind(), SPEC).energy_wh > plan_sortie(NEST, near, 0.5, Wind(), SPEC).energy_wh


def test_max_radius_matches_feasibility_boundary():
    r = max_radius_km(SPEC, payload_kg=2.0)
    inside = offset_point(*NEST, (r - 0.5) * 1000, 90)
    outside = offset_point(*NEST, (r + 0.5) * 1000, 90)
    assert plan_sortie(NEST, inside, 2.0, Wind(), SPEC).feasible
    assert not plan_sortie(NEST, outside, 2.0, Wind(), SPEC).feasible


def test_overweight_payload_is_infeasible():
    dest = offset_point(*NEST, 5_000, 0)
    assert not plan_sortie(NEST, dest, SPEC.max_payload_kg + 0.1, Wind(), SPEC).feasible
