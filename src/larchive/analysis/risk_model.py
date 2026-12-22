"""Risk model (carried over from the prototype; Phase 2 rewrites this as a rate forecast).

Currently: given an incident's hour/month/weekday/district, is it a violent offence?
Writes real evaluation metrics to models/metrics.json for the dashboard.
"""
from __future__ import annotations

import json

import joblib
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, classification_report
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import LabelEncoder

from larchive import config, db

FEATURES = ["hour", "month", "day_of_week", "district_encoded"]


def run() -> None:
    print("1. Loading incidents ...")
    df = db.read_sql("SELECT crime_type, district, hour, month, day_of_week FROM crime_incidents").dropna()
    print(f"   {len(df):,} rows")

    le = LabelEncoder()
    df["district_encoded"] = le.fit_transform(df["district"].astype(str))
    df["is_high_risk"] = df["crime_type"].isin(config.HIGH_RISK_CRIMES).astype(int)

    X_tr, X_te, y_tr, y_te = train_test_split(df[FEATURES], df["is_high_risk"], test_size=0.2,
                                              random_state=42, stratify=df["is_high_risk"])
    print("2. Training Random Forest ...")
    rf = RandomForestClassifier(n_estimators=100, random_state=42, class_weight="balanced", n_jobs=-1)
    rf.fit(X_tr, y_tr)

    pred = rf.predict(X_te)
    rep = classification_report(y_te, pred, output_dict=True, zero_division=0)
    metrics = {
        "accuracy": accuracy_score(y_te, pred),
        "precision_high_risk": rep["1"]["precision"],
        "recall_high_risk": rep["1"]["recall"],
        "train_rows": len(X_tr), "test_rows": len(X_te),
        "positive_rate": float(df["is_high_risk"].mean()),
    }
    print(json.dumps(metrics, indent=2))

    config.MODELS_DIR.mkdir(exist_ok=True)
    joblib.dump({"model": rf, "district_encoder": le, "features": FEATURES}, config.MODEL_PATH)
    config.METRICS_PATH.write_text(json.dumps(metrics, indent=2))
    print(f"Saved model -> {config.MODEL_PATH}")


if __name__ == "__main__":
    run()
