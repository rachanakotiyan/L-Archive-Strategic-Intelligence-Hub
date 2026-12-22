PY      ?= python
export PYTHONPATH := src

.PHONY: help setup fetch sample db analyze train run demo test clean
help:
	@echo "make setup    install dependencies"
	@echo "make fetch    download REAL Chicago data (needs internet)"
	@echo "make sample   generate SYNTHETIC demo data (offline, not real)"
	@echo "make db       clean raw CSV -> SQLite"
	@echo "make analyze  hotspots, keywords, pattern network"
	@echo "make train    train risk model"
	@echo "make run      launch dashboard"
	@echo "make demo     sample + db + analyze + train (offline smoke run)"

setup:   ; $(PY) -m pip install -r requirements.txt
fetch:   ; $(PY) -m larchive.data.fetch
sample:  ; $(PY) -m larchive.data.synthetic
db:      ; $(PY) -m larchive.data.build_db
analyze: ; $(PY) -m larchive.analysis.hotspots && $(PY) -m larchive.analysis.keywords && $(PY) -m larchive.analysis.patterns
train:   ; $(PY) -m larchive.analysis.risk_model
run:     ; $(PY) -m larchive.dashboard.app
demo: sample
	$(PY) -m larchive.data.build_db --source data/sample/chicago_crimes_synthetic.csv
	$(MAKE) analyze train
test:    ; $(PY) -m pytest -q
clean:   ; rm -f data/db/*.db models/*.joblib models/*.json
