"""Real-flight checks of the planning model against CMU's ALFA dataset.

ALFA: Keipour, Mousaei & Scherer, "ALFA: A Dataset for UAV Fault and Anomaly
Detection", IJRR 2021; data DOI 10.1184/R1/12707963.v1 (figshare lists
CC BY 4.0, the dataset README says CC0; we follow the stricter CC BY 4.0 and
credit the authors). 47 autonomous flight sequences of a Carbon-Z T-28
fixed-wing UAV in Pittsburgh, 2018, with engine and control-surface faults
injected mid-flight.

What it can and cannot check here:

* The battery topic is all zeros in every processed sequence, so ALFA says
  nothing about power or energy. It is used for *kinematics only*.
* Sequences are 26-233 s long, much shorter than a 10-35 min sortie.
* Faults are injected on purpose, so ALFA gives no failure *rates*.

Three checks:

1. ground_speed_check: the planner predicts ground speed from the commanded
   airspeed and a wind it knew at takeoff (energy.ground_speed_ms). How far
   is the GPS ground speed from that prediction later in the flight, and does
   the 2 m/s planning wind margin cover the shortfall?
2. wind_drift: how much the estimated wind vector changes over 30-120 s.
3. engine_out: after an engine cut, how far the aircraft glides per metre of
   height lost, i.e. whether "abort and fly back to the nest" is possible.
"""
from __future__ import annotations

import hashlib
import re
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from .energy import Wind, ground_speed_ms

URL = "https://ndownloader.figshare.com/files/24095870"   # processed.zip, 272 MB
MD5 = "792c36aef2fd1fd19a91a53e3b3dcfdf"                  # as published by figshare
TOPICS = (
    "mavros-vfr_hud", "mavros-wind_estimation", "mavros-global_position-raw-gps_vel",
    "mavros-nav_info-airspeed", "mavros-state",
    "failure_status-engines", "failure_status-aileron", "failure_status-rudder",
    "failure_status-elevator",
)
CITATION = ("Keipour, A., Mousaei, M., Scherer, S. (2021). ALFA: A Dataset for UAV Fault "
            "and Anomaly Detection. IJRR 40(2-3). Data: doi.org/10.1184/R1/12707963.v1")


def download(dest: str | Path, zip_path: str | Path | None = None) -> Path:
    """Fetch processed.zip (or use a local copy), check its MD5 and extract the
    few CSV topics used here (~60 MB) into ``dest``."""
    dest = Path(dest)
    fetched = False
    if zip_path is None:
        zip_path = dest / "processed.zip"
        if not Path(zip_path).exists():
            dest.mkdir(parents=True, exist_ok=True)
            urllib.request.urlretrieve(URL, zip_path)
            fetched = True
    h = hashlib.md5()
    with open(zip_path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    if h.hexdigest() != MD5:
        raise ValueError(f"{zip_path}: MD5 {h.hexdigest()} != published {MD5}")
    pat = re.compile(r"processed/([^/]+)/\1-(%s)\.csv$" % "|".join(map(re.escape, TOPICS)))
    with zipfile.ZipFile(zip_path) as z:
        for name in z.namelist():
            m = pat.search(name)
            if m:
                out = dest / m.group(1) / f"{m.group(2)}.csv"
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(z.read(name))
    if fetched:
        Path(zip_path).unlink()   # keep only the extracted topics
    return dest


@dataclass
class Flight:
    name: str
    t: np.ndarray            # s since start of sequence (vfr_hud clock, ~4-5 Hz)
    gs_e: np.ndarray         # GPS ground velocity, east / north (m/s)
    gs_n: np.ndarray
    wind_to_e: np.ndarray    # wind velocity (direction the air moves toward)
    wind_to_n: np.ndarray
    airspeed_cmd: np.ndarray
    altitude: np.ndarray
    climb: np.ndarray
    autonomous: np.ndarray   # GUIDED / AUTO mode
    fault: str | None        # engine / aileron / rudder / elevator / None
    fault_t: float | None    # onset time (s), first failure_status message

    @property
    def gs(self) -> np.ndarray:
        return np.hypot(self.gs_e, self.gs_n)

    @property
    def track_deg(self) -> np.ndarray:
        return np.degrees(np.arctan2(self.gs_e, self.gs_n)) % 360.0

    @property
    def wind_speed(self) -> np.ndarray:
        return np.hypot(self.wind_to_e, self.wind_to_n)

    @property
    def wind_to_deg(self) -> np.ndarray:
        return np.degrees(np.arctan2(self.wind_to_e, self.wind_to_n)) % 360.0

    def pre_fault(self) -> np.ndarray:
        return self.t < (self.fault_t if self.fault_t is not None else np.inf)


def _read(p: Path) -> pd.DataFrame | None:
    return pd.read_csv(p) if p.exists() else None


def load_flight(folder: str | Path) -> Flight:
    """One sequence from the extracted topics.

    Conventions, checked against the airspeed sensor: gps_vel x/y are east/
    north; wind_estimation x/y point to where the wind comes FROM (air
    velocity = ground velocity + that vector), so it is negated here.
    """
    folder = Path(folder)
    hud = _read(folder / "mavros-vfr_hud.csv")
    gps = _read(folder / "mavros-global_position-raw-gps_vel.csv")
    wind = _read(folder / "mavros-wind_estimation.csv")
    asp = _read(folder / "mavros-nav_info-airspeed.csv")
    st = _read(folder / "mavros-state.csv")
    # keep only the span where every interpolated topic has samples, so no
    # value is extrapolated from a topic's first or last message
    topics = (hud, gps, wind, asp)
    lo = max(int(d["%time"].iloc[0]) for d in topics)
    hi = min(int(d["%time"].iloc[-1]) for d in topics)
    hud = hud[(hud["%time"] >= lo) & (hud["%time"] <= hi)].reset_index(drop=True)
    if len(hud) < 2:
        raise ValueError(f"{folder.name}: topics do not overlap")
    t_ns = hud["%time"].to_numpy(np.int64)
    t0 = t_ns[0]

    def interp(df, col):
        return np.interp(t_ns, df["%time"].to_numpy(np.int64), df[col].to_numpy(float))

    idx = np.searchsorted(st["%time"].to_numpy(np.int64), t_ns, side="right") - 1
    modes = st["field.mode"].to_numpy()[np.clip(idx, 0, None)]
    fault, fault_t = None, None
    for kind in ("engines", "aileron", "rudder", "elevator"):
        f = _read(folder / f"failure_status-{kind}.csv")
        if f is not None and len(f):
            on = f[f["field.data"] != 0]
            if len(on):
                ft = (on["%time"].iloc[0] - t0) / 1e9
                if fault_t is None or ft < fault_t:
                    fault, fault_t = kind.rstrip("s"), ft
    return Flight(
        name=folder.name, t=(t_ns - t0) / 1e9,
        gs_e=interp(gps, "field.twist.linear.x"), gs_n=interp(gps, "field.twist.linear.y"),
        wind_to_e=-interp(wind, "field.twist.linear.x"), wind_to_n=-interp(wind, "field.twist.linear.y"),
        airspeed_cmd=interp(asp, "field.commanded"),
        altitude=hud["field.altitude"].to_numpy(float), climb=hud["field.climb"].to_numpy(float),
        autonomous=np.isin(modes, ["GUIDED", "AUTO"]) & (idx >= 0),
        fault=fault, fault_t=fault_t,
    )


def load_all(root: str | Path) -> list[Flight]:
    root = Path(root)
    return [load_flight(p) for p in sorted(root.iterdir())
            if (p / "mavros-vfr_hud.csv").exists()]


# ---------------------------------------------------------------- checks

def _windows(t: np.ndarray, mask: np.ndarray, length_s: float):
    """Consecutive non-overlapping windows of `length_s` seconds inside mask."""
    edges = np.arange(t[0], t[-1] + length_s, length_s)
    for lo, hi in zip(edges[:-1], edges[1:]):
        sel = mask & (t >= lo) & (t < hi)
        if sel.sum() >= 0.8 * length_s * (len(t) / max(t[-1] - t[0], 1e-9)):
            yield lo, sel


def ground_speed_check(flights: list[Flight], window_s: float = 10.0,
                       takeoff_wind_s: float = 10.0, min_gs: float = 8.0,
                       max_climb: float = 1.5, margin_ms: float = 2.0) -> pd.DataFrame:
    """Per 10-s window of steady, autonomous, pre-fault flight: GPS ground
    speed vs the planner's prediction from the commanded airspeed and

    * ``takeoff``: the wind estimated over the first `takeoff_wind_s` s of
      the sequence (what a planner knew when the sortie started), or
    * ``takeoff+margin``: the same wind plus the planner's 2 m/s margin, or
    * ``concurrent``: the wind estimated during the window (best case).

    shortfall = predicted - actual (> 0: the aircraft is slower than planned,
    so the leg takes longer and uses more energy than planned).
    """
    rows = []
    for fl in flights:
        steady = (fl.autonomous & fl.pre_fault() & (fl.gs > min_gs)
                  & (np.abs(fl.climb) < max_climb))
        first = steady & (fl.t < fl.t[steady][0] + takeoff_wind_s) if steady.any() else steady
        if first.sum() < 3:
            continue
        we, wn = fl.wind_to_e[first].mean(), fl.wind_to_n[first].mean()
        w0 = Wind(float(np.hypot(we, wn)), float(np.degrees(np.arctan2(we, wn)) % 360))
        w0m = Wind(w0.speed_ms + margin_ms, w0.to_deg)
        t_start = fl.t[first][0]
        for lo, sel in _windows(fl.t, steady, window_s):
            # mean track from the mean ground velocity of the window
            ge, gn = fl.gs_e[sel].mean(), fl.gs_n[sel].mean()
            trk = float(np.degrees(np.arctan2(ge, gn)) % 360)
            actual = float(fl.gs[sel].mean())
            va = float(fl.airspeed_cmd[sel].mean())
            ce, cn = fl.wind_to_e[sel].mean(), fl.wind_to_n[sel].mean()
            wc = Wind(float(np.hypot(ce, cn)), float(np.degrees(np.arctan2(ce, cn)) % 360))
            rows.append(dict(
                flight=fl.name, t_since_start_s=lo - t_start, airspeed_cmd=va, actual_gs=actual,
                pred_takeoff=ground_speed_ms(va, trk, w0),
                pred_takeoff_margin=ground_speed_ms(va, trk, w0m),
                pred_concurrent=ground_speed_ms(va, trk, wc),
                wind_takeoff=w0.speed_ms, wind_now=wc.speed_ms,
            ))
    df = pd.DataFrame(rows)
    for k in ("takeoff", "takeoff_margin", "concurrent"):
        df[f"shortfall_{k}"] = df[f"pred_{k}"] - df["actual_gs"]
    return df


def wind_drift(flights: list[Flight], lags_s=(30, 60, 90, 120)) -> pd.DataFrame:
    """Magnitude of the change of the wind vector over a lag, all pairs of
    samples in autonomous, pre-fault flight, one row per (flight, lag) with
    quantiles over that flight."""
    rows = []
    for fl in flights:
        m = fl.autonomous & fl.pre_fault()
        t, e, n = fl.t[m], fl.wind_to_e[m], fl.wind_to_n[m]
        if len(t) < 10:
            continue
        for lag in lags_s:
            if t[-1] - t[0] < lag:
                continue
            j = np.searchsorted(t, t + lag)
            ok = j < len(t)
            if not ok.any():
                continue
            d = np.hypot(e[j[ok]] - e[ok], n[j[ok]] - n[ok])
            rows.append(dict(flight=fl.name, lag_s=lag, n=int(ok.sum()),
                             p50=float(np.median(d)), p95=float(np.percentile(d, 95)),
                             max=float(d.max())))
    return pd.DataFrame(rows)


def wind_shift_quantiles(flights: list[Flight], lag_s: float = 90, n: int = 21) -> list[float]:
    """Quantile function of the wind-vector change over `lag_s`, as a mixture
    that weights every flight equally (a long flight does not dominate).
    Probabilities 0, 1/(n-1), ..., 1; the top point is the 99th percentile,
    not the maximum, so one sensor spike does not set the tail. Used by the
    simulator's opt-in in-flight wind change (Disruptions.wind_shift_*)."""
    per = []
    for fl in flights:
        m = fl.autonomous & fl.pre_fault()
        t, e, nn = fl.t[m], fl.wind_to_e[m], fl.wind_to_n[m]
        if len(t) < 10 or t[-1] - t[0] < lag_s:
            continue
        j = np.searchsorted(t, t + lag_s)
        ok = j < len(t)
        if ok.any():
            per.append(np.hypot(e[j[ok]] - e[ok], nn[j[ok]] - nn[ok]))
    if not per:
        return []
    x = np.concatenate(per)
    w = np.concatenate([np.full(len(d), 1.0 / len(d)) for d in per])
    o = np.argsort(x)
    x, c = x[o], np.cumsum(w[o]) / w.sum()
    probs = np.linspace(0, 1, n)
    probs[-1] = 0.99
    return [float(x[min(int(np.searchsorted(c, q)), len(x) - 1)]) for q in probs]


def engine_out(flights: list[Flight], min_drop_m: float = 10.0) -> pd.DataFrame:
    """Glide after the engine is cut: ground distance flown per metre of height
    lost, from the onset to the lowest altitude recorded in the sequence."""
    rows = []
    for fl in flights:
        if fl.fault != "engine":
            continue
        a = fl.t >= fl.fault_t
        if a.sum() < 5:
            continue
        t, alt, gs = fl.t[a], fl.altitude[a], fl.gs[a]
        k = int(np.argmin(alt))
        drop = alt[0] - alt[k]
        if drop < min_drop_m or k == 0:
            continue
        dist = float(np.trapezoid(gs[: k + 1], t[: k + 1]))
        rows.append(dict(flight=fl.name, alt_at_cut_m=float(alt[0]), height_lost_m=float(drop),
                         ground_dist_m=dist, glide_ratio=dist / drop,
                         sink_ms=drop / (t[k] - t[0]), duration_s=float(t[k] - t[0])))
    return pd.DataFrame(rows)
