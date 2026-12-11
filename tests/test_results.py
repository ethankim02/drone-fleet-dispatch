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


@pytest.mark.skipif(not CSV.exists(), reason="run `make benchmark` first")
@pytest.mark.parametrize("policy", ["FIFO", "Priority", "Priority + nearest nest"])
def test_benchmark_day_reproduces(cfg, policy):
    row = pd.read_csv(CSV).query("seed == 3 and policy == @policy").iloc[0]
    k = kpis(simulate(make_scenario(cfg, seed=3), POLICIES[policy]()))
    for m in ("sla_rate", "weighted_service", "sorties", "aborts", "reserve_breaches", "p95_min"):
        assert k[m] == pytest.approx(row[m], abs=1e-9), m
