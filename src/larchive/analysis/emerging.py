"""Emerging-activity detection: which areas are running unusually hot RIGHT NOW?

For each area, the last `window` days of violent incidents are compared with what that
area's own recent level (the `baseline_days` before the window) would predict. A Poisson
test gives a p-value; Benjamini-Hochberg correction across all areas controls false alarms
(otherwise ~1 in 20 areas would be flagged by chance every time).

relative_to_city=True additionally scales expectations by the city-wide change, so a
citywide summer rise doesn't flag every area; only areas rising MORE than the city do.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import poisson

MIN_OBSERVED = 5      # ignore tiny counts
MIN_RATIO_UP = 1.25
MAX_RATIO_DOWN = 0.80
ALPHA = 0.05


def benjamini_hochberg(p: np.ndarray) -> np.ndarray:
    p = np.asarray(p, float)
    n = len(p)
    order = np.argsort(p)
    ranked = p[order] * n / (np.arange(n) + 1)
    q = np.minimum.accumulate(ranked[::-1])[::-1]
    out = np.empty(n)
    out[order] = np.clip(q, 0, 1)
    return out


def emerging_activity(daily: pd.DataFrame, end: pd.Timestamp, window: int = 14, baseline_days: int = 90,
                      relative_to_city: bool = True) -> pd.DataFrame:
    """daily: columns area, date (Timestamp, day), n. `end` = last full day included in the window."""
    end = pd.Timestamp(end).normalize()
    w0 = end - pd.Timedelta(days=window - 1)
    b0, b1 = w0 - pd.Timedelta(days=baseline_days), w0 - pd.Timedelta(days=1)

    obs = daily[(daily["date"] >= w0) & (daily["date"] <= end)].groupby("area")["n"].sum()
    base = daily[(daily["date"] >= b0) & (daily["date"] <= b1)].groupby("area")["n"].sum()
    out = pd.DataFrame({"observed": obs, "baseline": base}).fillna(0).rename_axis("area").reset_index()
    out["expected"] = out["baseline"] / baseline_days * window

    city_ratio = 1.0
    if relative_to_city and out["expected"].sum() > 0:
        city_ratio = out["observed"].sum() / out["expected"].sum()
        out["expected"] = out["expected"] * city_ratio
    out["expected"] = out["expected"].clip(lower=0.05)

    out["ratio"] = out["observed"] / out["expected"]
    out["z"] = (out["observed"] - out["expected"]) / np.sqrt(out["expected"])
    out["p_up"] = poisson.sf(out["observed"] - 1, out["expected"])
    out["p_down"] = poisson.cdf(out["observed"], out["expected"])
    out["q_up"] = benjamini_hochberg(out["p_up"].to_numpy())
    out["q_down"] = benjamini_hochberg(out["p_down"].to_numpy())

    up = (out["q_up"] < ALPHA) & (out["observed"] >= MIN_OBSERVED) & (out["ratio"] >= MIN_RATIO_UP)
    down = (out["q_down"] < ALPHA) & (out["ratio"] <= MAX_RATIO_DOWN)
    out["status"] = np.where(up, "EMERGING", np.where(down, "DECLINING", "NORMAL"))
    out.attrs["city_ratio"] = float(city_ratio)
    out.attrs["window"] = (w0, end)
    return out.sort_values(["z"], ascending=False).reset_index(drop=True)
