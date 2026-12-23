"""L-Archive dashboard entry point.

    python lar.py run                                       # development
    gunicorn "larchive.dashboard.app:create_server()"       # production
"""
from __future__ import annotations

import json
from pathlib import Path

import dash
import pandas as pd
from dash import dcc, html

from larchive import config
from larchive.forecast import ModelMissing, RiskForecaster

from . import callbacks
from .data import DataStore


def _load_optional():
    try:
        forecaster = RiskForecaster.load()
    except ModelMissing:
        forecaster = None
    metrics = json.loads(config.METRICS_PATH.read_text()) if config.METRICS_PATH.exists() else {}
    exp_path = config.MODELS_DIR / "experiment_results.csv"
    experiment = pd.read_csv(exp_path) if exp_path.exists() else None
    return forecaster, metrics, experiment


def create_app(store: DataStore | None = None, forecaster=None, metrics=None, experiment=None) -> dash.Dash:
    store = store or DataStore()
    if forecaster is None and metrics is None and experiment is None:
        forecaster, metrics, experiment = _load_optional()
    metrics = metrics or {}

    app = dash.Dash(__name__, assets_folder=str(Path(__file__).parent / "assets"),
                    suppress_callback_exceptions=True, title="L-Archive · Strategic Intelligence Hub",
                    update_title=None)
    app.layout = html.Div(id="app-shell", className="app is-landing", children=[
        dcc.Location(id="url"),
        html.Aside(className="sidebar", children=[
            dcc.Link(href="/", className="brand", children=[
                html.Span("L-ARCHIVE", className="brand-name"),
                html.Span("STRATEGIC INTELLIGENCE HUB", className="brand-sub"),
            ]),
            html.Nav(id="nav", className="nav"),
            html.Div(className="side-foot", children=[
                html.Div(className="status", children=[html.Span(className="dot"), f"DATA THROUGH {store.last_day:%Y-%m-%d}"]),
                html.Div(f"{len(store.df):,} INCIDENTS"),
                html.Div("DECISION SUPPORT ONLY", className="muted"),
            ]),
        ]),
        html.Main(className="main", children=[html.Div(id="page")]),
    ])
    callbacks.register(app, store, forecaster, metrics, experiment)
    return app


def create_server():
    """WSGI entry point for gunicorn."""
    return create_app().server


if __name__ == "__main__":
    create_app().run(debug=False)
