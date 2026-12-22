"""Clean a raw Chicago crimes CSV and load it into SQLite.

Accepts both the portal's CSV-export headers ("Primary Type", "Date") and the
API's snake_case headers (primary_type, date).

Usage:
    python -m larchive.data.build_db                 # uses data/raw/chicago_crimes.csv
    python -m larchive.data.build_db --source data/sample/chicago_crimes_synthetic.csv
"""
from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from larchive import config

COLUMN_MAP = {
    "id": "incident_id", "case_number": "case_number", "date": "occurred_at",
    "primary_type": "crime_type", "description": "description",
    "location_description": "location_description", "arrest": "arrest",
    "domestic": "domestic", "beat": "beat", "district": "district", "ward": "ward",
    "community_area": "community_area", "latitude": "latitude", "longitude": "longitude",
}
DERIVED_TABLES = [
    "ai_hotspot_insights", "hotspot_centers", "hotspot_summary", "hotspot_hourly", "crime_type_keywords",
    "network_nodes", "network_edges",
]


def _to_bool(s: pd.Series) -> pd.Series:
    return s.astype(str).str.strip().str.lower().isin({"true", "1", "t", "yes"}).astype(int)


def clean(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    df = df.copy()
    df.columns = [c.strip().lower().replace(" ", "_") for c in df.columns]
    missing = {"id", "date", "primary_type", "district", "latitude", "longitude"} - set(df.columns)
    if missing:
        raise ValueError(f"Source file is missing required columns: {sorted(missing)}")

    df = df[[c for c in COLUMN_MAP if c in df.columns]].rename(columns=COLUMN_MAP)
    report = {"rows_in": len(df)}

    for col in ("latitude", "longitude", "district", "incident_id"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["occurred_at"] = pd.to_datetime(df["occurred_at"], format="mixed", errors="coerce")

    required = ["incident_id", "occurred_at", "crime_type", "district", "latitude", "longitude"]
    before = len(df)
    df = df.dropna(subset=required)
    report["dropped_missing"] = before - len(df)

    lat0, lat1 = config.CHICAGO_BBOX["lat"]
    lon0, lon1 = config.CHICAGO_BBOX["lon"]
    before = len(df)
    df = df[df["latitude"].between(lat0, lat1) & df["longitude"].between(lon0, lon1)]
    report["dropped_out_of_bounds"] = before - len(df)

    before = len(df)
    df = df.drop_duplicates(subset="incident_id")
    report["dropped_duplicates"] = before - len(df)

    df["incident_id"] = df["incident_id"].astype("int64")
    df["district"] = df["district"].astype(int)
    df["crime_type"] = df["crime_type"].astype(str).str.strip().str.upper()
    for col in ("description", "location_description"):
        df[col] = df.get(col, pd.Series("", index=df.index)).fillna("").astype(str).str.strip().str.upper()
    for col in ("arrest", "domestic"):
        if col in df:
            df[col] = _to_bool(df[col])

    df["year"] = df["occurred_at"].dt.year
    df["month"] = df["occurred_at"].dt.month
    df["day_of_week"] = df["occurred_at"].dt.day_of_week
    df["hour"] = df["occurred_at"].dt.hour
    df["occurred_at"] = df["occurred_at"].dt.strftime("%Y-%m-%d %H:%M:%S")

    report["rows_out"] = len(df)
    return df.reset_index(drop=True), report


def build(source: Path, db_path: Path) -> dict:
    raw = pd.read_csv(source, low_memory=False)
    df, report = clean(raw)
    if df.empty:
        raise SystemExit("No usable rows after cleaning; check the source file.")

    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        for t in DERIVED_TABLES:
            conn.execute(f"DROP TABLE IF EXISTS {t}")
        df.to_sql("crime_incidents", conn, if_exists="replace", index=False, chunksize=50_000)
        for col in ("occurred_at", "district", "crime_type", "incident_id"):
            conn.execute(f"CREATE INDEX IF NOT EXISTS idx_ci_{col} ON crime_incidents({col})")
        meta = pd.DataFrame([{
            "source_file": source.name,
            "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "rows": len(df),
            "first_incident": df["occurred_at"].min(),
            "last_incident": df["occurred_at"].max(),
        }])
        meta.to_sql("meta", conn, if_exists="replace", index=False)
        conn.commit()
    finally:
        conn.close()
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default=str(config.RAW_CSV))
    ap.add_argument("--db", default=str(config.DB_PATH))
    args = ap.parse_args()
    src = Path(args.source)
    if not src.exists():
        raise SystemExit(f"{src} not found. Run `make fetch` for real data or `make sample` for demo data.")
    print(f"Building {args.db} from {src} ...")
    r = build(src, Path(args.db))
    print("Data quality report:")
    for k, v in r.items():
        print(f"  {k:24s} {v:,}")


if __name__ == "__main__":
    main()
