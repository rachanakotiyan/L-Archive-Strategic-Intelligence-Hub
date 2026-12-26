"""Interactivity: connects controls to data and figures. Every interaction is audited."""
from __future__ import annotations

from datetime import datetime

from dash import Input, Output, dcc, html

from larchive import audit, auth
from larchive.reference import area_name

from . import figures as F
from . import pages
from .pages import DAY_NAMES, NAV, PAGE_ROLE, table


def allowed(path: str, user: auth.User | None) -> bool:
    return auth.has_role(user, PAGE_ROLE.get(path, "viewer"))


def register(app, state, backend):
    # ---- routing ---------------------------------------------------------
    @app.callback(Output("page", "children"), Output("nav", "children"), Output("side-foot", "children"),
                  Output("app-shell", "className"), Input("url", "pathname"))
    def route(path):
        state.refresh_if_changed()
        path = (path or "/").rstrip("/") or "/"
        if path not in PAGE_ROLE and path != "/":
            path = "/"
        user = auth.current_user()
        nav = [dcc.Link(label, href=href, className="nav-link active" if href == path else "nav-link")
               for href, label in NAV if allowed(href, user)]
        store = state.store

        foot = [html.Div(className="status", children=[html.Span(className="dot"),
                         f"DATA THROUGH {store.last_day:%Y-%m-%d}" if store else "NO DATA LOADED"])]
        if store:
            foot.append(html.Div(f"{len(store.df):,} INCIDENTS"))
        if user and backend.name not in ("none", "guest"):
            box = [html.Span(f"{user.username} · {user.role}".upper())]
            if backend.uses_login_form:
                box.append(html.Form(method="post", action="/logout", children=[html.Button("SIGN OUT", type="submit", className="linkbtn")]))
            foot.append(html.Div(className="userbox", children=box))
        foot.append(html.Div("DECISION SUPPORT ONLY", className="muted"))

        shell_cls = "app is-landing" if path == "/" else "app"
        if path == "/":
            audit.log("view", "/")
            return pages.landing(store), nav, foot, shell_cls
        if not allowed(path, user):
            audit.log("denied", path)
            return pages.denied(path), nav, foot, shell_cls
        audit.log("view", path)
        if path == "/audit":
            return pages.audit_page(audit.recent(200)), nav, foot, shell_cls
        if store is None:
            return pages.no_data(), nav, foot, shell_cls
        views = {
            "/overview": lambda: pages.overview(store), "/hotspots": lambda: pages.hotspots(store),
            "/typical": lambda: pages.typical(store, state.forecaster), "/emerging": lambda: pages.emerging(store),
            "/patterns": lambda: pages.patterns(store),
            "/diagnostics": lambda: pages.diagnostics(store, state.metrics, state.experiment),
        }
        return views[path](), nav, foot, shell_cls

    # ---- hotspots --------------------------------------------------------
    @app.callback(Output("hs-map", "figure"), Output("hs-count", "children"),
                  Input("hs-period", "value"), Input("hs-crimes", "value"), Input("hs-hours", "value"))
    def hs_map(period, crimes, hours):
        audit.log("hotspot_filter", {"period": period, "crimes": crimes, "hours": hours})
        s = state.store.map_sample(period or None, crimes or None, tuple(hours), 12_000)
        total = int(s["total"].iloc[0]) if len(s) else 0
        msg = f"{total:,} incidents match these filters" + (f" · showing a random sample of {len(s):,}" if total > len(s) else "")
        return F.incident_map(s, 560), msg + ". Hotspots were detected on all crime types over the last 12 months; filters only change what is displayed."

    @app.callback(Output("hs-profile", "figure"), Output("hs-facts", "children"), Input("hs-select", "value"))
    def hs_profile(hid):
        store = state.store
        if hid is None or store.hotspot_summary.empty:
            return F.empty("No hotspots detected.", 220), ""
        row = store.hotspot_summary[store.hotspot_summary["hotspot_id"] == hid].iloc[0]
        facts = f"{int(row.incidents):,} incidents · top crime {str(row.top_crime_type).title()} · peak hour {int(row.peak_hour):02d}:00"
        return F.hour_bars(store.hotspot_hourly[store.hotspot_hourly["hotspot_id"] == hid]), facts

    # ---- typical risk ----------------------------------------------------
    @app.callback(Output("ty-heat", "figure"), Output("ty-rank", "figure"), Output("ty-facts", "children"), Input("ty-area", "value"))
    def typical(area):
        audit.log("typical_area", {"area": area})
        store = state.store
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

    @app.callback(Output("md-out", "children"), Input("md-district", "value"), Input("md-dow", "value"), Input("md-hour", "value"))
    def model_estimate(district, dow, hour):
        f = state.forecaster
        if f is None:
            return html.Div("Model not available. Run `python lar.py train`.", className="note")
        audit.log("model_estimate", {"district": district, "dow": dow, "hour": hour})
        r = f.assess(district, hour, dow, datetime.now().month)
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
        audit.log("emerging_settings", {"window": window, "relative": bool(rel)})
        res = state.store.emerging(window, bool(rel))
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
        store = state.store
        res = store.emerging(window, bool(rel))
        exp = float(res.loc[res["area"] == area, "expected"].iloc[0]) / window if (res["area"] == area).any() else 0.0
        return F.area_series(store.area_series(int(area), 180), window, exp)
