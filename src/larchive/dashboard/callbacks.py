"""Interactivity: connects controls to data and figures."""
from __future__ import annotations

from datetime import datetime

from dash import Input, Output, dcc, html

from larchive.reference import area_name

from . import figures as F
from . import pages
from .pages import DAY_NAMES, NAV, table


def register(app, store, forecaster, metrics, experiment):
    # ---- routing ---------------------------------------------------------
    @app.callback(Output("page", "children"), Output("nav", "children"), Output("app-shell", "className"),
                  Input("url", "pathname"))
    def route(path):
        path = (path or "/").rstrip("/") or "/"
        views = {
            "/": lambda: pages.landing(store),
            "/overview": lambda: pages.overview(store), "/hotspots": lambda: pages.hotspots(store),
            "/typical": lambda: pages.typical(store, forecaster), "/emerging": lambda: pages.emerging(store),
            "/patterns": lambda: pages.patterns(store), "/diagnostics": lambda: pages.diagnostics(store, metrics, experiment),
        }
        build = views.get(path, views["/"])
        active = path if path in views else "/"
        nav = [dcc.Link(label, href=href, className="nav-link active" if href == active else "nav-link") for href, label in NAV]
        shell_cls = "app is-landing" if active == "/" else "app"
        return build(), nav, shell_cls

    # ---- hotspots --------------------------------------------------------
    @app.callback(Output("hs-map", "figure"), Output("hs-count", "children"),
                  Input("hs-period", "value"), Input("hs-crimes", "value"), Input("hs-hours", "value"))
    def hs_map(period, crimes, hours):
        s = store.map_sample(period or None, crimes or None, tuple(hours), 12_000)
        total = int(s["total"].iloc[0]) if len(s) else 0
        msg = f"{total:,} incidents match these filters" + (f" · showing a random sample of {len(s):,}" if total > len(s) else "")
        return F.incident_map(s, 560), msg + ". Hotspots were detected on all crime types over the last 12 months; filters only change what is displayed."

    @app.callback(Output("hs-profile", "figure"), Output("hs-facts", "children"), Input("hs-select", "value"))
    def hs_profile(hid):
        if hid is None:
            return F.empty("No hotspots detected.", 220), ""
        s = store.hotspot_summary
        row = s[s["hotspot_id"] == hid].iloc[0]
        facts = f"{int(row.incidents):,} incidents · top crime {str(row.top_crime_type).title()} · peak hour {int(row.peak_hour):02d}:00"
        return F.hour_bars(store.hotspot_hourly[store.hotspot_hourly["hotspot_id"] == hid]), facts

    # ---- typical risk ----------------------------------------------------
    @app.callback(Output("ty-heat", "figure"), Output("ty-rank", "figure"), Output("ty-facts", "children"), Input("ty-area", "value"))
    def typical(area):
        area = None if not area else int(area)
        heat = F.heatmap(store.typical_heatmap(area), F.DAYS, 290, "avg / hour", ".3f")
        r = store.area_ranking(365)
        top = r.head(20)
        colours = [F.WHITE if a == area else F.RED for a in top["area"]]
        hover = [f"{n}: {v:,} violent incidents" for n, v in zip(top["name"], top["violent"])]
        rank = F.hbar(top["name"], top["per_week"], colours, 420, hover, "violent incidents / week")
        if area is None:
            facts = f"Chicago overall · {int(r['violent'].sum()):,} violent incidents in the last 12 months"
        else:
            row = r[r["area"] == area]
            facts = (f"{area_name(area)} · rank {int(row.index[0]) + 1} of {len(r)} · {int(row.iloc[0]['violent']):,} violent incidents "
                     f"in the last 12 months" if not row.empty else f"{area_name(area)} · no violent incidents in the last 12 months")
        return heat, rank, facts

    if forecaster is not None:
        @app.callback(Output("md-out", "children"), Input("md-district", "value"), Input("md-dow", "value"), Input("md-hour", "value"))
        def model_estimate(district, dow, hour):
            r = forecaster.assess(district, hour, dow, datetime.now().month)
            lo, hi = r["range_80"]
            rng = "most likely none" if hi == 0 else f"80% range {lo}-{hi}"
            return [html.Div(f"{r['level']}", className=f"level {r['level'].lower()}"),
                    html.Div(f"{r['expected_incidents']:.2f} expected violent incidents · "
                             f"{r['prob_at_least_one']:.0%} chance of at least one · {rng}", className="facts"),
                    html.Div(f"{DAY_NAMES[dow]} {hour:02d}:00 · level is relative to this city's own history", className="note")]

    # ---- emerging --------------------------------------------------------
    @app.callback(Output("em-summary", "children"), Output("em-table", "children"), Output("em-bar", "figure"),
                  Input("em-window", "value"), Input("em-relative", "value"))
    def emerging(window, rel):
        res = store.emerging(window, bool(rel))
        n_up, n_down = int((res.status == "EMERGING").sum()), int((res.status == "DECLINING").sum())
        city = res.attrs["city_ratio"]
        summary = [html.Strong(f"{n_up} emerging"), f" · {n_down} declining · city-wide level is ×{city:.2f} of the recent baseline. ",
                   "Emerging = significantly above expectation after correcting for testing 77 areas." if n_up
                   else "No area is significantly above its own normal. That is the expected result most weeks."]
        badge = lambda s: html.Td(html.Span(s, className=f"badge {s.lower()}"))
        rows = [[r["name"], f"{int(r['observed'])}", f"{r['expected']:.1f}", f"×{r['ratio']:.2f}", badge(r["status"])]
                for _, r in res.head(12).iterrows()]
        return summary, table(["AREA", "ACTUAL", "EXPECTED", "RATIO", "STATUS"], rows), F.emerging_bar(res)

    @app.callback(Output("em-series", "figure"), Input("em-area", "value"), Input("em-window", "value"), Input("em-relative", "value"))
    def em_series(area, window, rel):
        res = store.emerging(window, bool(rel))
        exp = float(res.loc[res["area"] == area, "expected"].iloc[0]) / window if (res["area"] == area).any() else 0.0
        return F.area_series(store.area_series(int(area), 180), window, exp)
