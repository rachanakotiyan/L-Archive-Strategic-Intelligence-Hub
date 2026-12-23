"""In-memory data layer for the dashboard: loads once, answers every view's questions."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

from larchive import config
from larchive.analysis.emerging import emerging_activity
from larchive.reference import area_name


class DataStore:
    def __init__(self, db_path: Path | None = None):
        path = Path(db_path or config.DB_PATH)
        if not path.exists():
            raise FileNotFoundError(f"Database not found at {path}. Run `python lar.py db` first.")
        conn = sqlite3.connect(path)
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            cols = {r[1] for r in conn.execute("PRAGMA table_info(crime_incidents)")}
            self.has_area = "community_area" in cols
            area_sql = "c.community_area" if self.has_area else "NULL"
            join = "LEFT JOIN ai_hotspot_insights h ON c.incident_id = h.incident_id" if "ai_hotspot_insights" in tables else ""
            hot = "COALESCE(h.hotspot_cluster, -1)" if join else "-1"
            df = pd.read_sql_query(
                f"""SELECT c.incident_id, c.occurred_at, c.crime_type, c.district, {area_sql} AS community_area,
                           c.latitude, c.longitude, c.hour, c.day_of_week AS dow, {hot} AS hotspot
                    FROM crime_incidents c {join}""", conn)
            self.meta = pd.read_sql_query("SELECT * FROM meta", conn) if "meta" in tables else pd.DataFrame()
            opt = lambda t, q: pd.read_sql_query(q, conn) if t in tables else pd.DataFrame()
            self.hotspot_summary = opt("hotspot_summary", "SELECT * FROM hotspot_summary ORDER BY incidents DESC")
            self.hotspot_hourly = opt("hotspot_hourly", "SELECT * FROM hotspot_hourly")
            self.net_nodes = opt("network_nodes", "SELECT * FROM network_nodes")
            self.net_edges = opt("network_edges", "SELECT * FROM network_edges")
            self.keywords = opt("crime_type_keywords", "SELECT * FROM crime_type_keywords")
        finally:
            conn.close()

        df["occurred_at"] = pd.to_datetime(df["occurred_at"], format="%Y-%m-%d %H:%M:%S")
        df["date"] = df["occurred_at"].dt.floor("D")
        df["is_violent"] = df["crime_type"].isin(config.HIGH_RISK_CRIMES)
        df["community_area"] = pd.to_numeric(df["community_area"], errors="coerce")
        df["crime_type"] = df["crime_type"].astype("category")
        for c, t in (("hour", "int8"), ("dow", "int8"), ("hotspot", "int16"), ("district", "int16")):
            df[c] = df[c].astype(t)
        self.df = df
        self.last_day = df["date"].max() - pd.Timedelta(days=1)       # newest day may be partial
        self.first_day = df["date"].min()
        self.crime_types = sorted(df["crime_type"].cat.categories)

        v = df[df["is_violent"] & df["community_area"].notna() & (df["date"] <= self.last_day)]
        self.area_daily = (v.groupby(["community_area", "date"]).size().rename("n").reset_index()
                           .rename(columns={"community_area": "area"}))
        self.area_daily["area"] = self.area_daily["area"].astype(int)

    # ---- headline numbers -------------------------------------------------
    def _window(self, end: pd.Timestamp, days: int, violent_only: bool = False) -> pd.DataFrame:
        d = self.df
        m = (d["date"] > end - pd.Timedelta(days=days)) & (d["date"] <= end)
        return d[m & d["is_violent"]] if violent_only else d[m]

    def kpis(self, days: int = 30) -> dict:
        end = self.last_day
        cur_v, prev_v = self._window(end, days, True), self._window(end - pd.Timedelta(days=days), days, True)
        cur_a, prev_a = self._window(end, days), self._window(end - pd.Timedelta(days=days), days)
        pct = lambda c, p: (c / p - 1) if p else np.nan
        busiest = cur_v["community_area"].value_counts()
        return {
            "days": days, "violent": len(cur_v), "violent_change": pct(len(cur_v), len(prev_v)),
            "all": len(cur_a), "all_change": pct(len(cur_a), len(prev_a)),
            "busiest_area": area_name(busiest.index[0]) if len(busiest) else "n/a",
            "busiest_count": int(busiest.iloc[0]) if len(busiest) else 0,
            "hotspot_share": float((cur_a["hotspot"] >= 0).mean()) if len(cur_a) else 0.0,
            "n_hotspots": int(self.hotspot_summary.shape[0]),
        }

    def weekly(self, area: int | None = None, weeks: int = 52, violent_only: bool = True) -> pd.DataFrame:
        d = self.df[self.df["date"] <= self.last_day]
        if violent_only:
            d = d[d["is_violent"]]
        if area is not None:
            d = d[d["community_area"] == area]
        start = self.last_day - pd.Timedelta(weeks=weeks) + pd.Timedelta(days=1)
        d = d[d["date"] >= start]
        s = d.set_index("date").resample("W-SUN").size().rename("n").reset_index()
        return s.iloc[:-1] if len(s) and s["date"].iloc[-1] > self.last_day else s

    def crime_mix(self, days: int = 90, top: int = 10) -> pd.DataFrame:
        w = self._window(self.last_day, days)
        return w["crime_type"].value_counts().head(top).rename_axis("crime_type").reset_index(name="n")

    # ---- map --------------------------------------------------------------
    def map_sample(self, days: int | None, crimes: list[str] | None, hours: tuple[int, int], n: int = 15_000) -> pd.DataFrame:
        d = self.df
        if days:
            d = d[d["date"] > self.last_day - pd.Timedelta(days=days)]
        if crimes:
            d = d[d["crime_type"].isin(crimes)]
        d = d[(d["hour"] >= hours[0]) & (d["hour"] <= hours[1])]
        total = len(d)
        d = d.sample(n, random_state=1) if total > n else d
        return d.assign(total=total)

    # ---- typical risk ------------------------------------------------------
    def typical_heatmap(self, area: int | None) -> pd.DataFrame:
        """Average violent incidents per hour, by weekday x hour (matrix 7 x 24)."""
        d = self.df[self.df["is_violent"] & (self.df["date"] <= self.last_day)]
        if area is not None:
            d = d[d["community_area"] == area]
        days = pd.date_range(self.first_day, self.last_day)
        occurrences = pd.Series(days.dayofweek).value_counts().reindex(range(7)).to_numpy()
        m = d.groupby(["dow", "hour"]).size().unstack(fill_value=0).reindex(index=range(7), columns=range(24), fill_value=0)
        return m.div(occurrences, axis=0)

    def area_ranking(self, days: int = 365) -> pd.DataFrame:
        d = self.area_daily[self.area_daily["date"] > self.last_day - pd.Timedelta(days=days)]
        r = d.groupby("area")["n"].sum().rename("violent").reset_index()
        r["per_week"] = r["violent"] / (days / 7)
        r["name"] = r["area"].map(area_name)
        return r.sort_values("violent", ascending=False).reset_index(drop=True)

    def concentration(self, days: int = 365, top_frac: float = 0.2) -> float:
        r = self.area_ranking(days)
        k = max(1, round(top_frac * len(r)))
        return float(r["violent"].head(k).sum() / r["violent"].sum()) if len(r) else 0.0

    # ---- emerging ---------------------------------------------------------
    def emerging(self, window: int = 14, relative: bool = True) -> pd.DataFrame:
        out = emerging_activity(self.area_daily, self.last_day, window=window, relative_to_city=relative)
        out["name"] = out["area"].map(area_name)
        return out

    def area_series(self, area: int, days: int = 180) -> pd.DataFrame:
        d = self.area_daily[self.area_daily["area"] == area].set_index("date")["n"]
        idx = pd.date_range(self.last_day - pd.Timedelta(days=days - 1), self.last_day)
        return d.reindex(idx, fill_value=0).rename_axis("date").reset_index(name="n")

    # ---- patterns ---------------------------------------------------------
    def crime_hour_matrix(self, top: int = 10) -> pd.DataFrame:
        d = self.df[self.df["date"] > self.last_day - pd.Timedelta(days=365)]
        types = d["crime_type"].value_counts().head(top).index
        m = d[d["crime_type"].isin(types)].groupby(["crime_type", "hour"], observed=True).size().unstack(fill_value=0)
        m = m.reindex(index=types, columns=range(24), fill_value=0)
        return m.div(m.sum(axis=1), axis=0)
