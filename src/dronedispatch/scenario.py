"""Scenario model: nests, delivery sites, a day of demand and a day of weather.

All times are integer-friendly *minutes since the start of operations*
(minute 0 = 08:00 local in the default config).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from enum import Enum
from pathlib import Path

import numpy as np
import yaml

from .energy import AircraftSpec, Wind
from .geo import haversine_m, offset_point


class Priority(str, Enum):
    STAT = "STAT"        # e.g. blood products for an active transfusion
    URGENT = "URGENT"    # e.g. antivenom, specialty meds for a scheduled case
    ROUTINE = "ROUTINE"  # e.g. lab samples, restock


@dataclass(frozen=True)
class PriorityClass:
    sla_min: int        # delivery deadline, minutes after the request is released
    weight: int         # relative value of serving one request
    payload_kg: tuple[float, float]


DEFAULT_CLASSES: dict[Priority, PriorityClass] = {
    Priority.STAT: PriorityClass(sla_min=30, weight=10, payload_kg=(1.2, 2.2)),
    Priority.URGENT: PriorityClass(sla_min=60, weight=4, payload_kg=(0.5, 1.5)),
    Priority.ROUTINE: PriorityClass(sla_min=180, weight=1, payload_kg=(0.3, 2.0)),
}


@dataclass(frozen=True)
class Nest:
    id: str
    name: str
    lat: float
    lon: float
    drones: int
    packs: int
    chargers: int

    @property
    def latlon(self) -> tuple[float, float]:
        return (self.lat, self.lon)


@dataclass(frozen=True)
class Site:
    id: str
    name: str
    kind: str
    lat: float
    lon: float
    weight: float

    @property
    def latlon(self) -> tuple[float, float]:
        return (self.lat, self.lon)


@dataclass(frozen=True)
class Request:
    id: int
    site_id: str
    release: int
    priority: Priority
    payload_kg: float
    deadline: int
    weight: int


@dataclass(frozen=True)
class WeatherDay:
    forecast: tuple[Wind, ...]           # one per operating hour
    actual: tuple[Wind, ...]             # one per operating hour
    holds: tuple[tuple[int, int], ...]   # (start, end) minutes with no takeoffs

    def _hour(self, t: float) -> int:
        return int(min(max(t // 60, 0), len(self.forecast) - 1))

    def forecast_at(self, t: float) -> Wind:
        return self.forecast[self._hour(t)]

    def actual_at(self, t: float) -> Wind:
        return self.actual[self._hour(t)]

    def on_hold(self, t: float) -> bool:
        return any(a <= t < b for a, b in self.holds)


@dataclass(frozen=True)
class Disruptions:
    abort_prob: float = 0.0           # per sortie: aircraft returns before delivering
    abort_repair_min: tuple[int, int] = (60, 120)   # inspection downtime after an abort
    charger_fault_prob: float = 0.0   # per nest per day: one charger offline
    charger_fault_min: tuple[int, int] = (90, 240)
    # Share of aborts that are a propulsion loss (engine/motor out). Such an
    # aircraft cannot fly home: it glides down where the fault happened and is
    # lost for the rest of the day with its pack, unless the nest is within
    # glide range. 0 keeps every abort a "fly back and inspect" event (the
    # benchmark's assumption). Glide ratio from CMU ALFA engine-out flights
    # (median 7.4 over 23 flights, scripts/run_alfa.py).
    abort_engine_frac: float = 0.0
    glide_ratio: float = 7.4
    cruise_agl_m: float = 120.0
    glide_sink_ms: float = 1.9
    # In-flight wind change (opt-in). The benchmark flies the whole sortie in
    # the wind of its takeoff hour. With a quantile table here, the wind
    # changes at the drop point by a vector of random direction whose size is
    # drawn from it (x wind_shift_scale); the return leg flies in the new wind.
    # Table: CMU ALFA, change over 90 s (results/alfa_summary.json). Empty = off.
    wind_shift_quantiles_ms: tuple[float, ...] = ()
    wind_shift_scale: float = 1.0

    @property
    def glide_range_km(self) -> float:
        return self.glide_ratio * self.cruise_agl_m / 1000.0

    def wind_shift_ms(self, u: float) -> float:
        """Size of the in-flight wind change for a uniform draw u (0 if off)."""
        q = self.wind_shift_quantiles_ms
        if not q or self.wind_shift_scale == 0:
            return 0.0
        return float(np.interp(u, np.linspace(0, 1, len(q)), q)) * self.wind_shift_scale


@dataclass(frozen=True)
class Scenario:
    name: str
    horizon: int
    start_hour: int
    spec: AircraftSpec
    classes: dict[Priority, PriorityClass]
    nests: tuple[Nest, ...]
    sites: tuple[Site, ...]
    requests: tuple[Request, ...]
    weather: WeatherDay
    disruptions: Disruptions
    wind_margin_ms: float = 2.0       # planning buffer added to the forecast wind speed
    charger_faults: tuple[tuple[str, int, int], ...] = field(default=())  # (nest, start, end)
    seed: int = 0

    def site(self, site_id: str) -> Site:
        return self._site_index[site_id]

    @property
    def _site_index(self) -> dict[str, Site]:
        return {s.id: s for s in self.sites}

    def nest(self, nest_id: str) -> Nest:
        return next(n for n in self.nests if n.id == nest_id)

    def clock(self, t: float) -> str:
        m = int(round(t)) + self.start_hour * 60
        return f"{m // 60:02d}:{m % 60:02d}"

    def with_fleet(self, **per_nest: dict) -> "Scenario":
        """Return a copy with some nest resources changed, e.g.
        with_fleet(C1={"drones": 6})."""
        nests = tuple(replace(n, **per_nest.get(n.id, {})) for n in self.nests)
        return replace(self, nests=nests)


# --------------------------------------------------------------------------
# Generation
# --------------------------------------------------------------------------

def load_config(path: str | Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _gen_sites(cfg: dict, nests: tuple[Nest, ...]) -> tuple[Site, ...]:
    """Deterministic synthetic delivery sites around a metro center.

    Radius is drawn so that most sites sit in the urban core while a tail
    reaches rural hospitals near the edge of the fleet's range; those tail
    sites can only be served by one nest, which is what makes multi-nest
    assignment non-trivial. Every site is kept within `coverage_km` of at
    least one nest, i.e. the network is designed to cover its customers.
    """
    sc = cfg["sites"]
    rng = np.random.default_rng(sc["seed"])
    lat0, lon0 = sc["center"]
    kinds = sc["kinds"]
    names, probs = zip(*[(k, v["share"]) for k, v in kinds.items()])
    probs = np.array(probs) / np.sum(probs)
    sites = []
    for i in range(sc["count"]):
        kind = names[rng.choice(len(names), p=probs)]
        r_km = sc["core_radius_km"] * math.sqrt(rng.random())
        if rng.random() < sc["rural_share"]:
            r_km = rng.uniform(sc["core_radius_km"], sc["max_radius_km"])
        lat, lon = offset_point(lat0, lon0, r_km * 1000.0, rng.uniform(0, 360))
        while min(haversine_m(lat, lon, n.lat, n.lon) for n in nests) > sc["coverage_km"] * 1000.0:
            r_km = max(r_km * 0.9, 1.0)
            lat, lon = offset_point(lat0, lon0, r_km * 1000.0, rng.uniform(0, 360))
        sites.append(Site(
            id=f"S{i + 1:02d}",
            name=f"{kinds[kind]['label']} {i + 1:02d}",
            kind=kind,
            lat=round(lat, 5),
            lon=round(lon, 5),
            weight=float(kinds[kind]["demand_weight"]),
        ))
    return tuple(sites)


MAX_DEMAND_SCALE = 2.0


def _gen_requests(cfg: dict, sites: tuple[Site, ...], classes, rng, demand_scale: float) -> tuple[Request, ...]:
    """Non-homogeneous Poisson arrivals: one Poisson count per hour following
    the hourly profile, arrival times uniform inside the hour.

    Demand levels are nested by thinning: candidates are drawn once at
    MAX_DEMAND_SCALE times the base rate and each is kept with probability
    demand_scale / MAX_DEMAND_SCALE (a thinned Poisson process is Poisson).
    The same seed at 1.0x and 1.4x therefore shares every 1.0x request and
    adds new ones on top, so a demand sweep compares like with like."""
    if not 0 < demand_scale <= MAX_DEMAND_SCALE:
        raise ValueError(f"demand_scale must be in (0, {MAX_DEMAND_SCALE}]")
    dcfg = cfg["demand"]
    profile = np.asarray(dcfg["hourly_profile"], dtype=float)
    profile = profile / profile.sum()
    lam = dcfg["requests_per_day"] * MAX_DEMAND_SCALE * profile
    keep = demand_scale / MAX_DEMAND_SCALE
    site_w = np.array([s.weight for s in sites])
    site_p = site_w / site_w.sum()

    reqs: list[tuple[float, Site, Priority, float]] = []
    for h, lam_h in enumerate(lam):
        for _ in range(rng.poisson(lam_h)):
            t = 60.0 * h + rng.random() * 60.0
            site = sites[rng.choice(len(sites), p=site_p)]
            mix = dcfg["priority_mix"][site.kind]
            pr_names = list(mix.keys())
            pr_p = np.array(list(mix.values()), dtype=float)
            pr = Priority(pr_names[rng.choice(len(pr_names), p=pr_p / pr_p.sum())])
            lo, hi = classes[pr].payload_kg
            kg = round(rng.uniform(lo, hi), 2)
            if rng.random() < keep:          # drawn for every candidate, kept or not
                reqs.append((t, site, pr, kg))

    reqs.sort(key=lambda x: x[0])
    out = []
    for i, (t, site, pr, kg) in enumerate(reqs):
        rel = int(math.floor(t))
        c = classes[pr]
        out.append(Request(i, site.id, rel, pr, kg, rel + c.sla_min, c.weight))
    return tuple(out)


def _gen_weather(cfg: dict, hours: int, rng, wind_scale: float) -> WeatherDay:
    """Hourly wind as an AR(1) process around a daily mean drawn from a
    Weibull distribution (the standard model for surface wind speed).
    The 'actual' wind adds forecast error on top of the forecast. Afternoon
    convective storms create no-fly holds."""
    w = cfg["weather"]
    k = 2.0
    scale = w["mean_wind_ms"] * wind_scale / math.gamma(1 + 1 / k)
    day_mean = scale * rng.weibull(k)
    speeds, dirs = [], []
    s, d = day_mean, w["prevailing_to_deg"] + rng.normal(0, 25)
    for _ in range(hours):
        s = max(0.0, day_mean + w["ar_phi"] * (s - day_mean) + rng.normal(0, w["hourly_sd_ms"]))
        d = (d + rng.normal(0, 10)) % 360
        speeds.append(s)
        dirs.append(d)
    forecast = tuple(Wind(round(sp, 2), round(dg, 1)) for sp, dg in zip(speeds, dirs))
    actual = tuple(
        Wind(round(max(0.0, f.speed_ms + rng.normal(0, w["forecast_error_sd_ms"])), 2),
             round((f.to_deg + rng.normal(0, 15)) % 360, 1))
        for f in forecast
    )
    holds = []
    if rng.random() < w["storm_prob"]:
        start = int(rng.uniform(*w["storm_window_min"]))
        dur = int(rng.uniform(*w["storm_duration_min"]))
        holds.append((start, start + dur))
    return WeatherDay(forecast, actual, tuple(holds))


def make_scenario(
    cfg: dict,
    seed: int = 0,
    demand_scale: float = 1.0,
    wind_scale: float = 1.0,
    disruptions: bool = True,
) -> Scenario:
    """Build one simulated operating day. `seed` controls demand, weather and
    disruption draws; the network (nests, sites) is fixed by the config.

    Demand, weather and charger faults each draw from their own stream
    (spawned from `seed`), so changing one, e.g. the demand level, leaves
    the others exactly as they were: sensitivity sweeps stay paired."""
    demand_rng, weather_rng, fault_rng = (np.random.default_rng(s) for s in np.random.SeedSequence(seed).spawn(3))
    spec = AircraftSpec(**cfg.get("aircraft", {}))
    classes = dict(DEFAULT_CLASSES)
    for name, over in cfg.get("priority_classes", {}).items():
        base = classes[Priority(name)]
        classes[Priority(name)] = replace(base, **{k: tuple(v) if isinstance(v, list) else v for k, v in over.items()})
    nests = tuple(Nest(**n) for n in cfg["nests"])
    sites = _gen_sites(cfg, nests)
    start_h, end_h = cfg["horizon"]["start_hour"], cfg["horizon"]["end_hour"]
    hours = end_h - start_h
    requests = _gen_requests(cfg, sites, classes, demand_rng, demand_scale)
    weather = _gen_weather(cfg, hours, weather_rng, wind_scale)

    dcfg = cfg.get("disruptions", {})
    dis = Disruptions(
        abort_prob=dcfg.get("abort_prob", 0.0),
        abort_repair_min=tuple(dcfg.get("abort_repair_min", (60, 120))),
        charger_fault_prob=dcfg.get("charger_fault_prob", 0.0),
        charger_fault_min=tuple(dcfg.get("charger_fault_min", (90, 240))),
        abort_engine_frac=dcfg.get("abort_engine_frac", 0.0),
        glide_ratio=dcfg.get("glide_ratio", 7.4),
        cruise_agl_m=dcfg.get("cruise_agl_m", 120.0),
        glide_sink_ms=dcfg.get("glide_sink_ms", 1.9),
        wind_shift_quantiles_ms=tuple(dcfg.get("wind_shift_quantiles_ms", ())),
        wind_shift_scale=dcfg.get("wind_shift_scale", 1.0),
    ) if disruptions else Disruptions()
    if not disruptions:
        weather = WeatherDay(weather.forecast, weather.forecast, ())

    faults = []
    for n in nests:
        if fault_rng.random() < dis.charger_fault_prob:
            st = int(fault_rng.uniform(0, hours * 60 - 60))
            faults.append((n.id, st, st + int(fault_rng.uniform(*dis.charger_fault_min))))

    return Scenario(
        name=cfg.get("name", "scenario"),
        horizon=hours * 60,
        start_hour=start_h,
        spec=spec,
        classes=classes,
        nests=nests,
        sites=sites,
        requests=requests,
        weather=weather,
        disruptions=dis,
        wind_margin_ms=cfg.get("planning", {}).get("wind_margin_ms", 2.0),
        charger_faults=tuple(faults),
        seed=seed,
    )
