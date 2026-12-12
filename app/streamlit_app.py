"""Interactive dashboard: run a simulated operating day and compare dispatch
policies on a map, a schedule and KPIs.

    streamlit run app/streamlit_app.py
"""
from __future__ import annotations

import math
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import pydeck as pdk
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "app"))

import day_cache  # noqa: E402

from dronedispatch.energy import max_radius_km  # noqa: E402
from dronedispatch.geo import haversine_m, offset_point  # noqa: E402
from dronedispatch.metrics import kpis, sorties_frame  # noqa: E402
from dronedispatch.policies import FIFO, NearestNestPriority, PriorityGreedy, RollingCPSAT  # noqa: E402
from dronedispatch.scenario import load_config, make_scenario  # noqa: E402
from dronedispatch.simulation import simulate  # noqa: E402

st.set_page_config(page_title="Drone fleet dispatch", layout="wide")

PRIORITY_HEX = {"STAT": "#ec4647", "URGENT": "#f2a600", "ROUTINE": "#257de0"}
PRIORITY_COLORS = {k: [int(v[i:i + 2], 16) for i in (1, 3, 5)] for k, v in PRIORITY_HEX.items()}
POLICY_HEX = {"FIFO": "#257de0", "Priority": "#f47230", "Priority + nearest nest": "#6a4ce2",
              "CP-SAT rolling": "#00b894", "CP-SAT rolling+Protect1": "#f2a600"}
KIND_COLORS = {"hospital": [236, 70, 71], "clinic": [0, 138, 23], "urgent_care": [106, 76, 226], "lab": [120, 120, 120]}
# same settings as the offline benchmark, so the dashboard reproduces README numbers
POLICY_FACTORY = {
    "FIFO": lambda: FIFO(),
    "Priority": lambda: PriorityGreedy(),
    "Priority + nearest nest": lambda: NearestNestPriority(),
    "CP-SAT rolling": lambda: RollingCPSAT(time_limit_s=0.5),
    "CP-SAT rolling+Protect1": lambda: RollingCPSAT(time_limit_s=0.5, protect=1),
}
BASE_DAY = pd.Timestamp("2026-01-01")
DEFAULT_SEED = 13     # median benchmark day (scripts/make_figures.py: median_day)
DEFAULT_POLICIES = ["FIFO", "Priority", "Priority + nearest nest", "CP-SAT rolling"]


@st.cache_data(show_spinner=False)
def config() -> dict:
    return load_config(ROOT / "configs/austin_medical.yaml")


def build_scenario(seed, demand, wind, disruptions, fleet):
    scn = make_scenario(config(), seed=seed, demand_scale=demand, wind_scale=wind, disruptions=disruptions)
    return scn.with_fleet(**fleet)


@st.cache_data(show_spinner=False, max_entries=64)
def run_day(seed, demand, wind, disruptions, fleet_items, policy):
    # the default view is precomputed by scripts/precompute_dashboard.py, so
    # the page opens instantly; any other setting is simulated live
    cached = day_cache.load(seed, demand, wind, disruptions, fleet_items, policy)
    if cached is not None:
        return cached
    fleet = {k: dict(v) for k, v in fleet_items}
    scn = build_scenario(seed, demand, wind, disruptions, fleet)
    res = simulate(scn, POLICY_FACTORY[policy]())
    return kpis(res), sorties_frame(res), dict(res.outcome), res.events


def ts(minutes: float, start_hour: int) -> pd.Timestamp:
    return BASE_DAY + pd.Timedelta(hours=start_hour) + pd.Timedelta(minutes=float(minutes))


def circle(lat, lon, r_km, n=72):
    return [list(reversed(offset_point(lat, lon, r_km * 1000, b))) for b in np.linspace(0, 360, n)]


# ----------------------------------------------------------------------------- sidebar
cfg = config()
st.sidebar.title("Scenario")
seed = st.sidebar.number_input("Day (random seed)", 0, 999, DEFAULT_SEED,
                               help="Demand, weather and disruption draws. Day 13 is the median benchmark day.")
demand = st.sidebar.slider("Demand multiplier", 0.5, 1.6, 1.0, 0.1, help="1.0 = 240 requests per day")
wind = st.sidebar.slider("Mean wind multiplier", 0.0, 2.5, 1.0, 0.25)
disruptions = st.sidebar.toggle("Disruptions (storms, aborts, charger faults, forecast error)", True)

fleet = {}
with st.sidebar.expander("Fleet per nest"):
    for n in cfg["nests"]:
        st.markdown(f"**{n['name']}**")
        c1, c2, c3 = st.columns(3)
        fleet[n["id"]] = {
            "drones": c1.number_input("Drones", 1, 12, n["drones"], key=f"d{n['id']}"),
            "packs": c2.number_input("Packs", 1, 20, n["packs"], key=f"p{n['id']}"),
            "chargers": c3.number_input("Chargers", 1, 12, n["chargers"], key=f"c{n['id']}"),
        }

policies = st.sidebar.multiselect(
    "Policies to compare", list(POLICY_FACTORY), default=DEFAULT_POLICIES
)
if not policies:
    st.warning("Pick at least one policy.")
    st.stop()
focus = st.sidebar.selectbox("Policy shown on map and schedule", policies, index=len(policies) - 1)

fleet_items = tuple((k, tuple(sorted(v.items()))) for k, v in sorted(fleet.items()))
scn = build_scenario(seed, demand, wind, disruptions, fleet)

results = {}
with st.spinner("Simulating the day. Each CP-SAT policy re-plans about 100 times, which takes 1-3 minutes "
                "for a setting that is not precomputed; results are cached after the first run."):
    for p in policies:
        results[p] = run_day(seed, demand, wind, disruptions, fleet_items, p)

# ----------------------------------------------------------------------------- header
st.title("Medical drone fleet dispatch")
st.caption(
    f"{scn.name} · {len(scn.requests)} requests · "
    f"{sum(n.drones for n in scn.nests)} drones / {sum(n.packs for n in scn.nests)} packs / "
    f"{sum(n.chargers for n in scn.nests)} chargers across {len(scn.nests)} nests · "
    + (f"storm hold {scn.clock(scn.weather.holds[0][0])}-{scn.clock(scn.weather.holds[0][1])}" if scn.weather.holds else "no storm hold")
)

k, df, outcome, events = results[focus]
base = results[policies[0]][0] if focus != policies[0] else None
cols = st.columns(5)
tiles = [
    ("On-time (all)", "sla_rate", "{:.1%}"),
    ("On-time STAT", "sla_STAT", "{:.1%}"),
    ("On-time ROUTINE", "sla_ROUTINE", "{:.1%}"),
    ("p95 request-to-delivery", "p95_min", "{:.0f} min"),
    ("Drone utilization", "drone_utilization", "{:.0%}"),
]
for col, (label, key, fmt) in zip(cols, tiles):
    delta = None
    if base is not None and not (math.isnan(k[key]) or math.isnan(base[key])):
        d = k[key] - base[key]
        delta = (f"{d:+.0f} min" if key == "p95_min" else f"{d:+.1%}") + f" vs {policies[0]}"
    col.metric(label, fmt.format(k[key]), delta, delta_color="inverse" if key == "p95_min" else "normal")

tab_map, tab_sched, tab_dec, tab_cmp, tab_log, tab_exp = st.tabs(
    ["Network & flights", "Schedule", "One dispatch decision", "Policy comparison", "Ops log", "Experiments"]
)

# ----------------------------------------------------------------------------- one decision
with tab_dec:
    st.markdown("A request comes in. Which nest flies it, and when? Pick a request to see what each "
                "policy did with it, next to the nests that could have flown it.")
    pri = st.radio("Priority", ["STAT", "URGENT", "ROUTINE"], horizontal=True)
    reqs = [r for r in scn.requests if r.priority.value == pri]
    if reqs:
        r = st.selectbox(
            "Request", reqs,
            format_func=lambda q: f"#{q.id} · {scn.site(q.site_id).name} · in {scn.clock(q.release)} · due {scn.clock(q.deadline)}",
        )
        site = scn.site(r.site_id)
        st.dataframe(pd.DataFrame([{
            "nest": n.name, "distance km": round(haversine_m(*n.latlon, *site.latlon) / 1000, 1),
        } for n in scn.nests]).sort_values("distance km"), width="stretch", hide_index=True)
        rows = []
        for pol, (_, sdf, out, _) in results.items():
            mine = sdf[sdf.req == r.id] if len(sdf) else sdf
            if len(mine):
                s0 = mine.iloc[-1]
                rows.append({"policy": pol, "nest": scn.nest(s0.nest).name, "km": round(s0.distance_km, 1),
                             "waited (min)": round(s0.takeoff - r.release), "takeoff": scn.clock(s0.takeoff),
                             "delivered": "" if math.isnan(s0.deliver) else scn.clock(s0.deliver),
                             "attempts": len(mine), "outcome": out.get(r.id, "missed")})
            else:
                rows.append({"policy": pol, "nest": "not flown", "outcome": out.get(r.id, "missed")})
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
    else:
        st.info("No requests of this priority today.")


# ----------------------------------------------------------------------------- map
with tab_map:
    h0, h1 = st.slider("Takeoff window", 0, scn.horizon, (0, scn.horizon), 30,
                       format="%d min", help="Minutes after 08:00")
    st.caption(f"Showing sorties launched {scn.clock(h0)}-{scn.clock(h1)} under **{focus}**. Rings = still-air radius with a 2 kg payload.")
    nests_df = pd.DataFrame([{"name": n.name, "lat": n.lat, "lon": n.lon, "drones": n.drones} for n in scn.nests])
    sites_df = pd.DataFrame([{"name": s.name, "kind": s.kind, "lat": s.lat, "lon": s.lon,
                              "color": KIND_COLORS[s.kind], "radius": 250 + 150 * s.weight} for s in scn.sites])
    r_km = max_radius_km(scn.spec, 2.0)
    rings = pd.DataFrame([{"name": n.name, "path": circle(n.lat, n.lon, r_km)} for n in scn.nests])
    layers = [
        pdk.Layer("PathLayer", rings, get_path="path", get_color=[90, 90, 90, 90], width_min_pixels=1, get_width=2),
        pdk.Layer("ScatterplotLayer", sites_df, get_position="[lon, lat]", get_fill_color="color",
                  get_radius="radius", pickable=True, opacity=0.8),
        pdk.Layer("ScatterplotLayer", nests_df, get_position="[lon, lat]", get_fill_color=[20, 20, 20],
                  get_radius=900, pickable=True),
    ]
    if not df.empty:
        f = df[(df.takeoff >= h0) & (df.takeoff <= h1)].copy()
        nest_pos = {n.id: (n.lon, n.lat) for n in scn.nests}
        f["src"] = f.nest.map(nest_pos).apply(list)
        site_of = {r.id: scn.site(r.site_id) for r in scn.requests}
        f["dst"] = f.req.map(lambda r: [site_of[r].lon, site_of[r].lat])
        f["color"] = f.apply(lambda x: PRIORITY_COLORS[x.priority] + [60 if x.aborted else 160], axis=1)
        f["name"] = f.apply(lambda x: f"#{x.req} {x.priority} from {x.nest} at {scn.clock(x.takeoff)}", axis=1)
        layers.append(pdk.Layer("ArcLayer", f, get_source_position="src", get_target_position="dst",
                                get_source_color="color", get_target_color="color", get_width=2, pickable=True))
    st.pydeck_chart(pdk.Deck(
        layers=layers,
        initial_view_state=pdk.ViewState(latitude=30.29, longitude=-97.74, zoom=8.6, pitch=35),
        map_style=pdk.map_styles.CARTO_LIGHT,
        tooltip={"text": "{name}"},
    ))
    st.caption("Sites are synthetic. Dots: red hospital, green clinic, violet urgent care, gray lab. "
               "Arcs: red STAT, yellow URGENT, blue ROUTINE; faded arcs were aborted in flight. Hover for details.")

# ----------------------------------------------------------------------------- schedule
with tab_sched:
    if df.empty:
        st.info("No sorties flown.")
    else:
        g = df.copy()
        g["unit"] = g.nest + " drone " + (g.drone + 1).astype(str)
        g["start"] = g.takeoff.map(lambda m: ts(m, scn.start_hour))
        g["end"] = g.land.map(lambda m: ts(m, scn.start_hour))
        g["status"] = np.where(g.aborted, "ABORTED", g.priority)
        fig = px.timeline(g.sort_values("unit"), x_start="start", x_end="end", y="unit", color="status",
                          color_discrete_map={**PRIORITY_HEX, "ABORTED": "#9c9c9c"},
                          hover_data={"req": True, "distance_km": ":.1f", "landing_soc": ":.0%"})
        for a, b in scn.weather.holds:
            fig.add_vrect(x0=ts(a, scn.start_hour), x1=ts(b, scn.start_hour), fillcolor="grey", opacity=0.2,
                          annotation_text="storm hold", line_width=0)
        fig.update_layout(height=520, margin=dict(l=0, r=0, t=30, b=0), legend_title_text="")
        st.plotly_chart(fig, width="stretch")

        st.subheader("Charged packs on the shelf")
        st.caption("Packs ready to fly at each nest. Long stretches at zero are when the battery pool, not the drones, is the bottleneck.")
        grid = np.arange(0, scn.horizon + 1, 2)
        rows = []
        for n in scn.nests:
            s = df[df.nest == n.id]
            busy = np.zeros_like(grid, dtype=float)
            for t0, t1 in zip(s.takeoff, s.charge_end):
                busy += (grid >= t0) & (grid < t1)
            rows += [{"time": ts(t, scn.start_hour), "nest": n.name, "ready packs": n.packs - b} for t, b in zip(grid, busy)]
        st.plotly_chart(px.line(pd.DataFrame(rows), x="time", y="ready packs", color="nest", line_shape="hv")
                        .update_layout(height=300, margin=dict(l=0, r=0, t=10, b=0)), width="stretch")

# ----------------------------------------------------------------------------- comparison
with tab_cmp:
    kp = pd.DataFrame([results[p][0] for p in policies]).set_index("policy")
    show = kp[["sla_rate", "weighted_service", "sla_STAT", "sla_URGENT", "sla_ROUTINE", "p95_min",
               "drone_utilization", "sorties", "aborts", "reserve_breaches", "solver_calls", "solver_s_per_call"]]
    st.dataframe(show.style.format({
        "sla_rate": "{:.1%}", "weighted_service": "{:.1%}", "sla_STAT": "{:.1%}", "sla_URGENT": "{:.1%}",
        "sla_ROUTINE": "{:.1%}", "p95_min": "{:.0f}", "drone_utilization": "{:.0%}",
        "solver_s_per_call": "{:.2f} s",
    }, na_rep="-"), width="stretch")
    long = kp[["sla_STAT", "sla_URGENT", "sla_ROUTINE"]].reset_index().melt("policy", var_name="class", value_name="on-time rate")
    long["class"] = long["class"].str.replace("sla_", "")
    st.plotly_chart(px.bar(long, x="class", y="on-time rate", color="policy", barmode="group", range_y=[0, 1.05],
                           color_discrete_map=POLICY_HEX, text_auto=".0%")
                    .update_layout(height=360, margin=dict(l=0, r=0, t=10, b=0)), width="stretch")
    waits = []
    for p in policies:
        _, d, oc, _ = results[p]
        for _, s in d[~d.aborted].iterrows():
            if oc.get(s.req) == "served":
                waits.append({"policy": p, "priority": s.priority, "minutes": s.deliver - s.release})
    if waits:
        st.plotly_chart(px.box(pd.DataFrame(waits), x="priority", y="minutes", color="policy",
                               category_orders={"priority": ["STAT", "URGENT", "ROUTINE"]},
                               color_discrete_map=POLICY_HEX)
                        .update_layout(height=360, margin=dict(l=0, r=0, t=10, b=0),
                                       yaxis_title="request to delivery (min)"), width="stretch")

# ----------------------------------------------------------------------------- log
with tab_log:
    if events:
        st.dataframe(pd.DataFrame([{"time": scn.clock(t), "type": kind, "event": msg} for t, kind, msg in events]),
                     width="stretch", hide_index=True)
    else:
        st.info("A quiet day: no holds, aborts or faults.")
    missed = [r for r in scn.requests if outcome.get(r.id) != "served"]
    st.subheader(f"Requests not delivered on time ({len(missed)})")
    if missed:
        st.dataframe(pd.DataFrame([{
            "request": r.id, "released": scn.clock(r.release), "priority": r.priority.value,
            "site": scn.site(r.site_id).name, "deadline": scn.clock(r.deadline), "outcome": outcome.get(r.id),
        } for r in missed]), width="stretch", hide_index=True)

# ----------------------------------------------------------------------------- experiments
with tab_exp:
    st.markdown("Offline results from `scripts/run_benchmark.py` and `scripts/run_sensitivity.py` "
                "(same seeds for every policy and setting).")
    for name, caption in [
        ("policy_comparison.png", "Monte Carlo benchmark under disruptions (mean and 95% CI over simulated days)."),
        ("sensitivity.png", "One-at-a-time sensitivity."),
        ("clean_days.png", "The same policies on disruption-free days: what is left for any policy to win."),
    ]:
        p = ROOT / "docs/figures" / name
        if p.exists():
            st.image(str(p), caption=caption, width="stretch")
