"""Phase 2b: which forecast setup, if any, genuinely beats the historical-average baseline?

Compares, on a held-out recent window (never seen in training):
  geography   district | community_area | beat
  resolution  hourly | 6-hour shift | daily
  features    base (calendar + trailing activity) | extended (+ last 3 days, same slot last
              week, US federal holidays)

All features are known the day before (forecast horizon = next day); nothing from the
day being predicted leaks in. Each result carries a 95% bootstrap interval (resampling
test days), so a "gain" that is just noise is labelled as such.

    python lar.py experiment [--years 3] [--thorough] [--test-days 60]
"""
from __future__ import annotations

import argparse
import time

import numpy as np
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar
from sklearn.ensemble import HistGradientBoostingRegressor

from larchive import config, db

STEP_HOURS = {"1h": 1, "6h": 6, "1D": 24}
RES_LABEL = {"1h": "hourly", "6h": "6h shift", "1D": "daily"}
DEFAULT_CONFIGS = [("district", "1h"), ("district", "6h"), ("district", "1D"),
                   ("community_area", "6h"), ("community_area", "1D"),
                   ("beat", "6h"), ("beat", "1D")]
THOROUGH_EXTRA = [("community_area", "1h")]
BASE_FEATURES = ["bin", "dow", "month", "v7", "v28", "a28", "v90"]
EXT_FEATURES = ["r3", "lw", "holiday"]
CAPTURE_FRACTION = 0.20      # "patrol the top 20% of areas per shift"
USEFUL_SKILL = 0.02


def make_grid(df: pd.DataFrame, unit: str, freq: str, violent: list[str], min_incidents: int) -> pd.DataFrame | None:
    """Complete (unit x time-bin) table of counts, zeros included, last partial day dropped."""
    d = df[[unit, "occurred_at", "crime_type"]].copy()
    d[unit] = pd.to_numeric(d[unit], errors="coerce")
    d = d.dropna()
    d[unit] = d[unit].astype(int)
    ts = pd.to_datetime(d["occurred_at"], format="%Y-%m-%d %H:%M:%S")
    d["slot"] = ts.dt.floor(freq)
    d["is_v"] = d["crime_type"].isin(violent)

    counts = d.groupby(unit).size()
    units = sorted(counts[counts >= min_incidents].index)
    if not units:
        return None
    start, end = ts.min().floor("D"), ts.max().floor("D")
    d = d[d[unit].isin(units) & (d["slot"] >= start) & (d["slot"] < end)]
    slots = pd.date_range(start, end, freq=freq, inclusive="left")

    g = d.groupby([unit, "slot"]).agg(n_all=("is_v", "size"), n_violent=("is_v", "sum"))
    g.index.names = ["unit", "slot"]
    full = pd.MultiIndex.from_product([units, slots], names=["unit", "slot"])
    grid = g.reindex(full, fill_value=0).reset_index()
    grid["n_violent"] = grid["n_violent"].astype(float)
    return grid


def add_features(grid: pd.DataFrame, unit_map: dict, step_h: int, extended: bool) -> pd.DataFrame:
    g = grid.copy()
    g["date"] = g["slot"].dt.floor("D")
    daily = g.groupby(["unit", "date"])[["n_violent", "n_all"]].sum().reset_index().sort_values(["unit", "date"])

    def roll(col, w, mp):  # trailing mean over PREVIOUS days only
        return daily.groupby("unit")[col].transform(lambda s: s.rolling(w, min_periods=mp).mean().shift(1))

    daily["v7"], daily["v28"] = roll("n_violent", 7, 7), roll("n_violent", 28, 7)
    daily["a28"], daily["v90"] = roll("n_all", 28, 7), roll("n_violent", 90, 7)
    cols = ["unit", "date", "v7", "v28", "a28", "v90"]
    if extended:
        daily["r3"] = roll("n_violent", 3, 3)
        cols.append("r3")
    g = g.merge(daily[cols], on=["unit", "date"], how="left")

    g["bin"] = g["slot"].dt.hour // step_h
    g["dow"] = g["slot"].dt.day_of_week
    g["month"] = g["slot"].dt.month
    g["unit_code"] = g["unit"].map(unit_map)
    need = BASE_FEATURES[3:]
    if extended:
        g["lw"] = g.groupby("unit")["n_violent"].shift(7 * 24 // step_h)   # same slot, one week earlier
        hol = USFederalHolidayCalendar().holidays(g["date"].min(), g["date"].max())
        g["holiday"] = g["date"].isin(hol).astype(int)
        need = need + ["r3", "lw"]
    return g.dropna(subset=need).reset_index(drop=True)


def poisson_dev(y: np.ndarray, mu: np.ndarray) -> np.ndarray:
    mu = np.clip(mu, 1e-6, None)
    ylogy = np.where(y > 0, y * np.log(np.where(y > 0, y, 1.0) / mu), 0.0)
    return 2 * (ylogy - (y - mu))


def skill_ci(y, pred, base, dates, n_boot: int = 300, seed: int = 0):
    """Skill = 1 - deviance(model)/deviance(baseline), with a bootstrap CI over test days."""
    codes = pd.factorize(dates)[0]
    nd = codes.max() + 1
    sm = np.bincount(codes, weights=poisson_dev(y, pred), minlength=nd)
    sb = np.bincount(codes, weights=poisson_dev(y, base), minlength=nd)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, nd, (n_boot, nd))
    boots = 1 - sm[idx].sum(1) / sb[idx].sum(1)
    lo, hi = np.percentile(boots, [2.5, 97.5])
    return float(1 - sm.sum() / sb.sum()), float(lo), float(hi)


def baseline_rate(train: pd.DataFrame, test: pd.DataFrame) -> np.ndarray:
    b3 = train.groupby(["unit", "bin", "dow"])["n_violent"].mean().rename("b3")
    b2 = train.groupby(["unit", "bin"])["n_violent"].mean().rename("b2")
    t = test.join(b3, on=["unit", "bin", "dow"]).join(b2, on=["unit", "bin"])
    return t["b3"].fillna(t["b2"]).fillna(train["n_violent"].mean()).to_numpy()


def capture(t: pd.DataFrame, col: str, k: int) -> float:
    agg = t.groupby(["date", "block", "unit"]).agg(pred=(col, "sum"), actual=("n_violent", "sum")).reset_index()
    agg["rank"] = agg.groupby(["date", "block"])["pred"].rank(method="first", ascending=False)
    return float(agg.loc[agg["rank"] <= k, "actual"].sum() / max(agg["actual"].sum(), 1))


def verdict(skill: float, lo: float, hi: float = 1.0) -> str:
    if lo > 0 and skill >= USEFUL_SKILL:
        return "USEFUL"
    if lo > 0:
        return "marginal"
    return "worse" if hi < 0 else "no gain"


def evaluate(grid: pd.DataFrame, step_h: int, extended: bool, test_days: int) -> dict | None:
    unit_map = {u: i for i, u in enumerate(sorted(grid["unit"].unique()))}
    data = add_features(grid, unit_map, step_h, extended)
    last = data["date"].max()
    test_start = last - pd.Timedelta(days=test_days - 1)
    train, test = data[data["date"] < test_start], data[data["date"] >= test_start]
    if train.empty or test.empty:
        return None

    feats = BASE_FEATURES + (["unit_code"] if len(unit_map) <= 255 else []) + (EXT_FEATURES if extended else [])
    cat = [feats.index("unit_code")] if "unit_code" in feats else None
    model = HistGradientBoostingRegressor(
        loss="poisson", max_iter=250, learning_rate=0.06, max_leaf_nodes=31, min_samples_leaf=200,
        l2_regularization=1.0, categorical_features=cat, early_stopping=False, random_state=42,
    ).fit(train[feats], train["n_violent"])

    y = test["n_violent"].to_numpy()
    pred = np.clip(model.predict(test[feats]), 1e-6, None)
    base = np.clip(baseline_rate(train, test), 1e-6, None)
    skill, lo, hi = skill_ci(y, pred, base, test["date"].to_numpy())

    t = test.assign(pred=pred, base=base, block=test["slot"].dt.hour // 6)
    n_units = len(unit_map)
    k = max(1, round(CAPTURE_FRACTION * n_units))
    return {"units": n_units, "test_cells": len(test), "mean_per_cell": float(y.mean()),
            "zero_share": float((y == 0).mean()), "skill": skill, "ci_lo": lo, "ci_hi": hi,
            "cap_model": capture(t, "pred", k), "cap_base": capture(t, "base", k),
            "cap_random": k / n_units, "verdict": verdict(skill, lo, hi)}


def run_experiments(df: pd.DataFrame, configs: list[tuple[str, str]], violent: list[str],
                    test_days: int, min_incidents: dict[str, int] | None = None, log=print) -> pd.DataFrame:
    rows = []
    for unit, freq in configs:
        if unit not in df.columns:
            log(f"- skipping {unit}: column not in database (rebuild with `python lar.py db` from a fresh fetch)")
            continue
        t0 = time.time()
        floor = (min_incidents or {}).get(unit, 500 if unit == "district" else 200)
        grid = make_grid(df, unit, freq, violent, floor)
        if grid is None:
            log(f"- skipping {unit}/{freq}: no unit has {floor}+ incidents")
            continue
        for extended in (False, True):
            r = evaluate(grid, STEP_HOURS[freq], extended, test_days)
            if r is None:
                log(f"- skipping {unit}/{freq}: not enough history")
                continue
            rows.append({"geography": unit, "resolution": RES_LABEL[freq],
                         "features": "extended" if extended else "base", **r})
        log(f"  done {unit} / {RES_LABEL[freq]} ({time.time() - t0:.0f}s)")
    return pd.DataFrame(rows)


def format_table(res: pd.DataFrame) -> str:
    out = pd.DataFrame({
        "geography": res["geography"], "resolution": res["resolution"], "features": res["features"],
        "areas": res["units"], "avg/cell": res["mean_per_cell"].map("{:.2f}".format),
        "skill": res["skill"].map("{:+.1%}".format),
        "95% CI": [f"[{a:+.1%}, {b:+.1%}]" for a, b in zip(res["ci_lo"], res["ci_hi"])],
        "capture model/base/random": [f"{m:.1%} / {b:.1%} / {r:.1%}" for m, b, r in
                                      zip(res["cap_model"], res["cap_base"], res["cap_random"])],
        "verdict": res["verdict"],
    })
    return out.to_string(index=False)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--years", type=float, default=None, help="use only the most recent N years (faster)")
    ap.add_argument("--thorough", action="store_true", help="also test hourly community areas (slow, memory heavy)")
    ap.add_argument("--test-days", type=int, default=config.TEST_DAYS)
    a = ap.parse_args()

    with db.connect() as conn:
        have = {r[1] for r in conn.execute("PRAGMA table_info(crime_incidents)")}
    cols = ["district", "occurred_at", "crime_type"] + [c for c in ("community_area", "beat") if c in have]
    print("Loading incidents ...")
    df = db.read_sql(f"SELECT {', '.join(cols)} FROM crime_incidents")
    if a.years:
        cutoff = pd.to_datetime(df["occurred_at"]).max() - pd.Timedelta(days=365 * a.years)
        df = df[pd.to_datetime(df["occurred_at"]) >= cutoff]
    print(f"{len(df):,} incidents. Running experiments (a few minutes) ...")

    res = run_experiments(df, DEFAULT_CONFIGS + (THOROUGH_EXTRA if a.thorough else []),
                          config.HIGH_RISK_CRIMES, a.test_days)
    if res.empty:
        raise SystemExit("No experiments could run.")
    out = config.MODELS_DIR / "experiment_results.csv"
    res.to_csv(out, index=False)

    print(f"\n=== RESULTS: last {a.test_days} days held out. skill = gain over the historical-average baseline ===")
    print(format_table(res))
    print(f"\nverdict: USEFUL = skill >= {USEFUL_SKILL:.0%} and the 95% CI excludes 0; marginal = CI excludes 0 but gain is small;"
          " no gain = indistinguishable from the baseline; worse = significantly below the baseline.")
    print(f"capture = share of violent incidents inside the top {CAPTURE_FRACTION:.0%} of areas per 6h shift.")
    useful = res[res["verdict"] == "USEFUL"].sort_values("skill", ascending=False)
    if useful.empty:
        print("\nConclusion: no setup clearly beats the historical average. Present forecasts as 'typical patterns'.")
    else:
        b = useful.iloc[0]
        print(f"\nBest setup: {b['geography']} / {b['resolution']} / {b['features']} features "
              f"(skill {b['skill']:+.1%}, CI [{b['ci_lo']:+.1%}, {b['ci_hi']:+.1%}]).")
    print(f"Saved -> {out}")


if __name__ == "__main__":
    main()
