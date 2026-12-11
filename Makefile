PY ?= python

.PHONY: install test quick benchmark hindsight sensitivity figures results app

install:
	$(PY) -m pip install -r requirements.txt && $(PY) -m pip install -e ".[dev]"

test:
	$(PY) -m pytest -q

quick:          ## 3-day smoke run of the benchmark (~3 min on 4 cores); writes results/quick.csv
	$(PY) scripts/run_benchmark.py --seeds 3 --out results/quick.csv

benchmark:      ## Monte Carlo, 30 days x 5 policies (~10 min on 4 cores)
	$(PY) scripts/run_benchmark.py --seeds 30

hindsight:      ## value of information + upper bound, 10 disruption-free days (~10 min)
	$(PY) scripts/run_hindsight.py --seeds 10

sensitivity:    ## 17 settings x 6 days x 3 policies (~45 min on 4 cores)
	$(PY) scripts/run_sensitivity.py --seeds 6

figures:
	$(PY) scripts/make_figures.py

results: benchmark hindsight sensitivity figures

app:
	streamlit run app/streamlit_app.py
