"""Page layouts (what each view contains). Interactivity lives in callbacks.py."""
from __future__ import annotations

import dash_cytoscape as cyto
import pandas as pd
from dash import dcc, html

from larchive.reference import COMMUNITY_AREAS, area_name

from . import figures as F

GRAPH = {"displayModeBar": False}
NAV = [("/overview", "Overview"), ("/hotspots", "Hotspots"), ("/typical", "Typical Risk"),
       ("/emerging", "Emerging Activity"), ("/patterns", "Patterns"), ("/diagnostics", "Diagnostics"), ("/audit", "Audit Log")]
PAGE_ROLE = {"/": "viewer", "/overview": "viewer", "/hotspots": "viewer", "/typical": "viewer", "/emerging": "viewer",
             "/patterns": "viewer", "/diagnostics": "analyst", "/audit": "admin"}
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

MODULES = [
    ("01", "/overview", "Overview", "30-day KPIs vs prior period, busiest areas, crime mix, and 52-week trend."),
    ("02", "/hotspots", "Hotspots", "Interactive density-cluster map with period, crime-type, and hour filters plus 24h profiles."),
    ("03", "/typical", "Typical Risk", "Historical weekday × hour heatmaps, busiest areas, and experimental district model estimate."),
    ("04", "/emerging", "Emerging Activity", "Poisson anomaly test across 77 areas, corrected for multiple comparisons."),
    ("05", "/patterns", "Patterns", "District–offence–location network graph, hourly crime shares, and TF-IDF terms."),
    ("06", "/diagnostics", "Diagnostics", "Held-out model metrics, calibration curve, experiment CIs, and limitations."),
]


USE_CASES = [
    ("PATROL & SHIFT PLANNING", "Allocate resources to high-concentration zones and peak hours using historical density patterns."),
    ("ANOMALY TRIAGE", "Spot neighborhoods rising unusually above their own baseline before trends compound."),
    ("PUBLIC SAFETY RESEARCH", "Study crime timing, offense characteristics, and location links without exposing individuals."),
    ("CIVIC TRANSPARENCY", "Evaluate every analytical claim against held-out data, confidence intervals, and stated limits."),
]


# ------------------------------------------------------------------ landing
def landing(store):
    k = store.kpis(30)
    first = str(store.meta.iloc[0]["first_incident"])[:10] if not store.meta.empty else "—"
    return html.Div(className="landing", children=[
        html.Div(className="hero", children=[
            html.Div(className="hero-eyebrow", children=[html.Span(className="dot"), "CHICAGO OPEN DATA · CRIME INTELLIGENCE"]),
            html.H1("L-ARCHIVE", className="hero-title"),
            html.Div("STRATEGIC INTELLIGENCE HUB", className="hero-sub"),
            html.P(
                "Raw incident logs tell you what happened, not where pressure is building or what is actually unusual. "
                "L-Archive turns City of Chicago crime records into clear answers: where crime clusters, when it peaks, "
                "which areas are spiking right now, and how reliable those signals really are.",
                className="hero-lead",
            ),
            html.Div(className="hero-actions", children=[
                dcc.Link("ENTER DASHBOARD →", href="/overview", className="btn btn-primary"),
                dcc.Link("MODEL DIAGNOSTICS", href="/diagnostics", className="btn btn-ghost"),
            ]),
            html.Div(className="hero-stats", children=[
                html.Div([html.Span("INCIDENTS", className="stat-k"), html.Span(f"{len(store.df):,}", className="stat-v")]),
                html.Div([html.Span("DATA SPAN", className="stat-k"), html.Span(f"{first} → {store.last_day:%Y-%m-%d}", className="stat-v")]),
                html.Div([html.Span("HOTSPOTS", className="stat-k"), html.Span(f"{k['n_hotspots']}", className="stat-v")]),
            ]),
        ]),
        html.Div(className="landing-section", children=[
            html.Div("DASHBOARD MODULES", className="section-label"),
            html.Div(className="mod-grid", children=[
                dcc.Link(href=href, className="mod-card", children=[
                    html.Div(className="mod-top", children=[html.Span(num, className="mod-num"), html.Span("→", className="mod-arrow")]),
                    html.Div(title, className="mod-title"),
                    html.P(desc, className="mod-desc"),
                ]) for num, href, title, desc in MODULES
            ]),
        ]),
        html.Div(className="landing-section", children=[
            html.Div("HOW & WHERE IT CAN BE USED", className="section-label"),
            html.Div(className="use-grid", children=[
                html.Div(className="use-item", children=[
                    html.Div(title, className="use-title"),
                    html.P(desc, className="mod-desc"),
                ]) for title, desc in USE_CASES
            ]),
        ]),
        html.Div(
            "DECISION SUPPORT ONLY · REFLECTS RECORDED CRIME DATA · NEVER GROUNDS FOR ACTION AGAINST INDIVIDUALS",
            className="landing-foot",
        ),
    ])


def header(title: str, sub: str):
    return html.Div(className="page-head", children=[html.H1(title), html.P(sub)])


def card(title: str, *children, cls: str = "", note: str | None = None):
    body = [html.H3(title), *children]
    if note:
        body.append(html.P(note, className="note"))
    return html.Div(className=f"card {cls}".strip(), children=body)


def kpi(label: str, value: str, delta: float | None = None, sub: str | None = None):
    kids = [html.Div(label, className="kpi-label"), html.Div(value, className="kpi-value")]
    if delta is not None and delta == delta:
        tone = "up" if delta > 0 else "down"
        kids.append(html.Div(f"{'▲' if delta > 0 else '▼'} {delta:+.1%} vs previous period", className=f"kpi-delta {tone}"))
    if sub:
        kids.append(html.Div(sub, className="kpi-sub"))
    return html.Div(className="card kpi", children=kids)


def area_options(include_city: bool = False):
    opts = [{"label": f"{n}  ·  {i}", "value": i} for i, n in sorted(COMMUNITY_AREAS.items(), key=lambda kv: kv[1])]
    return ([{"label": "ALL CHICAGO", "value": 0}] + opts) if include_city else opts


def table(headers: list[str], rows: list[list], cls: str = ""):
    return html.Table(className=f"tbl {cls}".strip(), children=[
        html.Thead(html.Tr([html.Th(h) for h in headers])),
        html.Tbody([html.Tr([c if hasattr(c, "to_plotly_json") else html.Td(c) for c in r]) for r in rows]),
    ])


# ------------------------------------------------------------------ overview
def overview(store):
    k = store.kpis(30)
    mix = store.crime_mix(90)
    weekly = store.weekly(None, 52)
    top_areas = store.area_ranking(90).head(10)
    area_fig = (F.hbar(top_areas["name"], top_areas["violent"], F.RED, 380,
                       [f"{n}: {v:,} violent incidents" for n, v in zip(top_areas["name"], top_areas["violent"])],
                       "violent incidents")
                if not top_areas.empty else F.empty("No community area data available.", 380))
    return html.Div([
        header("Overview", f"Last {k['days']} days to {store.last_day:%d %b %Y} · compared with the {k['days']} days before"),
        html.Div(className="grid g4", children=[
            kpi("Violent incidents", f"{k['violent']:,}", k["violent_change"], f"{k['all']:,} incidents of all types"),
            kpi("All incidents", f"{k['all']:,}", k["all_change"]),
            kpi("Busiest area", k["busiest_area"], None, f"{k['busiest_count']:,} violent incidents"),
            kpi("Hotspots", f"{k['n_hotspots']}", None, f"{k['hotspot_share']:.0%} of recent incidents fall inside one"),
        ]),
        html.Div(className="grid g2", children=[
            card("Busiest community areas · last 90 days",
                 dcc.Graph(figure=area_fig, config=GRAPH),
                 html.Div(className="card-foot-link", children=[
                     dcc.Link("Open interactive incident map →", href="/hotspots", className="inline-link"),
                 ]),
                 note="Violent incidents by community area. Spatial clusters live on Hotspots."),
            card("Crime mix · last 90 days", dcc.Graph(figure=F.hbar(
                [str(c).title() for c in mix["crime_type"]], mix["n"], F.RED, 405, xtitle="incidents"), config=GRAPH)),
        ]),
        card("Violent incidents per week · last 12 months",
             dcc.Graph(figure=F.line(weekly, "date", "n", 260), config=GRAPH)),
    ])


# ------------------------------------------------------------------ hotspots
def hotspots(store):
    s = store.hotspot_summary
    rows = [[f"#{int(r.hotspot_id)}", f"{int(r.incidents):,}", str(r.top_crime_type).title(), f"{int(r.peak_hour):02d}:00"]
            for r in s.head(8).itertuples()] if not s.empty else []
    sel = [{"label": f"Hotspot {int(r.hotspot_id)} · {int(r.incidents):,} incidents",
            "value": int(r.hotspot_id)} for r in s.itertuples()]
    return html.Div([
        header("Hotspots", "Where incidents concentrate. Density-based clusters found from the data, not a fixed number of zones."),
        card("Filters", html.Div(className="filters", children=[
            html.Div([html.Label("PERIOD"), dcc.Dropdown(id="hs-period", clearable=False, value=90, options=[
                {"label": "Last 30 days", "value": 30}, {"label": "Last 90 days", "value": 90},
                {"label": "Last 12 months", "value": 365}, {"label": "All data", "value": 0}])]),
            html.Div([html.Label("CRIME TYPE"), dcc.Dropdown(id="hs-crimes", multi=True, placeholder="All crime types",
                      options=[{"label": c.title(), "value": c} for c in store.crime_types])]),
            html.Div([html.Label("HOURS OF DAY"), dcc.RangeSlider(id="hs-hours", min=0, max=23, step=1, value=[0, 23],
                      marks={i: f"{i:02d}" for i in range(0, 24, 4)}, allowCross=False)]),
        ])),
        html.Div(className="grid g21", children=[
            card("Incident map", dcc.Graph(id="hs-map", config=GRAPH), cls="flush", note=None),
            html.Div([
                card("Largest hotspots", table(["HOTSPOT", "INCIDENTS", "TOP CRIME", "PEAK HOUR"], rows) if rows
                     else html.P("Run `python lar.py analyze` to detect hotspots.", className="note")),
                card("Hotspot profile", dcc.Dropdown(id="hs-select", clearable=False, options=sel,
                                                     value=sel[0]["value"] if sel else None),
                     html.Div(id="hs-facts", className="facts"), dcc.Graph(id="hs-profile", config=GRAPH)),
            ]),
        ]),
        html.P(id="hs-count", className="note"),
    ])


# ------------------------------------------------------------------ typical risk
def typical(store, forecaster):
    conc = store.concentration()
    model_card = []
    if forecaster is not None:
        model_card = [card(
            "Model estimate · district level · experimental",
            html.Div(className="filters", children=[
                html.Div([html.Label("DISTRICT"), dcc.Dropdown(id="md-district", clearable=False, value=forecaster.districts[0],
                          options=[{"label": f"District {d}", "value": d} for d in forecaster.districts])]),
                html.Div([html.Label("DAY"), dcc.Dropdown(id="md-dow", clearable=False, value=4,
                          options=[{"label": d, "value": i} for i, d in enumerate(DAY_NAMES)])]),
                html.Div([html.Label("HOUR"), dcc.Slider(id="md-hour", min=0, max=23, step=1, value=22,
                          marks={i: f"{i:02d}" for i in range(0, 24, 4)})]),
            ]),
            html.Div(id="md-out", className="model-out"),
            note="A trained model's estimate of violent incidents in that district-hour. On held-out data it beats the "
                 "historical average by only about 1% (see Diagnostics), so treat it as the typical pattern, not a prediction.",
        )]
    return html.Div([
        header("Typical Risk", "What is normal for each area, by weekday and hour. This is history, not a prediction."),
        html.Div(className="callout", children=[
            html.Strong(f"{conc:.0%}"), f" of all violent incidents in the last 12 months fall in the busiest 20% of community areas. ",
            "Risk is concentrated, and mostly in the same places."]),
        html.Div(className="grid g21", children=[
            card("Typical week", html.Div(className="filters one", children=[html.Div([
                html.Label("COMMUNITY AREA"), dcc.Dropdown(id="ty-area", clearable=False, value=0, options=area_options(True))])]),
                dcc.Graph(id="ty-heat", config=GRAPH), html.Div(id="ty-facts", className="facts"),
                note="Average violent incidents per hour on each weekday, over all available history."),
            card("Busiest areas · last 12 months", dcc.Graph(id="ty-rank", config=GRAPH),
                 note="Average violent incidents per week."),
        ]),
        *model_card,
    ])


# ------------------------------------------------------------------ emerging
def emerging(store):
    first = store.emerging(14, True)
    return html.Div([
        header("Emerging Activity", "Areas running unusually hot right now compared with their own recent normal."),
        card("Settings", html.Div(className="filters", children=[
            html.Div([html.Label("RECENT WINDOW"), dcc.RadioItems(id="em-window", value=14, className="radio", options=[
                {"label": " 7 days", "value": 7}, {"label": " 14 days", "value": 14}, {"label": " 28 days", "value": 28}])]),
            html.Div([html.Label("COMPARISON"), dcc.Checklist(id="em-relative", value=["rel"], className="radio", options=[
                {"label": " Adjust for the city-wide trend (flags areas rising MORE than the city)", "value": "rel"}])]),
        ]), note="Each area is compared with the 90 days before the window using a Poisson test. Results are corrected for "
                 "testing 77 areas at once (Benjamini-Hochberg, 5%), so a flag is unlikely to be a coincidence."),
        html.Div(id="em-summary", className="callout"),
        html.Div(className="grid g2", children=[
            card("Ranked by how unusual", html.Div(id="em-table")),
            card("Observed ÷ expected · top 15", dcc.Graph(id="em-bar", config=GRAPH)),
        ]),
        card("Area detail", html.Div(className="filters one", children=[html.Div([
            html.Label("COMMUNITY AREA"), dcc.Dropdown(id="em-area", clearable=False, options=area_options(),
                                                       value=int(first.iloc[0]["area"]))])]),
             dcc.Graph(id="em-series", config=GRAPH)),
    ])


# ------------------------------------------------------------------ patterns
def patterns(store):
    n, e = store.net_nodes, store.net_edges
    elements = []
    if not n.empty:
        top = n["strength"].max() or 1
        elements = ([{"data": {"id": r.node_id, "label": r.label, "size": 16 + 44 * r.strength / top}, "classes": r.node_type}
                     for r in n.itertuples()] +
                    [{"data": {"source": r.source, "target": r.target}} for r in e.itertuples()])
    kw = store.keywords
    kw_rows = [[str(r.crime_type).title(), r.keywords] for r in kw.head(10).itertuples()] if not kw.empty else []
    net = (cyto.Cytoscape(id="net", layout={"name": "cose", "animate": False, "randomize": True, "nodeRepulsion": 900000, "idealEdgeLength": 90,
                                              "gravity": 0.35, "numIter": 1500, "padding": 30}, style={"width": "100%", "height": "520px"},
                          elements=elements, stylesheet=[
        {"selector": "node", "style": {"label": "data(label)", "width": "data(size)", "height": "data(size)",
                                       "background-color": "#8b0000", "color": "#e6e6e6", "font-size": "9px",
                                       "font-family": "ui-monospace, Consolas, monospace", "text-outline-width": 2,
                                       "text-outline-color": "#060607"}},
        {"selector": ".district", "style": {"background-color": "#e74c3c"}},
        {"selector": ".location", "style": {"background-color": "#5c6068"}},
        {"selector": "edge", "style": {"line-color": "#3a3a42", "width": 1, "opacity": 0.8}}])
        if elements else html.P("Run `python lar.py analyze` to build the pattern network.", className="note"))
    return html.Div([
        header("Patterns", "How districts, offence types and location types relate. No individuals appear anywhere."),
        card("Pattern network", net, cls="cyto",
             note="Red = districts · dark red = offence types · grey = location types. Node size = incident volume. Lines = co-occurrence."),
        html.Div(className="grid g2", children=[
            card("When each crime happens · last 12 months",
                 dcc.Graph(figure=F.crime_hour_heatmap(store.crime_hour_matrix(10)), config=GRAPH),
                 note="Share of each crime type's incidents by hour of day."),
            card("What sets each crime type apart", table(["CRIME TYPE", "CHARACTERISTIC TERMS"], kw_rows) if kw_rows
                 else html.P("Run `python lar.py analyze`.", className="note"),
                 note="Terms from offence descriptions and location types that are most distinctive for each crime (TF-IDF)."),
        ]),
    ])


# ------------------------------------------------------------------ diagnostics
def diagnostics(store, metrics: dict, experiment: pd.DataFrame | None):
    parts = [header("Diagnostics", "How much to trust each number. Everything here is measured on data the model never saw.")]
    if metrics:
        m, b, c = metrics["model"], metrics["baseline"], metrics["capture_top_k"]
        rows = [
            ["Poisson deviance (lower is better)", f"{m['mean_poisson_deviance']:.4f}", f"{b['mean_poisson_deviance']:.4f}"],
            ["Mean absolute error per district-hour", f"{m['mae']:.4f}", f"{b['mae']:.4f}"],
            [f"Violent incidents in top {c['k']} of {c['districts']} districts per shift", f"{c['model']:.1%}", f"{c['baseline']:.1%}"],
        ]
        parts.append(html.Div(className="grid g2", children=[
            card("Deployed model vs historical average",
                 table(["MEASURE", "MODEL", "BASELINE"], rows),
                 html.Div(className="callout", children=[
                     html.Strong(f"{metrics['skill_vs_baseline']:+.1%}"), " gain over the historical average. ",
                     f"Random choice would capture {c['random']:.1%}."]),
                 note=f"Tested on the last {metrics.get('test_days', '?')} days of data; trained on earlier days only. "
                      f"Data through {metrics.get('trained_through', '?')}."),
            card("Calibration", dcc.Graph(figure=F.calibration(metrics["calibration"]), config=GRAPH),
                 note="Do predicted rates match what happened? Points on the dotted line are perfect."),
        ]))
    else:
        parts.append(card("Model", html.P("No metrics yet. Run `python lar.py train`.", className="note")))

    if experiment is not None and not experiment.empty:
        e = experiment
        rows = [[r.geography, r.resolution, r.features, f"{r.skill:+.1%}", f"[{r.ci_lo:+.1%}, {r.ci_hi:+.1%}]",
                 html.Td(html.Span(r.verdict, className="badge " + r.verdict.lower().replace(" ", "-")))]
                for r in e.itertuples()]
        parts.append(card("Which forecast setups beat the baseline?", dcc.Graph(figure=F.experiment_chart(e), config=GRAPH),
                          table(["GEOGRAPHY", "RESOLUTION", "FEATURES", "SKILL", "95% CI", "VERDICT"], rows),
                          note="Bars show the 95% confidence interval. A gain whose bar touches zero is indistinguishable from noise."))
    else:
        parts.append(card("Experiments", html.P("Run `python lar.py experiment` to compare forecast setups.", className="note")))

    meta = store.meta.iloc[0] if not store.meta.empty else None
    facts = ([["Incidents", f"{int(meta['rows']):,}"], ["First incident", str(meta["first_incident"])[:10]],
              ["Last incident", str(meta["last_incident"])[:10]], ["Database built", str(meta["built_at"])[:19]],
              ["Source file", str(meta["source_file"])]] if meta is not None else [])
    parts.append(html.Div(className="grid g2", children=[
        card("Data", table(["", ""], facts, "kv") if facts else html.P("No metadata.", className="note")),
        card("Limitations & responsible use", html.Ul(className="plain", children=[
            html.Li("Records show where crime was RECORDED, which reflects reporting and enforcement as well as crime itself."),
            html.Li("Outputs are decision support for allocating attention to places and times, never grounds for action against any person."),
            html.Li("Risk levels are relative to the city's own history, not absolute probabilities."),
            html.Li("Recent days can be incomplete because of reporting delays."),
        ])),
    ]))
    return html.Div(parts)


# ------------------------------------------------------------------ operational pages
def no_data():
    return html.Div([
        header("No data yet", "The dashboard is running but has no incident data to show."),
        card("Load the data", html.P("Run the refresh job once. It downloads the latest Chicago records, builds the database "
                                     "and trains the model. This page then updates by itself.", className="facts"),
             html.Pre("python lar.py refresh", className="code"),
             note="With Docker: `docker compose up -d refresh` (it also repeats daily)."),
    ])


def denied(path: str):
    return html.Div([
        header("Access denied", "Your role does not include this page."),
        card("Not permitted", html.P("Ask an administrator if you need access. This attempt has been logged.", className="facts")),
    ])


def audit_page(df: pd.DataFrame):
    rows = [[str(r.ts)[:19].replace("T", " "), r.username or "-", r.role or "-", r.action, (r.detail or "")[:90], r.ip or "-"]
            for r in df.itertuples()]
    return html.Div([
        header("Audit Log", "Who signed in and what they looked at. Newest first, last 200 events."),
        card(f"Recent activity · {len(rows)} events",
             table(["TIME (UTC)", "USER", "ROLE", "ACTION", "DETAIL", "IP"], rows) if rows
             else html.P("No events recorded yet.", className="note"),
             note="Stored separately from the crime data in the audit database, so refreshing data never erases it."),
    ])
