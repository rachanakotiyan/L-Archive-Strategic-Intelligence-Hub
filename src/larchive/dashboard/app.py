"""L-Archive dashboard (prototype UI ported to the new data layer; redesigned in Phase 3)."""
from __future__ import annotations

import json
from datetime import datetime

import dash
import dash_cytoscape as cyto
import joblib
import pandas as pd
import plotly.express as px
from dash import Input, Output, dcc, html

from larchive import config, db

MAP_SAMPLE = 20_000  # plotting every incident would freeze the browser

df = db.read_sql(
    f"""SELECT c.latitude, c.longitude, c.crime_type, c.district, h.hotspot_cluster
        FROM crime_incidents c JOIN ai_hotspot_insights h ON c.incident_id = h.incident_id
        ORDER BY RANDOM() LIMIT {MAP_SAMPLE}"""
)
df["hotspot_cluster"] = "Hotspot " + df["hotspot_cluster"].astype(str)

fig = px.scatter_map(
    df, lat="latitude", lon="longitude", color="hotspot_cluster", hover_name="crime_type",
    hover_data=["district"], zoom=10, map_style="carto-darkmatter", title="CLASSIFIED: AI CRIME CLUSTERS",
    color_discrete_sequence=["#e74c3c", "#8b0000", "#ffffff", "#bdc3c7", "#34495e", "#c0392b", "#7f8c8d", "#2c3e50"],
)
fig.update_traces(marker=dict(size=7, opacity=0.85))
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

bundle = joblib.load(config.MODEL_PATH)
rf_model, le_district, FEATURES = bundle["model"], bundle["district_encoder"], bundle["features"]
available_districts = sorted(int(d) for d in le_district.classes_)

metrics = json.loads(config.METRICS_PATH.read_text()) if config.METRICS_PATH.exists() else {}
pct = lambda k: f"{metrics[k] * 100:.1f}%" if k in metrics else "N/A"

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
    html.P(f"HELD-OUT TEST SPLIT ({metrics.get('test_rows', 0):,} ROWS)", style={"textAlign": "center", "color": "#7F8C8D"}),
    html.Div(style={**CARD, "display": "flex", "justifyContent": "space-around"}, children=[
        kpi("ACCURACY", pct("accuracy"), "#ecf0f1"),
        kpi("PRECISION (HIGH RISK)", pct("precision_high_risk"), "#e74c3c"),
        kpi("RECALL (HIGH RISK)", pct("recall_high_risk"), "#c0392b"),
    ]),
])


@app.callback(Output("risk-output", "children"), Input("district-dropdown", "value"), Input("hour-slider", "value"))
def update_risk(district, hour):
    if district is None:
        return "AWAITING SECTOR INPUT..."
    now = datetime.now()
    row = pd.DataFrame([[hour, now.month, now.weekday(), le_district.transform([str(district)])[0]]], columns=FEATURES)
    p = rf_model.predict_proba(row)[0][1] * 100
    color = "#ffffff" if p < 30 else "#e67e22" if p < 60 else "#ff0000"
    status = "LOW PRIORITY" if p < 30 else "ELEVATED RISK" if p < 60 else "CRITICAL THREAT DETECTED"
    return html.Span(f"[{status}] PROBABILITY: {p:.1f}%", style={"color": color, "textShadow": f"0 0 10px {color}"})


if __name__ == "__main__":
    app.run(debug=False)
