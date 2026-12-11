PY ?= python

.PHONY: install test quick benchmark hindsight sensitivity figures dashboard-cache results app

install:        ## the pinned stack the results were produced with
	$(PY) -m pip install -r requirements-dev.txt

test:
	$(PY) -m pytest -q

quick:          ## 3-day smoke run of the benchmark; writes results/quick.csv
	$(PY) scripts/run_benchmark.py --seeds 3 --out results/quick.csv

benchmark:      ## Monte Carlo, 30 days x 7 policies
	$(PY) scripts/run_benchmark.py --seeds 30

hindsight:      ## clean days: real-time policies vs a whole-day hindsight plan
	$(PY) scripts/run_hindsight.py --seeds 10

sensitivity:    ## one parameter at a time, 6 days x 3 policies per setting
	$(PY) scripts/run_sensitivity.py --seeds 6

figures:
	$(PY) scripts/make_figures.py

dashboard-cache: ## precompute the dashboard's default view
	$(PY) scripts/precompute_dashboard.py

results: benchmark hindsight sensitivity figures dashboard-cache

app:
	streamlit run app/streamlit_app.py
