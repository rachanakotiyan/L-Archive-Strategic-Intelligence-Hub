"""Central configuration: every path and tunable lives here.

Override locations with environment variables (useful for Docker):
    LARCHIVE_HOME   project root (default: auto-detected)
    LARCHIVE_DB     path to the SQLite database
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(os.environ.get("LARCHIVE_HOME", Path(__file__).resolve().parents[2]))

DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
DB_DIR = DATA_DIR / "db"
SAMPLE_DIR = DATA_DIR / "sample"
MODELS_DIR = ROOT / "models"

RAW_CSV = RAW_DIR / "chicago_crimes.csv"
SAMPLE_CSV = SAMPLE_DIR / "chicago_crimes_synthetic.csv"
DB_PATH = Path(os.environ.get("LARCHIVE_DB", DB_DIR / "chicago_crime.db"))

MODEL_PATH = MODELS_DIR / "risk_model.joblib"
METRICS_PATH = MODELS_DIR / "metrics.json"

# City of Chicago open data portal: "Crimes - 2001 to Present"
SOCRATA_URL = "https://data.cityofchicago.org/resource/ijzp-q8t2.json"

# Rough bounding box of the city; coordinates outside it are data errors.
CHICAGO_BBOX = {"lat": (41.60, 42.05), "lon": (-87.95, -87.50)}

# Offence types treated as "violent / high-risk" by the risk model.
HIGH_RISK_CRIMES = [
    "BATTERY", "ROBBERY", "ASSAULT", "HOMICIDE", "WEAPONS VIOLATION",
    "CRIM SEXUAL ASSAULT", "CRIMINAL SEXUAL ASSAULT", "KIDNAPPING",
    "ARSON", "OFFENSE INVOLVING CHILDREN", "INTIMIDATION",
]

for _d in (RAW_DIR, DB_DIR, SAMPLE_DIR, MODELS_DIR):
    _d.mkdir(parents=True, exist_ok=True)
