"""Serving layer: load the trained bundle and answer risk questions.

Used by the dashboard now and by an HTTP API later; keeps model details out of the UI.
Risk levels are RELATIVE to the city's own history (percentiles of predicted rate),
not absolute probabilities of any specific crime.
"""
from __future__ import annotations

from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from scipy.stats import poisson

from larchive import config


class ModelMissing(RuntimeError):
    pass


class RiskForecaster:
    def __init__(self, bundle: dict):
        self.b = bundle
        self.features = bundle["features"]
        self.district_map = bundle["district_map"]
        self.rates = bundle["latest_rates"]
        self.q = bundle["lambda_quantiles"]

    @classmethod
    def load(cls, path: Path | None = None) -> "RiskForecaster":
        path = Path(path or config.MODEL_PATH)
        if not path.exists():
            raise ModelMissing(f"No trained model at {path}. Run `python lar.py train` first.")
        return cls(joblib.load(path))

    @property
    def districts(self) -> list[int]:
        return sorted(self.district_map)

    @property
    def trained_through(self) -> str:
        return self.b["trained_through"]

    def _frame(self, districts, hours, dow: int, month: int) -> pd.DataFrame:
        rows = [{"dist_code": self.district_map[int(d)], "hour": int(h), "dow": dow, "month": month,
                 **self.rates[int(d)]} for d, h in zip(districts, hours)]
        return pd.DataFrame(rows)[self.features]

    def rate(self, districts, hours, dow: int, month: int) -> np.ndarray:
        return np.clip(self.b["model"].predict(self._frame(districts, hours, dow, month)), 0, None)

    def level(self, lam: float) -> str:
        return "LOW" if lam < self.q["p50"] else "ELEVATED" if lam < self.q["p90"] else "HIGH"

    def assess(self, district: int, hour: int, dow: int, month: int) -> dict:
        lam = float(self.rate([district], [hour], dow, month)[0])
        lo, hi = poisson.interval(0.8, lam)
        return {"district": int(district), "hour": int(hour), "expected_incidents": lam,
                "prob_at_least_one": float(1 - np.exp(-lam)), "range_80": (int(lo), int(hi)),
                "level": self.level(lam)}

    def heatmap(self, dow: int, month: int) -> pd.DataFrame:
        """Districts x 24 hours matrix of expected violent incidents."""
        ds = [d for d in self.districts for _ in range(24)]
        hs = list(range(24)) * len(self.districts)
        lam = self.rate(ds, hs, dow, month).reshape(len(self.districts), 24)
        return pd.DataFrame(lam, index=self.districts, columns=range(24))
