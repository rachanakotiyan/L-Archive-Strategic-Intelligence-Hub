"""L-Archive dashboard entry point.

    python lar.py run                                         # development
    gunicorn "larchive.dashboard.app:create_server()"         # production (see Dockerfile)
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

import dash
from dash import dcc, html
from flask import g, jsonify, request

from larchive import auth, config, logging_conf

from . import callbacks
from .state import AppState

log = logging.getLogger("larchive.web")
QUIET_PREFIXES = ("/assets/", "/_dash-component-suites/", "/_favicon.ico", "/_reload-hash", "/_dash-update-component")


def create_app(store=None, forecaster=None, metrics=None, experiment=None, auth_backend=None, watch: bool | None = None) -> dash.Dash:
    logging_conf.setup()
    explicit = store is not None
    state = AppState(store, forecaster, metrics, experiment, watch=(not explicit) if watch is None else watch)
    backend = auth_backend or auth.load_backend(config.AUTH)

    app = dash.Dash(__name__, assets_folder=str(Path(__file__).parent / "assets"),
                    suppress_callback_exceptions=True, title="L-Archive · Strategic Intelligence Hub", update_title=None)
    server = app.server
    if backend.name == "guest":
        config.AUDIT_ENABLED = False          # public visitors: do not store IP addresses
    auth.install(server, backend)

    @server.before_request
    def _start():
        g.t0 = time.perf_counter()

    @server.after_request
    def _access_log(resp):
        ms = (time.perf_counter() - getattr(g, "t0", time.perf_counter())) * 1000
        quiet = request.path.startswith(QUIET_PREFIXES)
        u = getattr(g, "user", None)
        logging_conf.event(log, f"{request.method} {request.path} {resp.status_code} {ms:.0f}ms",
                           logging.DEBUG if quiet else logging.INFO, status=resp.status_code, ms=round(ms),
                           user=u.username if u else None)
        return resp

    @server.route("/healthz")
    def healthz():
        state.refresh_if_changed()                      # lets a fresh refresh bring the app up without a restart
        body = {"status": "ok" if state.ready else "no_data", "auth": backend.name,
                "model": state.forecaster is not None,
                "data_through": f"{state.store.last_day:%Y-%m-%d}" if state.ready else None}
        return jsonify(body), (200 if state.ready else 503)

    app.layout = html.Div(className="app", children=[
        dcc.Location(id="url"),
        html.Aside(className="sidebar", children=[
            html.Div(className="brand", children=[html.Span("L-ARCHIVE", className="brand-name"),
                                                  html.Span("STRATEGIC INTELLIGENCE HUB", className="brand-sub")]),
            html.Nav(id="nav", className="nav"),
            html.Div(id="side-foot", className="side-foot"),
        ]),
        html.Main(className="main", children=[
            *([html.Div(className="demo-banner", children=[html.Strong("PUBLIC DEMO"),
                " · Chicago open data · portfolio project · decision-support concept, not for operational use"])]
              if config.DEMO else []),
            html.Div(id="page")]),
    ])
    callbacks.register(app, state, backend)
    app.larchive_state = state            # exposed for tests and tooling
    log.info("L-Archive ready (env=%s, auth=%s, data=%s)", config.ENV, backend.name, "loaded" if state.ready else "missing")
    return app


def create_server():
    """WSGI entry point for gunicorn."""
    return create_app().server


if __name__ == "__main__":
    create_app().run(debug=False)
