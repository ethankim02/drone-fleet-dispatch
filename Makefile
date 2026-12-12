PY ?= python

.PHONY: install test quick benchmark clean-days sensitivity overload engine-out wind-shift alfa-data alfa figures dashboard-cache results app

install:        ## the pinned stack the results were produced with
	$(PY) -m pip install -r requirements-dev.txt

test:
	$(PY) -m pytest -q

quick:          ## 3-day smoke run of the benchmark; writes results/quick.csv
	$(PY) scripts/run_benchmark.py --seeds 3 --out results/quick.csv

benchmark:      ## Monte Carlo, 30 days x 7 policies
	$(PY) scripts/run_benchmark.py --seeds 30

clean-days:     ## clean days: what a perfect 30/60-minute demand forecast is worth
	$(PY) scripts/run_clean_days.py --seeds 10

sensitivity:    ## one parameter at a time, 6 days x 3 policies per setting
	$(PY) scripts/run_sensitivity.py --seeds 6

overload:       ## does 4x the solver budget close the gap at 1.4x demand?
	$(PY) scripts/run_overload.py --seeds 6

alfa-data:      ## CMU ALFA processed.zip (272 MB, MD5-checked); keeps 9 CSV topics in data/alfa (~12 MB)
	[ -d data/alfa ] || $(PY) scripts/download_alfa.py

alfa:           ## real-flight checks against ALFA: results/alfa_*.csv, docs/figures/alfa_checks.png
	$(PY) scripts/run_alfa.py

engine-out:     ## abort model with propulsion losses (ALFA glide ratio), 30 days x 3 policies
	$(PY) scripts/run_engine_out.py --seeds 30

wind-shift:     ## in-flight wind change sized from ALFA (reads results/alfa_summary.json), 30 days x 3 policies
	$(PY) scripts/run_wind_shift.py --seeds 30

figures:
	$(PY) scripts/make_figures.py

dashboard-cache: ## precompute the dashboard's default view
	$(PY) scripts/precompute_dashboard.py

results: benchmark clean-days sensitivity overload engine-out alfa-data alfa wind-shift figures dashboard-cache

app:
	streamlit run app/streamlit_app.py
