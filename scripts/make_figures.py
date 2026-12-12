"""Render the README figures from results/*.csv (and one simulated day).

    python scripts/make_figures.py               # every figure
    python scripts/make_figures.py disruptions   # only the opt-in disruption sweeps
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from dronedispatch.energy import max_radius_km  # noqa: E402
from dronedispatch.experiments import mean_ci, paired_diff  # noqa: E402
from dronedispatch.geo import haversine_m, offset_point  # noqa: E402
from dronedispatch.policies import NearestNestPriority, PriorityGreedy, RollingCPSAT  # noqa: E402
from dronedispatch.scenario import load_config, make_scenario  # noqa: E402
from dronedispatch.simulation import simulate  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FIG = ROOT / "docs/figures"
RES = ROOT / "results"
TEXT, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
PRIORITY_HEX = {"STAT": "#ec4647", "URGENT": "#f2a600", "ROUTINE": "#257de0"}
POLICY_ORDER = ["FIFO", "Priority", "Priority + nearest nest", "CP-SAT rolling",
                "CP-SAT rolling, sees 30 min ahead", "CP-SAT rolling, sees 60 min ahead"]
# categorical slots in this order pass the dataviz palette check (adjacent CVD and normal-vision separation)
POLICY_HEX = dict(zip(POLICY_ORDER, ["#257de0", "#f47230", "#6a4ce2", "#00b894", "#f2a600", "#ee7fac"]))
POLICY_LABEL = {"Priority + nearest nest": "Priority +\nnearest nest", "CP-SAT rolling": "CP-SAT rolling",
                "CP-SAT rolling, sees 30 min ahead": "CP-SAT, demand\nknown 30 min early",
                "CP-SAT rolling, sees 60 min ahead": "CP-SAT, demand\nknown 60 min early"}

plt.rcParams.update({
    "font.size": 10, "axes.edgecolor": MUTED, "axes.labelcolor": TEXT, "xtick.color": MUTED,
    "ytick.color": MUTED, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
    "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True, "legend.frameon": False,
    "figure.dpi": 150, "savefig.bbox": "tight",
})


def _bars(ax, df, metrics, labels, policies):
    n = len(policies)
    width = 0.8 / n
    x = np.arange(len(metrics))
    for i, p in enumerate(policies):
        sub = df[df.policy == p]
        stats = [mean_ci(sub[m]) for m in metrics]
        mu = [s[0] for s in stats]
        ci = [0 if np.isnan(s[1]) else s[1] for s in stats]
        # a share cannot exceed 100%: clip the interval there
        err = [[c for c in ci], [min(c, 1 - m) for c, m in zip(ci, mu)]]
        pos = x - 0.4 + width * (i + 0.5)
        ax.bar(pos, mu, width * 0.9, color=POLICY_HEX[p], label=POLICY_LABEL.get(p, p), edgecolor="white", linewidth=1)
        ax.errorbar(pos, mu, yerr=err, fmt="none", ecolor=TEXT, elinewidth=1, capsize=2)
    ax.set_xticks(x, labels)
    ax.set_ylim(0, 1.08)
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))


def policy_comparison():
    df = pd.read_csv(RES / "benchmark.csv")
    # protection-level variants are compared in a README table instead
    pols = [p for p in POLICY_ORDER if p in set(df.policy)]
    assert not any("Protect" in p for p in pols)
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.2), gridspec_kw={"width_ratios": [3, 1.2]})
    _bars(axes[0], df, ["sla_STAT", "sla_URGENT", "sla_ROUTINE", "sla_rate"],
          ["STAT (30 min)", "URGENT (60 min)", "ROUTINE (180 min)", "All requests"], pols)
    axes[0].set_ylabel("Delivered within SLA")
    axes[0].set_title(f"On-time delivery by priority ({df.seed.nunique()} simulated days, 95% CI)", loc="left", color=TEXT)
    axes[0].legend(ncol=len(pols), loc="upper center", bbox_to_anchor=(0.5, -0.1), fontsize=9)

    ax = axes[1]
    for i, p in enumerate(pols):
        mu, ci = mean_ci(df[df.policy == p].weighted_service)
        ax.errorbar(mu, i, xerr=ci, fmt="o", color=POLICY_HEX[p], ecolor=POLICY_HEX[p], markersize=8,
                    elinewidth=2, capsize=3)
        ax.text(mu, i - 0.28, f"{mu:.1%}", ha="center", va="bottom", color=TEXT, fontsize=9)
    ax.set_yticks(range(len(pols)), [POLICY_LABEL.get(p, p) for p in pols], fontsize=9)
    ax.set_ylim(len(pols) - 0.5, -0.8)
    ax.set_xlim(0.6, 1.0)
    ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0, decimals=0))
    ax.set_title("Priority-weighted service\n(dot = mean, line = 95% CI)", loc="left", color=TEXT, fontsize=10)
    ax.grid(axis="y", visible=False)
    fig.savefig(FIG / "policy_comparison.png")
    plt.close(fig)


BASE_VALUE = {"drones per nest (+/-)": 0, "battery packs per nest (+/-)": 0, "chargers per nest (+/-)": 0,
              "demand multiplier": 1.0, "battery reserve fraction": 0.20, "mean wind multiplier": 1.0}


def sensitivity():
    """Mean over the same days at every point. Day-to-day spread (about
    +/-4 pts) is far wider than most effects, so no per-point band is drawn:
    effects are judged as paired differences on matched days (README table)."""
    df = pd.read_csv(RES / "sensitivity.csv")
    params = list(dict.fromkeys(df.param))
    fig, axes = plt.subplots(2, 3, figsize=(12, 6.5), sharey=True)
    for ax, prm in zip(axes.flat, params):
        sub = df[df.param == prm]
        ax.axvline(BASE_VALUE[prm], color=MUTED, linewidth=1, linestyle=":", zorder=0)
        for p in [q for q in POLICY_ORDER if q in set(sub.policy)]:
            mu = sub[sub.policy == p].groupby("value")["weighted_service"].mean()
            ax.plot(mu.index, mu.values, marker="o", markersize=6, linewidth=2, color=POLICY_HEX[p],
                    label=POLICY_LABEL.get(p, p).replace("\n", " "))
        vals = sorted(set(sub.value))
        ax.set_xticks(vals, [f"{v:+g}" if "per nest" in prm and v else f"{v:g}" for v in vals])
        ax.set_title(prm, loc="left", color=TEXT, fontsize=10)
        ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0, decimals=0))
    for ax in axes[:, 0]:
        ax.set_ylabel("Priority-weighted service")
    axes.flat[0].legend(loc="lower right", fontsize=9)
    n = df.seed.nunique()
    fig.suptitle(f"Sensitivity: one parameter at a time, the rest at the base case (dotted line); mean of the same {n} days",
                 x=0.01, ha="left", color=TEXT)
    fig.tight_layout()
    fig.savefig(FIG / "sensitivity.png")
    plt.close(fig)


def clean_days():
    """Clean days: the policies, and what a perfect short-term demand forecast adds."""
    df = pd.read_csv(RES / "clean_days.csv")
    pols = [p for p in POLICY_ORDER if p in set(df.policy)]
    fig, ax = plt.subplots(figsize=(10, 3.8))
    _bars(ax, df, ["sla_STAT", "sla_ROUTINE", "sla_rate", "weighted_service"],
          ["STAT on time", "ROUTINE on time", "All on time", "Weighted service"], pols)
    ax.set_title(f"Disruption-free days ({df.seed.nunique()} seeds, every policy plans with the true wind)",
                 loc="left", color=TEXT, fontsize=10)
    ax.legend(ncol=len(pols), loc="upper center", bbox_to_anchor=(0.5, -0.1), fontsize=8)
    fig.savefig(FIG / "clean_days.png")
    plt.close(fig)


def network_map(cfg):
    scn = make_scenario(cfg, seed=0)
    fig, ax = plt.subplots(figsize=(8, 6.5))
    r = max_radius_km(scn.spec, 2.0)
    kinds = {"hospital": ("#ec4647", "Hospital"), "clinic": ("#008a17", "Clinic"),
             "urgent_care": ("#6a4ce2", "Urgent care"), "lab": ("#666666", "Lab")}
    for n in scn.nests:
        ring = np.array([offset_point(n.lat, n.lon, r * 1000, b) for b in np.linspace(0, 360, 120)])
        ax.plot(ring[:, 1], ring[:, 0], color=MUTED, linewidth=1, linestyle="--")
        ax.scatter(n.lon, n.lat, marker="s", s=90, color=TEXT, zorder=3)
        # labels sit east of the service area with a leader line, so they never cover a site
        ax.annotate(f"{n.name}\n{n.drones} drones · {n.packs} packs · {n.chargers} chargers", (n.lon, n.lat),
                    xytext=(-97.28, n.lat), textcoords="data", fontsize=8, color=TEXT, va="center",
                    arrowprops=dict(arrowstyle="-", color=MUTED, linewidth=0.8, shrinkA=0, shrinkB=5))
    for k, (c, lab) in kinds.items():
        s = [x for x in scn.sites if x.kind == k]
        ax.scatter([x.lon for x in s], [x.lat for x in s], s=[25 + 15 * x.weight for x in s], color=c, label=lab,
                   edgecolor="white", linewidth=0.8, zorder=2)
    ax.set_aspect(1 / np.cos(np.radians(30.3)))
    ax.set_xlim(right=-96.75)
    ax.set_xlabel("longitude")
    ax.set_ylabel("latitude")
    ax.legend(loc="lower right", fontsize=8)
    ax.set_title(f"Network: 3 nests, {len(scn.sites)} synthetic delivery sites, {r:.0f} km still-air radius (dashed)",
                 loc="left", color=TEXT, fontsize=10)
    fig.savefig(FIG / "network_map.png")
    plt.close(fig)


def median_day() -> int:
    """The benchmark day whose CP-SAT vs Priority on-time gain is closest to
    the median gain, so the hero figure shows a typical day, not a lucky one."""
    df = pd.read_csv(RES / "benchmark.csv")
    a = df[df.policy == "CP-SAT rolling"].set_index("seed").sla_rate
    b = df[df.policy == "Priority"].set_index("seed").sla_rate
    d = a - b
    return int((d - d.median()).abs().idxmin())


def schedule_example(cfg, seed=None):
    """One typical day under the Priority rule, the nearest-nest rule and the optimizer."""
    seed = median_day() if seed is None else seed
    scn = make_scenario(cfg, seed=seed)
    fig, axes = plt.subplots(3, 1, figsize=(12, 9.5), sharex=True)
    town = {n.id: n.name.split("(")[-1].rstrip(")") for n in scn.nests}
    nearest = {st.id: min(scn.nests, key=lambda n: haversine_m(*n.latlon, *st.latlon)).id for st in scn.sites}
    site_of = {r.id: r.site_id for r in scn.requests}
    for ax, pol in zip(axes, [PriorityGreedy(), NearestNestPriority(), RollingCPSAT(time_limit_s=0.5)]):
        res = simulate(scn, pol)
        units = [(n.id, i) for n in scn.nests for i in range(n.drones)]
        idx = {u: k for k, u in enumerate(units)}
        for s in res.sorties:
            y = idx[(s.nest, s.drone)]
            color = "#9c9c9c" if s.aborted else PRIORITY_HEX[s.priority]
            far = s.nest != nearest[site_of[s.req]]
            ax.barh(y, s.land - s.takeoff, left=s.takeoff, height=0.7, color=color, edgecolor="white", linewidth=0.6,
                    hatch="////" if far else None)
        for a, b in scn.weather.holds:
            ax.axvspan(a, b, color=GRID, zorder=0)
            ax.text((a + b) / 2, len(units) - 0.4, "storm hold", ha="center", fontsize=8, color=MUTED)
        missed = sum(1 for r in scn.requests if res.outcome.get(r.id) != "served")
        stat_miss = sum(1 for r in scn.requests if r.priority.value == "STAT" and res.outcome.get(r.id) != "served")
        ax.set_yticks(range(len(units)), [f"{town[n]} #{i + 1}" for n, i in units], fontsize=7)
        n_far = sum(s.nest != nearest[site_of[s.req]] for s in res.sorties)
        ax.set_title(f"{res.policy}: {missed} of {len(scn.requests)} requests late or missed ({stat_miss} STAT); "
                     f"{n_far} of {len(res.sorties)} sorties from a farther nest (hatched)",
                     loc="left", color=TEXT, fontsize=10)
        ax.grid(axis="y", visible=False)
    ticks = np.arange(0, scn.horizon + 1, 120)
    axes[-1].set_xticks(ticks, [scn.clock(t) for t in ticks])
    fig.suptitle(f"A typical benchmark day (seed {seed}): one row per drone, one bar per sortie (takeoff to landing)",
                 x=0.01, ha="left", color=TEXT, fontsize=10)
    handles = ([plt.Rectangle((0, 0), 1, 1, color=c) for c in PRIORITY_HEX.values()]
               + [plt.Rectangle((0, 0), 1, 1, color="#9c9c9c"),
                  plt.Rectangle((0, 0), 1, 1, facecolor=MUTED, edgecolor="white", hatch="////")])
    axes[0].legend(handles, list(PRIORITY_HEX) + ["aborted", "farther nest"], ncol=5, loc="upper right",
                   bbox_to_anchor=(1, 1.25), fontsize=8)
    fig.tight_layout()
    fig.savefig(FIG / "schedule_example.png")
    plt.close(fig)


def _sweep_effects(df, param, values):
    """Paired change in weighted service (pts) vs the same days with the
    disruption off, per policy: {policy: [(mean, ci), ...]} in `values` order."""
    out = {}
    for p in [q for q in POLICY_ORDER if q in set(df.policy)]:
        base = df[(df.param == param) & (df.value == 0) & (df.policy == p)].set_index("seed").weighted_service
        out[p] = [mean_ci((df[(df.param == param) & (df.value == v) & (df.policy == p)]
                           .set_index("seed").weighted_service - base) * 100) for v in values]
    return out


def disruption_sweeps():
    """The two opt-in disruption models calibrated on CMU ALFA: paired effect
    on weighted service of propulsion-loss aborts and of in-flight wind change."""
    eo, ws = pd.read_csv(RES / "engine_out.csv"), pd.read_csv(RES / "wind_shift.csv")
    p1, p2 = list(dict.fromkeys(eo.param))
    panels = [
        ("Propulsion-loss aborts (aircraft down beyond 0.9 km glide)",
         [_sweep_effects(eo, p1, [0.5, 1.0]), _sweep_effects(eo, p2, [1.0])],
         ["50% of aborts\n(1.5% abort rate)", "100% of aborts\n(1.5% abort rate)", "100% of aborts\n(4.5% abort rate)"]),
        ("In-flight wind change (ALFA 90-s change distribution x scale)",
         [_sweep_effects(ws, ws.param.iloc[0], [1.0, 2.0, 3.0])],
         ["1x ALFA", "2x ALFA", "3x ALFA"]),
    ]
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.2), sharey=True)
    for ax, (title, parts, labels) in zip(axes, panels):
        eff = {p: [e for part in parts for e in part[p]] for p in parts[0]}
        n, x = len(eff), np.arange(len(labels))
        width = 0.8 / n
        for i, (p, vals) in enumerate(eff.items()):
            pos = x - 0.4 + width * (i + 0.5)
            ax.bar(pos, [v[0] for v in vals], width * 0.9, color=POLICY_HEX[p], edgecolor="white",
                   label=POLICY_LABEL.get(p, p).replace("\n", " "))
            ax.errorbar(pos, [v[0] for v in vals], yerr=[v[1] for v in vals], fmt="none",
                        ecolor=TEXT, elinewidth=1, capsize=2)
        ax.axhline(0, color=MUTED, linewidth=1)
        ax.set_xticks(x, labels)
        ax.set_title(title, loc="left", color=TEXT, fontsize=10)
    axes[0].set_ylabel("Change in priority-weighted service\nvs disruption off (pts)")
    axes[0].legend(loc="lower left", fontsize=9)
    fig.suptitle(f"Opt-in disruption models calibrated on CMU ALFA: paired change over the same "
                 f"{eo.seed.nunique()} benchmark days, mean and 95% CI", x=0.01, ha="left", color=TEXT)
    fig.tight_layout()
    fig.savefig(FIG / "disruption_sweeps.png")
    plt.close(fig)


if __name__ == "__main__":
    FIG.mkdir(parents=True, exist_ok=True)
    if sys.argv[1:] == ["disruptions"]:
        disruption_sweeps()
        raise SystemExit
    if (RES / "engine_out.csv").exists() and (RES / "wind_shift.csv").exists():
        disruption_sweeps()
    cfg = load_config(ROOT / "configs/austin_medical.yaml")
    network_map(cfg)
    schedule_example(cfg)
    for name, fn in [("benchmark.csv", policy_comparison), ("sensitivity.csv", sensitivity),
                     ("clean_days.csv", clean_days)]:
        if (RES / name).exists():
            fn()
    if (RES / "benchmark.csv").exists():
        df = pd.read_csv(RES / "benchmark.csv")
        for a, b in [("CP-SAT rolling", "Priority"), ("Priority + nearest nest", "Priority"),
                     ("CP-SAT rolling", "Priority + nearest nest"), ("CP-SAT rolling+Protect1", "CP-SAT rolling"),
                     ("CP-SAT rolling+Protect2", "CP-SAT rolling"), ("Priority+Protect1", "Priority"),
                     ("Priority", "FIFO")]:
            for m in ("weighted_service", "sla_rate", "sla_STAT", "sla_ROUTINE", "p95_min"):
                mu, ci = paired_diff(df, m, a, b)
                print(f"{a} - {b} [{m}]: {mu:+.3f} ± {ci:.3f}")
    print("figures written to", FIG)
