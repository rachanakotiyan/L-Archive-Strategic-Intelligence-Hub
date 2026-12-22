import json
import sqlite3

import numpy as np
import pandas as pd
import pytest

from larchive import config
from larchive.data import build_db, synthetic


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    d = tmp_path_factory.mktemp("lar")
    csv, db = d / "s.csv", d / "t.db"
    synthetic.generate(8000, start="2024-01-01", end="2024-06-30").to_csv(csv, index=False)
    report = build_db.build(csv, db)
    return db, report


def test_clean_report_and_schema(built):
    db, report = built
    assert report["rows_out"] > 7500
    cols = {r[1] for r in sqlite3.connect(db).execute("PRAGMA table_info(crime_incidents)")}
    assert {"incident_id", "occurred_at", "crime_type", "district", "latitude", "longitude", "hour"} <= cols


def test_bad_rows_removed():
    df = synthetic.generate(50)
    df.loc[0, "Latitude"] = 0.0
    df.loc[1, "Latitude"] = None
    df.loc[2, "ID"] = df.loc[3, "ID"]
    _, rep = build_db.clean(df)
    assert rep["dropped_out_of_bounds"] == 1 and rep["dropped_missing"] == 1 and rep["dropped_duplicates"] == 1


def test_missing_columns_rejected():
    with pytest.raises(ValueError):
        build_db.clean(pd.DataFrame({"foo": [1]}))


def test_grid_includes_zero_hours_and_drops_partial_last_day(monkeypatch):
    from larchive.analysis import risk_model
    monkeypatch.setattr(config, "MIN_DISTRICT_INCIDENTS", 1)
    df = pd.DataFrame({"district": [1, 1, 2], "crime_type": ["BATTERY", "THEFT", "BATTERY"],
                       "occurred_at": ["2024-01-01 05:10:00", "2024-01-02 07:00:00", "2024-01-03 09:00:00"]})
    g = risk_model.build_grid(df, ["BATTERY"])
    assert g["slot"].max() < pd.Timestamp("2024-01-03")          # partial last day excluded
    assert len(g) == 2 * 48                                       # 2 districts x 2 full days x 24h
    assert (g["n_violent"] == 0).sum() > 90                       # zeros are present
    assert g.loc[(g.district == 1) & (g.slot == "2024-01-01 05:00"), "n_violent"].item() == 1


def test_features_use_only_past_days():
    from larchive.analysis import risk_model
    slots = pd.date_range("2024-01-01", periods=24 * 20, freq="h")
    grid = pd.DataFrame({"district": 1, "slot": slots, "n_all": 1, "n_violent": 0.0})
    grid.loc[grid.slot.dt.date == pd.Timestamp("2024-01-15").date(), "n_violent"] = 5.0  # spike on day 15
    f = risk_model.add_features(grid, {1: 0})
    day15 = f[f.slot.dt.floor("D") == "2024-01-15"]
    day16 = f[f.slot.dt.floor("D") == "2024-01-16"]
    assert day15["v7"].max() == 0          # spike not visible on its own day
    assert day16["v7"].min() > 0           # visible from the next day


def test_analysis_model_and_forecaster(built, monkeypatch, tmp_path):
    db, _ = built
    monkeypatch.setattr(config, "DB_PATH", db)
    monkeypatch.setattr(config, "MODEL_PATH", tmp_path / "m.joblib")
    monkeypatch.setattr(config, "METRICS_PATH", tmp_path / "m.json")
    monkeypatch.setattr(config, "MIN_DISTRICT_INCIDENTS", 50)
    from larchive.analysis import hotspots, keywords, patterns, risk_model
    for mod in (hotspots, keywords, patterns, risk_model):
        mod.run()
    conn = sqlite3.connect(db)
    for t in ("ai_hotspot_insights", "hotspot_summary", "crime_type_keywords", "network_nodes", "network_edges"):
        assert conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] > 0
    assert {r[0] for r in conn.execute("SELECT DISTINCT node_type FROM network_nodes")} <= {"district", "crime", "location"}

    m = json.loads((tmp_path / "m.json").read_text())
    assert {"model", "baseline", "skill_vs_baseline", "capture_top_k", "calibration"} <= set(m)
    assert m["capture_top_k"]["model"] > m["capture_top_k"]["random"]

    from larchive.forecast import RiskForecaster
    f = RiskForecaster.load(tmp_path / "m.joblib")
    r = f.assess(f.districts[0], 22, 4, 6)
    assert r["expected_incidents"] >= 0 and 0 <= r["prob_at_least_one"] <= 1 and r["level"] in {"LOW", "ELEVATED", "HIGH"}
    hm = f.heatmap(4, 6)
    assert hm.shape == (len(f.districts), 24) and np.isfinite(hm.to_numpy()).all()
