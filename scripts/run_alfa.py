"""Real-flight checks against CMU ALFA (see src/dronedispatch/alfa.py).

    python scripts/download_alfa.py && python scripts/run_alfa.py

Writes results/alfa_*.csv (derived statistics only, no raw data),
results/alfa_summary.json and docs/figures/alfa_checks.png.
"""
import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from dronedispatch.alfa import engine_out, ground_speed_check, load_all, wind_drift, wind_shift_quantiles

ROOT = Path(__file__).resolve().parents[1]
INK, INK2, GRID, BLUE, ORANGE = "#191919", "#666666", "#e6e6e6", "#257de0", "#f47230"


def cluster_bootstrap(df, stat, n=2000, seed=0):
    """95% interval of stat(df) resampling whole flights (windows of one
    flight are not independent)."""
    rng = np.random.default_rng(seed)
    groups = [g for _, g in df.groupby("flight")]
    vals = [stat(np.concatenate([groups[i].to_numpy() for i in rng.integers(0, len(groups), len(groups))]))
            for _ in range(n)]
    return [float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=ROOT / "data" / "alfa")
    a = ap.parse_args()
    flights = load_all(a.data)
    res = ROOT / "results"
    gs, wd, eo = ground_speed_check(flights), wind_drift(flights), engine_out(flights)
    gs.to_csv(res / "alfa_groundspeed.csv", index=False)
    wd.to_csv(res / "alfa_wind_drift.csv", index=False)
    eo.to_csv(res / "alfa_engine_out.csv", index=False)

    sf = gs[["flight", "shortfall_takeoff"]]
    p95 = lambda x: np.percentile(x[:, 1].astype(float), 95)
    over2 = lambda x: np.mean(x[:, 1].astype(float) > 2.0)
    summary = dict(
        flights=len(flights),
        faults={k: sum(f.fault == k for f in flights) for k in ("engine", "aileron", "rudder", "elevator", None)},
        groundspeed=dict(
            windows=len(gs), flights=int(gs.flight.nunique()),
            airspeed_cmd_median=float(gs.airspeed_cmd.median()),
            median_shortfall_takeoff=float(gs.shortfall_takeoff.median()),
            p95_shortfall_takeoff=float(np.percentile(gs.shortfall_takeoff, 95)),
            p95_shortfall_takeoff_ci=cluster_bootstrap(sf, p95),
            share_shortfall_over_2ms=float(np.mean(gs.shortfall_takeoff > 2.0)),
            share_shortfall_over_2ms_ci=cluster_bootstrap(sf, over2),
            p95_shortfall_concurrent=float(np.percentile(gs.shortfall_concurrent, 95)),
            rmse_takeoff=float(np.sqrt(np.mean(gs.shortfall_takeoff ** 2))),
            rmse_concurrent=float(np.sqrt(np.mean(gs.shortfall_concurrent ** 2))),
            max_window_age_s=float(gs.t_since_start_s.max()),
        ),
        wind_drift={int(l): dict(flights=int(len(g)), median_p50=float(g.p50.median()),
                                 median_p95=float(g.p95.median()),
                                 worst_flight_p95=float(g.p95.max()),
                                 flights_p95_over_2ms=int((g.p95 > 2.0).sum()))
                    for l, g in wd.groupby("lag_s")},
        engine_out=dict(flights=len(eo), glide_ratio_median=float(eo.glide_ratio.median()),
                        glide_ratio_range=[float(eo.glide_ratio.min()), float(eo.glide_ratio.max())],
                        sink_ms_median=float(eo.sink_ms.median()),
                        observed_s_median=float(eo.duration_s.median()),
                        glide_range_km_at_120m=float(eo.glide_ratio.median() * 0.12)),
        # flight-balanced quantile function of the 90 s wind change, at
        # p = 0, 0.05, ..., 0.95, 0.99 (input to scripts/run_wind_shift.py)
        wind_shift_90s_quantiles_ms=[round(q, 3) for q in wind_shift_quantiles(flights, 90)],
    )
    (res / "alfa_summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))

    plt.rcParams.update({"font.size": 9.5, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.grid": True, "grid.color": GRID, "axes.axisbelow": True,
                         "axes.edgecolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
                         "legend.frameon": False})
    fig, ax = plt.subplots(1, 3, figsize=(13, 3.9), gridspec_kw=dict(wspace=0.3))
    lo, hi = 8, 26
    ax[0].fill_between([lo, hi], [lo - 2, hi - 2], [lo + 2, hi + 2], color=GRID, lw=0, label="within 2 m/s")
    ax[0].plot([lo, hi], [lo, hi], color=INK2, lw=1)
    ax[0].scatter(gs.pred_takeoff, gs.actual_gs, s=14, color=BLUE, edgecolor="white", lw=0.5,
                  label="10-s window")
    ax[0].set(xlim=(lo, hi), ylim=(lo, hi), xlabel="planned ground speed, m/s\n(commanded airspeed + wind at start)",
              ylabel="GPS ground speed, m/s")
    g = summary["groundspeed"]
    ax[0].set_title(f"{g['share_shortfall_over_2ms']:.0%} of windows >2 m/s slower than planned",
                    loc="left", color=INK, fontsize=10)
    ax[0].legend(loc="upper left", fontsize=8.5)
    counts = wd.groupby("lag_s").size()
    q = wd[wd.lag_s.isin(counts[counts >= 10].index)].groupby("lag_s")[["p50", "p95"]].median()
    ax[1].plot(q.index, q.p95, "o-", color=ORANGE, lw=2, ms=6, label="p95")
    ax[1].plot(q.index, q.p50, "o-", color=BLUE, lw=2, ms=6, label="median")
    ax[1].axhline(2.0, color=INK2, lw=1, ls="--")
    ax[1].text(q.index.min(), 2.05, "planning margin 2 m/s", color=INK2, fontsize=8.5, va="bottom")
    ax[1].set(xlabel="time lag, s", ylabel="change of wind vector, m/s", ylim=(0, 2.6))
    w60 = summary["wind_drift"][60]
    ax[1].set_title(f"Wind change within a flight: p95 > 2 m/s in {w60['flights_p95_over_2ms']} of "
                    f"{w60['flights']} flights at 60 s", loc="left", color=INK, fontsize=10)
    ax[1].text(0.02, 0.02, "lines: median over flights of each flight's quantile; lags with >= 10 flights",
               transform=ax[1].transAxes, color=INK2, fontsize=7.5)
    ax[1].legend(loc="center right", fontsize=8.5)
    e = eo.sort_values("glide_ratio")
    ax[2].hlines(range(len(e)), 0, e.glide_ratio * 0.12, color=GRID, lw=3)
    ax[2].plot(e.glide_ratio * 0.12, range(len(e)), "o", color=BLUE, ms=5)
    med = e.glide_ratio.median() * 0.12
    ax[2].axvline(med, color=INK2, lw=1, ls="--")
    ax[2].text(med + 0.05, len(e) - 1, f"median {med:.2f} km", color=INK, fontsize=8.5, va="top")
    ax[2].set(xlabel="glide distance from 120 m AGL, km\n(observed glide ratio x 120 m)", yticks=[], xlim=(0, 2.5))
    ax[2].set_title(f"Engine cut: {len(e)} flights, glide ratio {e.glide_ratio.median():.1f}",
                    loc="left", color=INK, fontsize=10)
    ax[2].grid(axis="y", visible=False)
    fig.savefig(ROOT / "docs" / "figures" / "alfa_checks.png", dpi=160, bbox_inches="tight")
    print("wrote docs/figures/alfa_checks.png")


if __name__ == "__main__":
    main()
