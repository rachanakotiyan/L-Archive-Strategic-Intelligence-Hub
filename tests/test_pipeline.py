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


def test_skill_ci_is_zero_when_model_equals_baseline():
    from larchive.analysis import experiment
    rng = np.random.default_rng(0)
    y = rng.poisson(0.5, 2000).astype(float)
    mu = np.full(2000, 0.5)
    dates = np.repeat(np.arange(20), 100)
    skill, lo, hi = experiment.skill_ci(y, mu, mu, dates)
    assert abs(skill) < 1e-9 and lo <= 0 <= hi
    assert experiment.verdict(0.0, lo) == "no gain"


def test_extended_features_do_not_leak():
    from larchive.analysis import experiment
    slots = pd.date_range("2024-01-01", periods=24 * 30, freq="h")
    grid = pd.DataFrame({"unit": 1, "slot": slots, "n_all": 1, "n_violent": 0.0})
    spike = grid.slot.dt.date == pd.Timestamp("2024-01-15").date()
    grid.loc[spike, "n_violent"] = 5.0
    f = experiment.add_features(grid, {1: 0}, 1, True)
    same_day = f[f.slot.dt.floor("D") == "2024-01-15"]
    assert same_day["r3"].max() == 0 and same_day["v7"].max() == 0     # own-day spike invisible
    assert f[f.slot.dt.floor("D") == "2024-01-22"]["lw"].min() == 5.0   # visible exactly a week later


def test_experiment_runs_on_small_synthetic():
    from larchive.analysis import experiment
    raw = synthetic.generate(8000, start="2024-01-01", end="2024-06-30")
    df, _ = build_db.clean(raw)
    res = experiment.run_experiments(df, [("district", "6h"), ("beat", "1D")], config.HIGH_RISK_CRIMES,
                                     test_days=30, min_incidents={"district": 50, "beat": 20}, log=lambda *_: None)
    assert len(res) == 4 and set(res["verdict"]) <= {"USEFUL", "marginal", "no gain", "worse"}
    assert (res["cap_model"] > res["cap_random"]).all()
    assert "skill" in experiment.format_table(res)


def test_emerging_activity_flags_only_the_spiking_area():
    from larchive.analysis.emerging import emerging_activity, benjamini_hochberg
    rng = np.random.default_rng(1)
    days = pd.date_range("2024-01-01", periods=120)
    rows = [(a, d, rng.poisson(2.0)) for a in range(1, 21) for d in days]
    daily = pd.DataFrame(rows, columns=["area", "date", "n"])
    spike = (daily.area == 7) & (daily.date > days[-1] - pd.Timedelta(days=14))
    daily.loc[spike, "n"] += 5
    res = emerging_activity(daily, days[-1], window=14)
    assert res.loc[res.area == 7, "status"].item() == "EMERGING"
    assert (res.status == "EMERGING").sum() <= 2          # no wave of false alarms
    assert res.iloc[0]["area"] == 7                       # ranked first
    q = benjamini_hochberg(np.array([0.001, 0.2, 0.04, 0.9]))
    assert (q >= np.array([0.001, 0.2, 0.04, 0.9])).all() and (q <= 1).all()


def test_area_names_complete():
    from larchive.reference import COMMUNITY_AREAS, area_name
    assert len(COMMUNITY_AREAS) == 77 and area_name(25) == "Austin" and area_name(999) == "Area 999"


def test_dashboard_builds_and_serves(built, monkeypatch, tmp_path):
    db, _ = built
    monkeypatch.setattr(config, "DB_PATH", db)
    monkeypatch.setattr(config, "MODEL_PATH", tmp_path / "m.joblib")
    monkeypatch.setattr(config, "METRICS_PATH", tmp_path / "m.json")
    monkeypatch.setattr(config, "MIN_DISTRICT_INCIDENTS", 50)
    from larchive.analysis import hotspots, keywords, patterns, risk_model
    for mod in (hotspots, keywords, patterns, risk_model):
        mod.run()
    from larchive.dashboard import pages
    from larchive.dashboard.app import create_app
    from larchive.dashboard.data import DataStore
    from larchive.forecast import RiskForecaster

    store = DataStore(db)
    f = RiskForecaster.load(tmp_path / "m.joblib")
    for build in (pages.landing, pages.overview, pages.hotspots, pages.emerging, pages.patterns):
        assert build(store) is not None
    assert pages.typical(store, f) is not None
    assert pages.diagnostics(store, json.loads((tmp_path / "m.json").read_text()), None) is not None
    app = create_app(store, f, json.loads((tmp_path / "m.json").read_text()), None)
    client = app.server.test_client()
    assert client.get("/").status_code == 200
    assert client.get("/_dash-layout").status_code == 200
    assert store.emerging(14).shape[0] > 0 and 0 < store.concentration() <= 1
