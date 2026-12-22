"""Pattern network: how districts, crime types and location types relate.

Replaces the old named suspect/victim graph. Nodes are places and offence
categories only (no individuals); edge weight = number of incidents.
"""
from __future__ import annotations

import networkx as nx
import pandas as pd

from larchive import db

MAX_EDGES_PER_LAYER = 120
MIN_COUNT = 5


def _top_pairs(df: pd.DataFrame, a: str, b: str) -> pd.DataFrame:
    g = df.groupby([a, b]).size().reset_index(name="weight")
    g = g[g["weight"] >= MIN_COUNT].nlargest(MAX_EDGES_PER_LAYER, "weight")
    return g


def run() -> None:
    print("1. Loading incidents ...")
    df = db.read_sql("SELECT district, crime_type, location_description FROM crime_incidents")
    df["location_description"] = df["location_description"].replace("", "UNKNOWN")

    print("2. Building pattern graph ...")
    G = nx.Graph()
    labels, kinds = {}, {}

    def node(kind: str, value) -> str:
        nid = f"{kind[0].upper()}:{value}"
        labels[nid] = f"District {value}" if kind == "district" else str(value)
        kinds[nid] = kind
        return nid

    for r in _top_pairs(df, "district", "crime_type").itertuples():
        G.add_edge(node("district", r.district), node("crime", r.crime_type), weight=int(r.weight), relationship="district-crime")
    for r in _top_pairs(df, "crime_type", "location_description").itertuples():
        G.add_edge(node("crime", r.crime_type), node("location", r.location_description), weight=int(r.weight), relationship="crime-location")

    print(f"   {G.number_of_nodes()} nodes, {G.number_of_edges()} edges")
    strength = dict(G.degree(weight="weight"))
    centrality = nx.degree_centrality(G)

    nodes = pd.DataFrame([{
        "node_id": n, "label": labels[n], "node_type": kinds[n],
        "strength": strength[n], "centrality_score": centrality[n],
    } for n in G.nodes])
    edges = pd.DataFrame([{"source": u, "target": v, "weight": d["weight"], "relationship": d["relationship"]}
                          for u, v, d in G.edges(data=True)])

    with db.connect() as conn:
        nodes.to_sql("network_nodes", conn, if_exists="replace", index=False)
        edges.to_sql("network_edges", conn, if_exists="replace", index=False)
    print("Top nodes by incident volume:")
    print(nodes.nlargest(5, "strength")[["label", "node_type", "strength"]].to_string(index=False))


if __name__ == "__main__":
    run()
