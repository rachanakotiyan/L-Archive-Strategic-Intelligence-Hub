# L-Archive: Strategic Intelligence Hub

Spatiotemporal crime analytics and risk forecasting on **real Chicago open data**
(City of Chicago "Crimes - 2001 to Present"). Python, SQLite, scikit-learn, Dash.

> Status: complete. Open `/` for the landing page, or enter `/overview` for the dashboard.
> See `docs/DEPLOYMENT.md` to run it in production.

## Quick start
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate     macOS/Linux: source .venv/bin/activate
python lar.py setup
python lar.py fetch      # real data from data.cityofchicago.org (optionally set SOCRATA_APP_TOKEN)
python lar.py db         # clean + load into SQLite, prints a data-quality report
python lar.py analyze    # density hotspots, offence keywords, pattern network
python lar.py train      # violent-incident rate model -> models/, held-out metrics -> models/metrics.json
python lar.py experiment # compares geography/resolution/features vs the baseline (a few minutes)
python lar.py run        # http://127.0.0.1:8050 (development server)
python lar.py refresh    # fetch + rebuild + retrain, swapped in atomically (add --loop for a schedule)
python lar.py adduser NAME --role viewer|analyst|admin   # for LARCHIVE_AUTH=local
```
Works on Windows/macOS/Linux (`make <cmd>` is an optional shortcut on macOS/Linux).
**Public demo for a portfolio** (no login, read-only, real data baked into the image): see [docs/DEMO.md](docs/DEMO.md).

Offline smoke test with **synthetic, non-real** data: `python lar.py demo`. Never report results from it.

## Layout
```
src/larchive/
  config.py          all paths/settings (env overrides: LARCHIVE_HOME, LARCHIVE_DB)
  db.py              SQLite helpers
  data/              fetch.py (portal -> CSV), build_db.py (clean -> SQLite), synthetic.py (test data)
  analysis/          hotspots.py, keywords.py, patterns.py, risk_model.py
  forecast.py        RiskForecaster: serving layer used by the dashboard (and a future API)
  dashboard/         app.py (shell + factory), pages.py, callbacks.py, figures.py, data.py, assets/style.css
  reference.py       community area names
  auth.py audit.py refresh.py logging_conf.py   auth hooks, audit trail, atomic refresh, logging
data/{raw,db,sample}/   models/   tests/   docs/
```

## Landing page and navigation

The app opens at `/` with a portfolio-style landing page that summarizes the project, data coverage,
available modules, and intended use cases. It does not display a public-demo banner.

Use **Enter Dashboard** or navigate directly to:

- `/overview` - KPIs, incident map, crime mix, and weekly trend
- `/hotspots` - density hotspots and filters
- `/typical` - historical weekday/hour patterns
- `/emerging` - statistically unusual recent activity
- `/patterns` - district, offence, and location relationships
- `/diagnostics` - model and experiment diagnostics
- `/audit` - audit trail (admin role only)

## Project implementation
- Replaced the small prototype database with a rebuildable pipeline for real Chicago open data.
- Replaced named suspect/victim networks with district, offence, and location relationships.
- Reads dashboard metrics from `models/metrics.json` instead of hardcoded values.
- Uses a random map sample to keep large datasets responsive.

## Production and operations
`docker compose up -d --build` runs the dashboard (gunicorn) plus a daily refresh job. Highlights:
- **Authentication hooks:** `LARCHIVE_AUTH=none|local|package.module:ClassName`. Plug in your own backend by implementing one small class
  (`larchive/auth.py`). Roles: viewer < analyst < admin, enforced per page. Production refuses to start without authentication.
- **Audit log:** sign-ins, failures, page views and every forecast/filter used, in a separate database; admins see it in the app.
- **Safe refresh:** new data and model are built beside the live ones and swapped in atomically; the app reloads by itself.
- **Operations:** `/healthz`, structured JSON logs, security headers, CSRF-protected login with throttling, non-root container.

## The dashboard
Dark, classified-terminal look with a sidebar and six views:
- **Overview:** 30-day KPIs vs the previous period, incident map, crime mix, 12-month weekly trend.
- **Hotspots:** density hotspots on a map with period / crime-type / hour filters, a ranked list, and a 24-hour profile for each.
- **Typical Risk:** what is normal for each community area by weekday and hour (history, not prediction), the busiest areas, and an
  experimental district-level model estimate labelled with its measured gain.
- **Emerging Activity:** areas running significantly above their own recent normal (Poisson test, corrected for 77 comparisons,
  optionally adjusted for the city-wide trend).
- **Patterns:** a district / offence / location network (no individuals), when each crime happens, and distinctive terms per crime.
- **Diagnostics:** held-out model metrics, calibration, the experiment table with confidence intervals, data facts and limitations.

All colours live as variables at the top of `dashboard/assets/style.css`. On a restricted network the basemap tiles may not load;
set `LARCHIVE_MAP_STYLE=white-bg`. For production: `gunicorn "larchive.dashboard.app:create_server()"`.

## The forecast model
- **Target:** expected number of violent incidents per district per hour (Poisson gradient boosting),
  trained on every district-hour including quiet ones. The prototype only saw crimes that had already
  happened, so it could not estimate risk.
- **Features:** district, hour, weekday, month, plus trailing 7/28-day activity levels (past days only).
- **Evaluation:** time-based. Trained on the past, tested on the last 60 days, compared with a
  historical-average baseline. `python lar.py train` prints skill vs baseline, and how many violent
  incidents fall in the top-5 districts per 6-hour shift vs the baseline and random choice.
- **Risk levels** (LOW / ELEVATED / HIGH) are percentiles of the city's own predicted rates,
  not absolute probabilities. Read the metrics before trusting any output.
- **Hotspots:** 250 m grid density over the last year, merged with DBSCAN; the number of hotspots is
  found from the data. Each has a time-of-day profile.

## Forecast comparison
`python lar.py experiment` tests districts / community areas / beats at hourly, 6-hour and daily
resolution, with base and extended features, on a held-out recent window. Each row reports skill over
the historical-average baseline with a 95% bootstrap interval, so noise is not mistaken for signal.
Results are saved to `models/experiment_results.csv`.

## Limitations
Historical police records reflect where crime was *recorded*, which can encode enforcement bias.
Outputs are decision support only, never grounds for action against individuals.
