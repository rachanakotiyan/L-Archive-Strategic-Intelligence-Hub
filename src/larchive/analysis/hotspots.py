"""Spatial hotspot detection (K-Means for now; Phase 2 moves to density-based clustering)."""
from __future__ import annotations

import pandas as pd
from sklearn.cluster import KMeans, MiniBatchKMeans

from larchive import db

N_CLUSTERS = 8


def run() -> None:
    print("1. Loading coordinates ...")
    df = db.read_sql("SELECT incident_id, latitude, longitude FROM crime_incidents").dropna()
    print(f"   {len(df):,} incidents")

    print(f"2. Clustering into {N_CLUSTERS} hotspots ...")
    Model = MiniBatchKMeans if len(df) > 100_000 else KMeans
    km = Model(n_clusters=N_CLUSTERS, random_state=42, n_init=10)
    df["hotspot_cluster"] = km.fit_predict(df[["latitude", "longitude"]])

    centers = pd.DataFrame(km.cluster_centers_, columns=["latitude", "longitude"])
    centers["hotspot_cluster"] = centers.index
    centers["incidents"] = df["hotspot_cluster"].value_counts().sort_index().values

    print("3. Saving to database ...")
    with db.connect() as conn:
        df[["incident_id", "hotspot_cluster"]].to_sql("ai_hotspot_insights", conn, if_exists="replace", index=False)
        centers.to_sql("hotspot_centers", conn, if_exists="replace", index=False)
    print("Done.")


if __name__ == "__main__":
    run()
