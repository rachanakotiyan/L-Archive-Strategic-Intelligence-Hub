import json
import sqlite3

import pytest

from larchive import config
from larchive.data import build_db, synthetic


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    d = tmp_path_factory.mktemp("lar")
    csv, db = d / "s.csv", d / "t.db"
    synthetic.generate(4000).to_csv(csv, index=False)
    report = build_db.build(csv, db)
    return db, report


def test_clean_report_and_schema(built):
    db, report = built
    assert report["rows_out"] > 3500
    cols = {r[1] for r in sqlite3.connect(db).execute("PRAGMA table_info(crime_incidents)")}
    assert {"incident_id", "occurred_at", "crime_type", "district", "latitude", "longitude", "hour"} <= cols


def test_bad_rows_removed(tmp_path):
    import pandas as pd
    df = synthetic.generate(50)
    df.loc[0, "Latitude"] = 0.0          # out of bounds
    df.loc[1, "Latitude"] = None         # missing coords
    df.loc[2, "ID"] = df.loc[3, "ID"]    # duplicate id
    out, rep = build_db.clean(df)
    assert rep["dropped_out_of_bounds"] == 1 and rep["dropped_missing"] == 1 and rep["dropped_duplicates"] == 1


def test_missing_columns_rejected():
    import pandas as pd
    with pytest.raises(ValueError):
        build_db.clean(pd.DataFrame({"foo": [1]}))


def test_analysis_and_model(built, monkeypatch, tmp_path):
    db, _ = built
    monkeypatch.setattr(config, "DB_PATH", db)
    monkeypatch.setattr(config, "MODEL_PATH", tmp_path / "m.joblib")
    monkeypatch.setattr(config, "METRICS_PATH", tmp_path / "m.json")
    from larchive.analysis import hotspots, keywords, patterns, risk_model
    for mod in (hotspots, keywords, patterns, risk_model):
        mod.run()
    conn = sqlite3.connect(db)
    for t in ("ai_hotspot_insights", "crime_type_keywords", "network_nodes", "network_edges"):
        assert conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] > 0
    assert 0 < json.loads((tmp_path / "m.json").read_text())["accuracy"] <= 1
    # no person-like nodes in the network
    kinds = {r[0] for r in conn.execute("SELECT DISTINCT node_type FROM network_nodes")}
    assert kinds <= {"district", "crime", "location"}
