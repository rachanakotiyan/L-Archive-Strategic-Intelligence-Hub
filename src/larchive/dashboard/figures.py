"""Plotly figure builders: pure functions (data in, themed figure out)."""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from larchive import config

FONT = "ui-monospace, 'Cascadia Mono', 'SFMono-Regular', Consolas, 'Courier New', monospace"
RED, DARKRED, AMBER, BLUE, GREY, WHITE = "#e74c3c", "#8b0000", "#e67e22", "#5b9bd5", "#5c6068", "#f2f2f2"
GRID = "#1d1d22"
HEAT = [[0, "#0e0e10"], [0.35, "#4a0d0d"], [0.7, "#b32d22"], [1, "#ff6a55"]]
HOTSPOT_COLOURS = ["#e74c3c", "#f2f2f2", "#ff8a65", "#bdc3c7", "#c0392b", "#ffb199", "#ecf0f1", "#d35400"]
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def style(fig: go.Figure, height: int = 320, legend: bool = False) -> go.Figure:
    fig.update_layout(
        height=height, margin=dict(l=44, r=14, t=10, b=34), paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family=FONT, color="#c9ccd1", size=12), showlegend=legend,
        legend=dict(orientation="h", y=1.12, x=0, font=dict(size=11)),
        hoverlabel=dict(bgcolor="#141417", bordercolor=RED, font=dict(family=FONT, color=WHITE, size=12)),
    )
    fig.update_xaxes(gridcolor=GRID, zeroline=False, linecolor="#2a2a30", tickfont=dict(size=11))
    fig.update_yaxes(gridcolor=GRID, zeroline=False, linecolor="#2a2a30", tickfont=dict(size=11))
    return fig


def empty(msg: str, height: int = 300) -> go.Figure:
    fig = go.Figure()
    fig.add_annotation(text=msg, showarrow=False, font=dict(color="#8a8f98", size=13))
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    return style(fig, height)


def incident_map(df: pd.DataFrame, height: int = 520) -> go.Figure:
    if df.empty:
        return empty("No incidents match these filters.", height)
    fig = go.Figure()
    for h in sorted(df["hotspot"].unique()):
        part = df[df["hotspot"] == h]
        bg = h < 0
        fig.add_trace(go.Scattermap(
            lat=part["latitude"], lon=part["longitude"], mode="markers", name="Background" if bg else f"Hotspot {h}",
            marker=dict(size=5 if bg else 7, opacity=0.55 if bg else 0.85,
                        color="#4a4d55" if bg else HOTSPOT_COLOURS[h % len(HOTSPOT_COLOURS)]),
            text=part["crime_type"].astype(str), customdata=np.c_[part["district"], part["hour"]],
            hovertemplate="%{text}<br>District %{customdata[0]} · %{customdata[1]}:00<extra></extra>",
        ))
    fig.update_layout(
        map=dict(style=config.MAP_STYLE, zoom=9.8, center=dict(lat=float(df["latitude"].mean()), lon=float(df["longitude"].mean()))),
        height=height, margin=dict(l=0, r=0, t=0, b=0), paper_bgcolor="rgba(0,0,0,0)",
        legend=dict(bgcolor="rgba(14,14,16,.8)", font=dict(family=FONT, color="#c9ccd1", size=11), x=0.01, y=0.99),
        hoverlabel=dict(bgcolor="#141417", bordercolor=RED, font=dict(family=FONT, color=WHITE)),
    )
    return fig


def line(df: pd.DataFrame, x: str, y: str, height: int = 280, colour: str = RED, name: str = "") -> go.Figure:
    fig = go.Figure(go.Scatter(x=df[x], y=df[y], mode="lines", line=dict(color=colour, width=2), name=name,
                               fill="tozeroy", fillcolor="rgba(231,76,60,.10)"))
    fig.update_yaxes(rangemode="tozero")
    return style(fig, height)


def hbar(labels, values, colours, height: int = 320, hover: list[str] | None = None, xtitle: str = "") -> go.Figure:
    fig = go.Figure(go.Bar(x=values, y=labels, orientation="h", marker=dict(color=colours),
                           hovertext=hover, hoverinfo="text" if hover else "x+y"))
    fig.update_yaxes(autorange="reversed", automargin=True)
    fig.update_xaxes(title=xtitle)
    return style(fig, height)


def heatmap(m: pd.DataFrame, ylabels, height: int = 300, ztitle: str = "", fmt: str = ".2f") -> go.Figure:
    fig = go.Figure(go.Heatmap(z=m.to_numpy(), x=[f"{h:02d}" for h in m.columns], y=list(ylabels), colorscale=HEAT,
                               colorbar=dict(title=dict(text=ztitle, font=dict(size=10)), thickness=10, tickfont=dict(size=10)),
                               hovertemplate="%{y} %{x}:00<br>%{z:" + fmt + "}<extra></extra>"))
    fig.update_yaxes(autorange="reversed")
    fig.update_xaxes(title="hour of day", dtick=2)
    return style(fig, height)


def emerging_bar(df: pd.DataFrame, height: int = 400) -> go.Figure:
    d = df.head(15)
    col = {"EMERGING": RED, "DECLINING": BLUE, "NORMAL": GREY}
    hover = [f"{r['name']}: {int(r['observed'])} observed vs {r['expected']:.1f} expected<br>q={r['q_up']:.3f}"
             for _, r in d.iterrows()]
    fig = hbar(d["name"], d["ratio"], [col[s] for s in d["status"]], height, hover, "observed ÷ expected")
    fig.add_vline(x=1, line=dict(color="#8a8f98", dash="dot", width=1))
    return fig


def area_series(s: pd.DataFrame, window: int, expected_per_day: float, height: int = 300) -> go.Figure:
    s = s.copy()
    s["avg7"] = s["n"].rolling(7, min_periods=1).mean()
    fig = go.Figure()
    fig.add_trace(go.Bar(x=s["date"], y=s["n"], name="daily", marker=dict(color="#3a3a42")))
    fig.add_trace(go.Scatter(x=s["date"], y=s["avg7"], name="7-day average", line=dict(color=RED, width=2.5)))
    fig.add_hline(y=expected_per_day, line=dict(color=AMBER, dash="dash", width=1),
                  annotation_text="expected level", annotation_position="top left", annotation_font=dict(color=AMBER, size=10))
    fig.add_vrect(x0=s["date"].iloc[-window], x1=s["date"].iloc[-1], fillcolor="rgba(231,76,60,.10)", line_width=0)
    fig.update_yaxes(title="violent incidents / day")
    return style(fig, height, legend=True)


def hour_bars(hourly: pd.DataFrame, height: int = 220) -> go.Figure:
    h = hourly.set_index("hour")["incidents"].reindex(range(24), fill_value=0)
    fig = go.Figure(go.Bar(x=[f"{i:02d}" for i in h.index], y=h.values, marker=dict(color=RED)))
    fig.update_xaxes(title="hour of day")
    return style(fig, height)


def calibration(cal: list[dict], height: int = 300) -> go.Figure:
    c = pd.DataFrame(cal)
    hi = float(max(c["predicted"].max(), c["actual"].max())) * 1.05
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=[0, hi], y=[0, hi], mode="lines", line=dict(color="#8a8f98", dash="dot"), name="perfect"))
    fig.add_trace(go.Scatter(x=c["predicted"], y=c["actual"], mode="lines+markers", line=dict(color=RED),
                             marker=dict(size=8), name="model (10 bins)"))
    fig.update_xaxes(title="predicted incidents / cell")
    fig.update_yaxes(title="actual incidents / cell")
    return style(fig, height, legend=True)


def experiment_chart(res: pd.DataFrame, height: int = 460) -> go.Figure:
    r = res.copy()
    r["label"] = r["geography"] + " · " + r["resolution"] + " · " + r["features"]
    r = r.iloc[::-1]
    col = r["verdict"].map({"USEFUL": RED, "marginal": AMBER, "no gain": GREY, "worse": BLUE})
    fig = go.Figure(go.Scatter(
        x=r["skill"] * 100, y=r["label"], mode="markers", marker=dict(color=col, size=9),
        error_x=dict(type="data", symmetric=False, array=(r["ci_hi"] - r["skill"]) * 100,
                     arrayminus=(r["skill"] - r["ci_lo"]) * 100, color="#6b6f78", thickness=1.2),
        hovertemplate="%{y}<br>skill %{x:+.2f}%<extra></extra>"))
    fig.add_vline(x=0, line=dict(color="#8a8f98", width=1))
    fig.add_vline(x=2, line=dict(color=RED, dash="dot", width=1), annotation_text="USEFUL ≥ 2%",
                  annotation_font=dict(color=RED, size=10))
    fig.update_xaxes(title="gain over historical-average baseline (%) with 95% CI")
    fig.update_yaxes(automargin=True)
    return style(fig, height)


def crime_hour_heatmap(m: pd.DataFrame, height: int = 340) -> go.Figure:
    return heatmap(m, [str(c).title() for c in m.index], height, "share of day", ".1%")
