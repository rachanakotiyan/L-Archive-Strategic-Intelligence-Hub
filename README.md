# L-Archive: Strategic Intelligence Hub

Spatiotemporal crime analytics and risk forecasting on **real Chicago open data**
(City of Chicago "Crimes - 2001 to Present"). Python, SQLite, scikit-learn, Dash.

> Status: rebuild in progress. **Phase 1 (data foundation) done.** Next: Phase 2 (model),
> Phase 3 (UI), Phase 4 (Docker, auth hooks, production hardening).

## Quick start
```bash
python -m venv .venv && source .venv/bin/activate
make setup
make fetch      # real data from data.cityofchicago.org (optionally set SOCRATA_APP_TOKEN)
make db         # clean + load into SQLite, prints a data-quality report
make analyze    # hotspots, offence keywords, pattern network
make train      # risk model -> models/, metrics -> models/metrics.json
make run        # http://127.0.0.1:8050
```
Offline smoke test with **synthetic, non-real** data: `make demo`. Never report results from it.

## Layout
```
src/larchive/
  config.py          all paths/settings (env overrides: LARCHIVE_HOME, LARCHIVE_DB)
  db.py              SQLite helpers
  data/              fetch.py (portal -> CSV), build_db.py (clean -> SQLite), synthetic.py (test data)
  analysis/          hotspots.py, keywords.py, patterns.py, risk_model.py
  dashboard/app.py   Dash app (gunicorn target: larchive.dashboard.app:server)
data/{raw,db,sample}/   models/   tests/   docs/
```

## What changed from the prototype
- Real data pipeline replaces the committed 235-row database; the DB is now rebuilt from source.
- Named suspect/victim network removed. The network now links districts, offence types and location types only.
- Dashboard metrics are read from `models/metrics.json` instead of being hardcoded.
- Map plots a random 20k-point sample so it stays responsive on large data.

## Limitations
Historical police records reflect where crime was *recorded*, which can encode enforcement bias.
Outputs are decision support only, never grounds for action against individuals.
