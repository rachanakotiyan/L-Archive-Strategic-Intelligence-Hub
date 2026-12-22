"""Density-based hotspot detection.

Incidents are binned into ~250 m grid cells over a recent window. Cells in the top
density percentile are "hot"; touching hot cells are merged into one hotspot with
DBSCAN. The number of hotspots is discovered from the data, not fixed in advance.

Tables written:
  ai_hotspot_insights(incident_id, hotspot_cluster)   -1 = not in a hotspot
  hotspot_summary(hotspot_id, latitude, longitude, incidents, recent_incidents,
                  cells, top_crime_type, peak_hour)
  hotspot_hourly(hotspot_id, hour, incidents)          time-of-day profile
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.cluster import DBSCAN

from larchive import config, db


def detect(df: pd.DataFrame) -> pd.Series:
    """Return a hotspot id per row of df (-1 = none). df needs latitude, longitude, occurred_at."""
    lat0 = df["latitude"].mean()
    x = (df["longitude"] - df["longitude"].min()) * 111_320 * np.cos(np.radians(lat0))
    y = (df["latitude"] - df["latitude"].min()) * 110_540
    cx = (x // config.HOTSPOT_CELL_M).astype(int)
    cy = (y // config.HOTSPOT_CELL_M).astype(int)

    when = pd.to_datetime(df["occurred_at"])
    recent = when >= when.max() - pd.Timedelta(days=config.HOTSPOT_RECENT_DAYS)
    counts = pd.DataFrame({"cx": cx[recent], "cy": cy[recent]}).value_counts().rename("n").reset_index()
    if counts.empty:
        return pd.Series(-1, index=df.index)

    thresh = max(np.percentile(counts["n"], config.HOTSPOT_PERCENTILE), 5)
    hot = counts[counts["n"] >= thresh].reset_index(drop=True)
    if hot.empty:
        return pd.Series(-1, index=df.index)

    pts = (hot[["cx", "cy"]].to_numpy() + 0.5) * config.HOTSPOT_CELL_M
    comp = DBSCAN(eps=config.HOTSPOT_CELL_M * 1.5, min_samples=1).fit_predict(pts)
    hot["comp"] = comp
    sizes = hot.groupby("comp").size()
    hot = hot[hot["comp"].map(sizes) >= config.MIN_HOTSPOT_CELLS]
    if hot.empty:
        return pd.Series(-1, index=df.index)

    # number hotspots 0..N-1 by recent incident volume (0 = busiest)
    order = hot.groupby("comp")["n"].sum().sort_values(ascending=False)
    rank = {c: i for i, c in enumerate(order.index)}
    hot["hotspot"] = hot["comp"].map(rank)

    cell_lookup = hot.set_index(["cx", "cy"])["hotspot"]
    keys = pd.MultiIndex.from_arrays([cx, cy])
    return pd.Series(cell_lookup.reindex(keys).fillna(-1).astype(int).to_numpy(), index=df.index)


def summarise(df: pd.DataFrame, labels: pd.Series) -> tuple[pd.DataFrame, pd.DataFrame]:
    d = df.assign(hotspot=labels)
    d = d[d["hotspot"] >= 0]
    if d.empty:
        return (pd.DataFrame(columns=["hotspot_id", "latitude", "longitude", "incidents", "recent_incidents",
                                      "cells", "top_crime_type", "peak_hour"]),
                pd.DataFrame(columns=["hotspot_id", "hour", "incidents"]))
    when = pd.to_datetime(d["occurred_at"])
    recent = when >= pd.to_datetime(df["occurred_at"]).max() - pd.Timedelta(days=config.HOTSPOT_RECENT_DAYS)
    hourly = d.groupby(["hotspot", "hour"]).size().rename("incidents").reset_index().rename(columns={"hotspot": "hotspot_id"})
    summary = d.groupby("hotspot").agg(
        latitude=("latitude", "mean"), longitude=("longitude", "mean"), incidents=("incident_id", "size"),
        top_crime_type=("crime_type", lambda s: s.value_counts().index[0]),
    ).reset_index().rename(columns={"hotspot": "hotspot_id"})
    summary["recent_incidents"] = summary["hotspot_id"].map(d[recent].groupby("hotspot").size()).fillna(0).astype(int)
    summary["peak_hour"] = summary["hotspot_id"].map(hourly.loc[hourly.groupby("hotspot_id")["incidents"].idxmax()].set_index("hotspot_id")["hour"])
    summary["cells"] = 0
    return summary, hourly


def run() -> None:
    print("1. Loading incidents ...")
    df = db.read_sql("SELECT incident_id, latitude, longitude, occurred_at, crime_type, hour FROM crime_incidents").dropna()
    print(f"   {len(df):,} incidents")
    print("2. Detecting density hotspots ...")
    labels = detect(df)
    n = labels[labels >= 0].nunique()
    print(f"   {n} hotspots found; {(labels >= 0).mean():.1%} of incidents fall inside one")
    summary, hourly = summarise(df, labels)
    print("3. Saving to database ...")
    with db.connect() as conn:
        pd.DataFrame({"incident_id": df["incident_id"], "hotspot_cluster": labels}).to_sql(
            "ai_hotspot_insights", conn, if_exists="replace", index=False)
        summary.drop(columns="cells").to_sql("hotspot_summary", conn, if_exists="replace", index=False)
        hourly.to_sql("hotspot_hourly", conn, if_exists="replace", index=False)
    if n:
        print(summary.nlargest(5, "incidents")[["hotspot_id", "incidents", "top_crime_type", "peak_hour"]].to_string(index=False))
    print("Done.")


if __name__ == "__main__":
    run()
