"""Characteristic terms per crime type (TF-IDF over offence description + location).

Real incident data has no free-text narratives, so instead of per-incident
"MO" guesses we summarise which descriptors set each crime type apart.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer

from larchive import db

TOP_N = 6


def run() -> None:
    print("1. Loading descriptors ...")
    df = db.read_sql("SELECT crime_type, description, location_description FROM crime_incidents")
    df["text"] = df["description"].fillna("") + " " + df["location_description"].fillna("")
    docs = df.groupby("crime_type")["text"].apply(" ".join)

    print("2. TF-IDF across crime types ...")
    vec = TfidfVectorizer(stop_words="english", token_pattern=r"[A-Za-z][A-Za-z\-/]+", sublinear_tf=True, lowercase=True)
    X = vec.fit_transform(docs.values)
    terms = np.array(vec.get_feature_names_out())
    rows = []
    for i, crime in enumerate(docs.index):
        row = X.getrow(i).toarray()[0]
        top = row.argsort()[::-1][:TOP_N]
        rows.append({"crime_type": crime, "keywords": ", ".join(terms[top][row[top] > 0])})

    with db.connect() as conn:
        pd.DataFrame(rows).to_sql("crime_type_keywords", conn, if_exists="replace", index=False)
    print(f"Saved keywords for {len(rows)} crime types.")


if __name__ == "__main__":
    run()
