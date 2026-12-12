"""Flight-time and battery-energy model for an out-and-back delivery sortie.

Profile of one sortie (the aircraft returns to the nest it launched from):

    VTOL climb at nest -> cruise out -> hover + winch drop -> cruise back -> VTOL landing

Energy is a power x time model per phase. It is deliberately simple (no
aerodynamic polar), but it captures the three effects that drive dispatch
decisions:

1. distance  - cruise energy grows linearly with range,
2. payload   - heavier payload raises cruise power on the outbound leg only,
3. wind      - a headwind slows the ground speed, so the aircraft spends more
               *time* (and therefore energy) in the air. For an out-and-back
               trip any wind increases total energy, because the time lost
               flying into it is larger than the time gained flying with it:
               1/(v-w) + 1/(v+w) > 2/v.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .geo import bearing_deg, haversine_m


@dataclass(frozen=True)
class AircraftSpec:
    """Generic fixed-wing VTOL delivery drone. Numbers are order-of-magnitude
    estimates for a ~20 kg class aircraft, not any vendor's real specs."""

    cruise_airspeed_ms: float = 25.0      # 90 km/h true airspeed
    battery_wh: float = 800.0             # usable pack energy at 100% SOC
    reserve_frac: float = 0.20            # must land with >= 20% of the pack left
    p_cruise_w: float = 600.0             # cruise power, empty
    p_per_kg_w: float = 60.0              # extra cruise power per kg of payload
    p_hover_w: float = 1800.0             # VTOL / hover power
    vtol_s: float = 30.0                  # duration of each VTOL phase (climb, landing)
    drop_hover_s: float = 45.0            # hover + winch drop at the customer
    max_payload_kg: float = 2.5
    turnaround_min: float = 4.0           # battery swap + payload load + preflight
    charge_power_w: float = 1000.0        # charger output (about 1.25C)
    charge_overhead_min: float = 3.0      # plug-in, balancing, thermal soak

    @property
    def usable_wh(self) -> float:
        """Energy a sortie may plan to use while protecting the reserve."""
        return self.battery_wh * (1.0 - self.reserve_frac)

    def charge_minutes(self, energy_wh: float) -> float:
        """Time to bring a pack back to full after a sortie used `energy_wh`."""
        return energy_wh / self.charge_power_w * 60.0 + self.charge_overhead_min


@dataclass(frozen=True)
class Wind:
    speed_ms: float = 0.0
    to_deg: float = 0.0  # direction the air moves TOWARD (0 = blowing north)


@dataclass(frozen=True)
class SortiePlan:
    distance_m: float
    t_out_s: float
    t_back_s: float
    energy_wh: float
    feasible: bool          # True if energy fits inside the reserve-protected budget
    landing_soc: float      # state of charge on landing, fraction of battery_wh

    @property
    def flight_s(self) -> float:
        return self.t_out_s + self.t_back_s

    def delivery_offset_min(self, spec: AircraftSpec) -> float:
        """Minutes from takeoff until the package is on the ground."""
        return (spec.vtol_s + self.t_out_s + spec.drop_hover_s) / 60.0

    def sortie_minutes(self, spec: AircraftSpec) -> float:
        """Minutes from takeoff until the aircraft is back on its pad."""
        return (2 * spec.vtol_s + spec.drop_hover_s + self.flight_s) / 60.0


def ground_speed_ms(airspeed: float, heading_deg: float, wind: Wind) -> float:
    """Ground speed along a fixed track, using the wind triangle.

    The aircraft crabs into the crosswind so it stays on track; the crosswind
    component therefore costs airspeed, and the along-track component adds to
    (tailwind) or subtracts from (headwind) what is left.
    """
    rel = math.radians(wind.to_deg - heading_deg)
    w_along = wind.speed_ms * math.cos(rel)
    w_cross = wind.speed_ms * math.sin(rel)
    if abs(w_cross) >= airspeed:
        return 0.0
    gs = math.sqrt(airspeed**2 - w_cross**2) + w_along
    return max(gs, 0.0)


def plan_sortie(
    origin: tuple[float, float],
    dest: tuple[float, float],
    payload_kg: float,
    wind: Wind,
    spec: AircraftSpec,
    wind_back: Wind | None = None,
) -> SortiePlan:
    """Time and energy for one out-and-back sortie under a steady wind, or,
    with `wind_back`, a wind that changes at the drop point."""
    dist = haversine_m(*origin, *dest)
    hdg_out = bearing_deg(*origin, *dest)
    hdg_back = (hdg_out + 180.0) % 360.0
    gs_out = ground_speed_ms(spec.cruise_airspeed_ms, hdg_out, wind)
    gs_back = ground_speed_ms(spec.cruise_airspeed_ms, hdg_back, wind if wind_back is None else wind_back)
    if gs_out <= 1.0 or gs_back <= 1.0 or payload_kg > spec.max_payload_kg:
        return SortiePlan(dist, math.inf, math.inf, math.inf, False, -math.inf)

    t_out = dist / gs_out
    t_back = dist / gs_back
    joules = (
        (spec.p_cruise_w + spec.p_per_kg_w * payload_kg) * t_out
        + spec.p_cruise_w * t_back
        + spec.p_hover_w * (2 * spec.vtol_s + spec.drop_hover_s)
    )
    wh = joules / 3600.0
    soc = 1.0 - wh / spec.battery_wh
    return SortiePlan(dist, t_out, t_back, wh, wh <= spec.usable_wh, soc)


def max_radius_km(spec: AircraftSpec, payload_kg: float = 2.0) -> float:
    """Still-air radius of action at the given payload (closed form)."""
    fixed_wh = spec.p_hover_w * (2 * spec.vtol_s + spec.drop_hover_s) / 3600.0
    per_m_wh = (2 * spec.p_cruise_w + spec.p_per_kg_w * payload_kg) / spec.cruise_airspeed_ms / 3600.0
    return (spec.usable_wh - fixed_wh) / per_m_wh / 1000.0
