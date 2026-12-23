"""Violent-incident RATE forecast per district-hour.

What it predicts: the expected number of violent incidents (see config.HIGH_RISK_CRIMES)
in a given district during a given hour, learned from every district-hour including
the quiet ones (zero counts), unlike the prototype which only saw crimes that happened.

How it is judged: trained on the past, tested on the most recent TEST_DAYS days, and
compared with a baseline (historical average for that district / hour / weekday).

Outputs: models/risk_model.joblib (served by larchive.forecast) and models/metrics.json
"""
from __future__ import annotations

import json
import os
import time

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, mean_poisson_deviance

from larchive import config, db

FEATURES = ["dist_code", "hour", "dow", "month", "v7", "v28", "a28"]
CATEGORICAL = [0]  # dist_code


def build_grid(df: pd.DataFrame, violent: list[str]) -> pd.DataFrame:
    """One row per (district, hour) between first and last FULL day, zeros included."""
    d = df.copy()
    d["slot"] = pd.to_datetime(d["occurred_at"], format="%Y-%m-%d %H:%M:%S").dt.floor("h")
    d["is_violent"] = d["crime_type"].isin(violent)

    keep = d.groupby("district").size()
    districts = sorted(keep[keep >= config.MIN_DISTRICT_INCIDENTS].index)
    d = d[d["district"].isin(districts)]

    start = d["slot"].min().floor("D")
    end = d["slot"].max().floor("D")          # last day may be partial: exclude it
    d = d[(d["slot"] >= start) & (d["slot"] < end)]
    slots = pd.date_range(start, end - pd.Timedelta(hours=1), freq="h")

    g = d.groupby(["district", "slot"]).agg(n_all=("district", "size"), n_violent=("is_violent", "sum"))
    full = pd.MultiIndex.from_product([districts, slots], names=["district", "slot"])
    grid = g.reindex(full, fill_value=0).reset_index()
    grid["n_violent"] = grid["n_violent"].astype(float)
    return grid


def add_features(grid: pd.DataFrame, district_map: dict[int, int]) -> pd.DataFrame:
    """Calendar features + trailing activity levels using ONLY days before each row's day."""
    g = grid.copy()
    g["date"] = g["slot"].dt.floor("D")
    daily = g.groupby(["district", "date"])[["n_violent", "n_all"]].sum().reset_index().sort_values(["district", "date"])
    for col, w, name in (("n_violent", 7, "v7"), ("n_violent", 28, "v28"), ("n_all", 28, "a28")):
        daily[name] = daily.groupby("district")[col].transform(
            lambda s, w=w: s.rolling(w, min_periods=7).mean().shift(1))
    g = g.merge(daily[["district", "date", "v7", "v28", "a28"]], on=["district", "date"], how="left")
    g["hour"] = g["slot"].dt.hour
    g["dow"] = g["slot"].dt.day_of_week
    g["month"] = g["slot"].dt.month
    g["dist_code"] = g["district"].map(district_map)
    return g.dropna(subset=["v7", "v28", "a28"]).reset_index(drop=True)


def latest_rates(grid: pd.DataFrame) -> dict[int, dict[str, float]]:
    """Trailing activity levels as of the end of the data: used when forecasting 'now'."""
    g = grid.assign(date=grid["slot"].dt.floor("D"))
    daily = g.groupby(["district", "date"])[["n_violent", "n_all"]].sum().reset_index()
    out = {}
    for dist, part in daily.groupby("district"):
        part = part.sort_values("date")
        out[int(dist)] = {"v7": float(part["n_violent"].tail(7).mean()),
                          "v28": float(part["n_violent"].tail(28).mean()),
                          "a28": float(part["n_all"].tail(28).mean())}
    return out


def fit(X: pd.DataFrame, y: pd.Series) -> HistGradientBoostingRegressor:
    m = HistGradientBoostingRegressor(
        loss="poisson", max_iter=250, learning_rate=0.06, max_leaf_nodes=31, min_samples_leaf=200,
        l2_regularization=1.0, categorical_features=CATEGORICAL, early_stopping=False, random_state=42)
    return m.fit(X[FEATURES], y)


def baseline_rate(train: pd.DataFrame, test: pd.DataFrame) -> np.ndarray:
    """Historical mean violent count for the same district, hour and weekday."""
    by3 = train.groupby(["district", "hour", "dow"])["n_violent"].mean().rename("b3")
    by2 = train.groupby(["district", "hour"])["n_violent"].mean().rename("b2")
    t = test.join(by3, on=["district", "hour", "dow"]).join(by2, on=["district", "hour"])
    return t["b3"].fillna(t["b2"]).fillna(train["n_violent"].mean()).to_numpy()


def capture_at_k(d: pd.DataFrame, pred_col: str, k: int) -> float:
    """Share of all violent incidents falling in the k districts ranked highest per (day, 6h shift)."""
    agg = d.assign(block=d["hour"] // 6).groupby(["date", "block", "district"]).agg(
        pred=(pred_col, "sum"), actual=("n_violent", "sum")).reset_index()
    agg["rank"] = agg.groupby(["date", "block"])["pred"].rank(method="first", ascending=False)
    return float(agg.loc[agg["rank"] <= k, "actual"].sum() / max(agg["actual"].sum(), 1))


def evaluate(train: pd.DataFrame, test: pd.DataFrame, model) -> dict:
    y = test["n_violent"].to_numpy()
    pred = np.clip(model.predict(test[FEATURES]), 1e-6, None)
    base = np.clip(baseline_rate(train, test), 1e-6, None)
    dev_m, dev_b = mean_poisson_deviance(y, pred), mean_poisson_deviance(y, base)

    t = test.assign(pred=pred, base=base)
    k = min(config.TOP_K_DISTRICTS, t["district"].nunique())
    n_d = t["district"].nunique()
    cal = (t.assign(bin=pd.qcut(t["pred"], 10, duplicates="drop"))
             .groupby("bin", observed=True).agg(predicted=("pred", "mean"), actual=("n_violent", "mean")).reset_index(drop=True))
    return {
        "model": {"mean_poisson_deviance": float(dev_m), "mae": float(mean_absolute_error(y, pred))},
        "baseline": {"mean_poisson_deviance": float(dev_b), "mae": float(mean_absolute_error(y, base))},
        "skill_vs_baseline": float(1 - dev_m / dev_b),
        "capture_top_k": {"k": k, "districts": int(n_d), "model": capture_at_k(t, "pred", k),
                          "baseline": capture_at_k(t, "base", k), "random": k / n_d},
        "calibration": cal.round(4).to_dict(orient="records"),
        "test_rows": int(len(test)), "train_rows": int(len(train)),
        "zero_share": float((y == 0).mean()),
    }


def run() -> None:
    t0 = time.time()
    print("1. Loading incidents ...")
    df = db.read_sql("SELECT district, occurred_at, crime_type FROM crime_incidents")
    print(f"   {len(df):,} incidents")

    print("2. Building district-hour grid (zero counts included) ...")
    grid = build_grid(df, config.HIGH_RISK_CRIMES)
    district_map = {int(d): i for i, d in enumerate(sorted(grid["district"].unique()))}
    data = add_features(grid, district_map)
    last_day = data["date"].max()
    test_start = last_day - pd.Timedelta(days=config.TEST_DAYS - 1)
    train, test = data[data["date"] < test_start], data[data["date"] >= test_start]
    if train.empty or test.empty:
        raise SystemExit(f"Not enough history: need well over {config.TEST_DAYS} days of data.")
    print(f"   {len(data):,} district-hours | train < {test_start.date()} | test {test_start.date()}..{last_day.date()}")

    print("3. Training Poisson gradient boosting on the past ...")
    model = fit(train, train["n_violent"])
    print("4. Evaluating on held-out recent days ...")
    metrics = evaluate(train, test, model)

    print("5. Refitting on all data for deployment ...")
    final = fit(data, data["n_violent"])
    lam = np.clip(final.predict(data[FEATURES]), 0, None)
    bundle = {
        "model": final, "features": FEATURES, "district_map": district_map,
        "latest_rates": latest_rates(grid),
        "lambda_quantiles": {"p50": float(np.quantile(lam, 0.5)), "p90": float(np.quantile(lam, 0.9))},
        "trained_through": str(last_day.date()), "violent_definition": config.HIGH_RISK_CRIMES,
        "sklearn_version": sklearn.__version__,
    }
    metrics.update({"task": "hourly violent-incident rate per district", "trained_through": str(last_day.date()),
                    "test_days": config.TEST_DAYS, "violent_definition": config.HIGH_RISK_CRIMES})

    config.MODELS_DIR.mkdir(exist_ok=True)
    # write-then-rename so a running dashboard never reads a half-written file
    tmp_model, tmp_metrics = config.MODEL_PATH.with_name("risk_model.tmp"), config.METRICS_PATH.with_name("metrics.tmp")
    joblib.dump(bundle, tmp_model)
    tmp_metrics.write_text(json.dumps(metrics, indent=2))
    os.replace(tmp_model, config.MODEL_PATH)
    os.replace(tmp_metrics, config.METRICS_PATH)

    m, b, c = metrics["model"], metrics["baseline"], metrics["capture_top_k"]
    print("\n=== HELD-OUT RESULTS (most recent days, never seen in training) ===")
    print(f"Poisson deviance   model {m['mean_poisson_deviance']:.4f}  vs  baseline {b['mean_poisson_deviance']:.4f}")
    print(f"MAE per district-hour  model {m['mae']:.4f}  vs  baseline {b['mae']:.4f}")
    print(f"Skill vs baseline  {metrics['skill_vs_baseline']:+.2%}  (positive = model beats the historical average)")
    print(f"Top-{c['k']} of {c['districts']} districts per 6h shift capture: model {c['model']:.1%} | baseline {c['baseline']:.1%} | random {c['random']:.1%}")
    print(f"Saved -> {config.MODEL_PATH} ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    run()
