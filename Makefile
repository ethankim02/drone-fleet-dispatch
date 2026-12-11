PY ?= python

.PHONY: install test benchmark clairvoyant sensitivity figures results app

install:
	$(PY) -m pip install -e ".[app,dev]"

test:
	$(PY) -m pytest -q

benchmark:      ## Monte Carlo, 30 days x 4 policies (~10 min on 4 cores)
	$(PY) scripts/run_benchmark.py --seeds 30

clairvoyant:    ## perfect-information bound, 5 days (~10 min)
	$(PY) scripts/run_clairvoyant.py --seeds 5

sensitivity:    ## 26 settings x 8 days x 2 policies (~25 min)
	$(PY) scripts/run_sensitivity.py --seeds 8

figures:
	$(PY) scripts/make_figures.py

results: benchmark clairvoyant sensitivity figures

app:
	streamlit run app/streamlit_app.py
