"""The committed results are reproducible: re-simulating a benchmark day with
the pinned stack gives exactly the numbers in results/benchmark.csv."""
from pathlib import Path

import pandas as pd
import pytest

from dronedispatch.experiments import POLICIES
from dronedispatch.metrics import kpis
from dronedispatch.scenario import make_scenario
from dronedispatch.simulation import simulate

CSV = Path(__file__).resolve().parents[1] / "results/benchmark.csv"
METRICS = ("sla_rate", "weighted_service", "sorties", "aborts", "reserve_breaches", "p95_min")


def _check(cfg, seed, policy):
    row = pd.read_csv(CSV).query("seed == @seed and policy == @policy").iloc[0]
    k = kpis(simulate(make_scenario(cfg, seed=seed), POLICIES[policy]()))
    for m in METRICS:
        assert k[m] == pytest.approx(row[m], abs=1e-9), m


@pytest.mark.skipif(not CSV.exists(), reason="run `make benchmark` first")
@pytest.mark.parametrize("policy", ["FIFO", "Priority", "Priority + nearest nest"])
def test_benchmark_day_reproduces(cfg, policy):
    _check(cfg, 3, policy)


@pytest.mark.skipif(not CSV.exists(), reason="run `make benchmark` first")
def test_cpsat_benchmark_day_reproduces(cfg):
    # day 5 is the benchmark's lightest day for the solver (a few seconds)
    _check(cfg, 5, "CP-SAT rolling")


@pytest.mark.parametrize("name", ["engine_out.csv", "wind_shift.csv"])
def test_opt_in_sweeps_reproduce_the_benchmark_when_off(name):
    """Each opt-in disruption sweep's 'off' rows are the benchmark's days."""
    path = CSV.parent / name
    if not (CSV.exists() and path.exists()):
        pytest.skip(f"run the sweep that writes results/{name}")
    df = pd.read_csv(path)
    # the first setting swept is the base case (engine_out.csv also sweeps a
    # higher abort rate, whose 0-share rows are not benchmark days)
    off = df[(df.param == df.param.iloc[0]) & (df.value == 0)]
    m = off.merge(pd.read_csv(CSV), on=["policy", "seed"], suffixes=("", "_b"))
    assert len(m) == len(off) >= 30
    for c in ("weighted_service", "sla_rate", "sorties", "aborts", "p95_min"):
        assert (m[c] - m[c + "_b"]).abs().max() < 1e-9, c
