"""L-Archive dashboard (prototype UI ported to the new data layer; redesigned in Phase 3)."""
from __future__ import annotations

import json
from datetime import datetime

import dash
import dash_cytoscape as cyto
import pandas as pd
import plotly.express as px
from dash import Input, Output, dcc, html

from larchive import config, db
from larchive.forecast import RiskForecaster

MAP_SAMPLE = 20_000  # plotting every incident would freeze the browser

df = db.read_sql(
    f"""SELECT c.latitude, c.longitude, c.crime_type, c.district, h.hotspot_cluster
        FROM crime_incidents c JOIN ai_hotspot_insights h ON c.incident_id = h.incident_id
        ORDER BY RANDOM() LIMIT {MAP_SAMPLE}"""
)
df["hotspot"] = df["hotspot_cluster"].map(lambda c: "Background" if c < 0 else f"Hotspot {c}")
PALETTE = ["#e74c3c", "#ffffff", "#c0392b", "#bdc3c7", "#ff6b5b", "#8b0000", "#ecf0f1", "#d35400"]
colour_map = {"Background": "#3b3b3b"} | {f"Hotspot {c}": PALETTE[c % len(PALETTE)] for c in sorted(df["hotspot_cluster"].unique()) if c >= 0}
order = ["Background"] + sorted((k for k in colour_map if k != "Background"), key=lambda k: int(k.split()[1]))

fig = px.scatter_map(
    df, lat="latitude", lon="longitude", color="hotspot", hover_name="crime_type", hover_data=["district"],
    zoom=10, map_style="carto-darkmatter", title="CLASSIFIED: DENSITY HOTSPOTS",
    color_discrete_map=colour_map, category_orders={"hotspot": order},
)
fig.update_traces(marker=dict(size=6, opacity=0.8))
fig.update_layout(
    margin={"r": 0, "t": 50, "l": 0, "b": 0}, paper_bgcolor="#0d0d0d", plot_bgcolor="#0d0d0d",
    font=dict(color="#ffffff", family="Courier New, monospace"), title_font=dict(size=18, color="#e74c3c"),
    hoverlabel=dict(bgcolor="#121212", font_size=14, font_color="#ffffff", bordercolor="#e74c3c"),
)

nodes_df = db.read_sql("SELECT node_id, label, node_type, strength FROM network_nodes")
edges_df = db.read_sql("SELECT source, target, weight FROM network_edges")
max_strength = max(nodes_df["strength"].max(), 1)
network_elements = [
    {"data": {"id": r.node_id, "label": r.label, "size": 15 + 45 * r.strength / max_strength}, "classes": r.node_type}
    for r in nodes_df.itertuples()
] + [{"data": {"source": r.source, "target": r.target}} for r in edges_df.itertuples()]

forecaster = RiskForecaster.load()
available_districts = forecaster.districts
metrics = json.loads(config.METRICS_PATH.read_text()) if config.METRICS_PATH.exists() else {}
DAYS = ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"]

def diag_kpis():
    if not metrics:
        return [kpi("METRICS", "N/A", "#bdc3c7")]
    c = metrics["capture_top_k"]
    return [
        kpi("SKILL VS HISTORICAL AVERAGE", f"{metrics['skill_vs_baseline']:+.1%}", "#ecf0f1"),
        kpi(f"TOP-{c['k']} DISTRICT CAPTURE (MODEL)", f"{c['model']:.1%}", "#e74c3c"),
        kpi("BASELINE / RANDOM", f"{c['baseline']:.1%} / {c['random']:.1%}", "#c0392b"),
    ]


app = dash.Dash(__name__)
server = app.server  # gunicorn entry point: larchive.dashboard.app:server

LABEL = {"color": "#e74c3c", "fontWeight": "bold", "marginBottom": "10px", "display": "block"}
CARD = {"backgroundColor": "#121212", "padding": "25px", "borderRadius": "5px", "border": "1px solid #333"}
H2 = {"textAlign": "center", "color": "#e74c3c", "letterSpacing": "2px"}


def kpi(title, value, color):
    return html.Div([html.H4(title, style={"color": "#bdc3c7"}), html.H2(value, style={"color": color})], style={"textAlign": "center"})


app.layout = html.Div(style={"fontFamily": "Courier New, monospace", "padding": "30px", "backgroundColor": "#050505", "color": "#e0e0e0", "minHeight": "100vh"}, children=[
    html.H1("L-ARCHIVE: STRATEGIC INTELLIGENCE HUB", style={**H2, "letterSpacing": "4px"}),
    html.P("CONFIDENTIAL // AI Spatiotemporal Analytics & Predictive Policing", style={"textAlign": "center", "color": "#7F8C8D", "marginBottom": "40px"}),
    html.Div(style={**CARD, "marginBottom": "40px"}, children=[
        html.H3("PREDICTIVE RISK ENGINE", style={"color": "#c0392b", "marginTop": 0}),
        html.Div(style={"display": "flex", "gap": "30px"}, children=[
            html.Div(style={"flex": 1}, children=[
                html.Label("SECTOR (DISTRICT):", style=LABEL),
                html.Div(style={"color": "#000"}, children=[dcc.Dropdown(
                    id="district-dropdown", clearable=False, value=available_districts[0],
                    options=[{"label": f"DISTRICT {d}", "value": d} for d in available_districts])]),
            ]),
            html.Div(style={"flex": 1}, children=[
                html.Label("HOUR OF DAY:", style=LABEL),
                dcc.Slider(id="hour-slider", min=0, max=23, step=1, value=12,
                           marks={i: {"label": f"{i}:00", "style": {"color": "#bdc3c7"}} for i in range(0, 24, 4)}),
            ]),
        ]),
        html.Div(id="risk-output", style={"marginTop": "30px", "fontSize": "28px", "fontWeight": "bold", "textAlign": "center"}),
    ]),
    dcc.Graph(figure=fig, style={"height": "65vh", "marginBottom": "50px"}),
    html.H2("CRIME PATTERN NETWORK", style=H2),
    html.P("DISTRICTS - OFFENCE TYPES - LOCATION TYPES (node size = incident volume)", style={"textAlign": "center", "color": "#7F8C8D"}),
    html.Div(style={"backgroundColor": "#0d0d0d", "border": "1px solid #333", "padding": "20px", "marginBottom": "50px"}, children=[
        cyto.Cytoscape(id="cytoscape-network", layout={"name": "cose"}, style={"width": "100%", "height": "550px"},
                       elements=network_elements, stylesheet=[
            {"selector": "node", "style": {"label": "data(label)", "width": "data(size)", "height": "data(size)", "background-color": "#8b0000",
                                           "color": "#fff", "font-family": "Courier New, monospace", "font-size": "11px",
                                           "text-outline-width": 1, "text-outline-color": "#000"}},
            {"selector": ".district", "style": {"background-color": "#e74c3c"}},
            {"selector": ".location", "style": {"background-color": "#7f8c8d"}},
            {"selector": "edge", "style": {"line-color": "#444", "width": 1, "opacity": 0.8}}])]),
    html.H2("MODEL DIAGNOSTICS", style=H2),
    html.P(f"HELD-OUT TEST: LAST {metrics.get('test_days', '?')} DAYS OF DATA (NEVER USED IN TRAINING) // DATA THROUGH {forecaster.trained_through}",
           style={"textAlign": "center", "color": "#7F8C8D"}),
    html.Div(style={**CARD, "display": "flex", "justifyContent": "space-around"}, children=diag_kpis()),
])


@app.callback(Output("risk-output", "children"), Input("district-dropdown", "value"), Input("hour-slider", "value"))
def update_risk(district, hour):
    if district is None:
        return "AWAITING SECTOR INPUT..."
    now = datetime.now()
    r = forecaster.assess(district, hour, now.weekday(), now.month)
    color = {"LOW": "#ffffff", "ELEVATED": "#e67e22", "HIGH": "#ff0000"}[r["level"]]
    lo, hi = r["range_80"]
    return html.Div([
        html.Span(f"[{r['level']} RISK] EXPECTED VIOLENT INCIDENTS: {r['expected_incidents']:.2f}",
                  style={"color": color, "textShadow": f"0 0 10px {color}"}),
        html.Div(f"P(AT LEAST ONE) {r['prob_at_least_one']:.0%}  //  80% RANGE {lo}-{hi}  //  {DAYS[now.weekday()]} {hour:02d}:00",
                 style={"fontSize": "14px", "color": "#bdc3c7", "marginTop": "10px", "letterSpacing": "1px"}),
        html.Div("LEVEL IS RELATIVE TO THIS CITY'S OWN HISTORY. DECISION SUPPORT ONLY.",
                 style={"fontSize": "11px", "color": "#7F8C8D", "marginTop": "6px"}),
    ])


if __name__ == "__main__":
    app.run(debug=False)
