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

def _env_bool(name: str, default: bool) -> bool:
    v = os.environ.get(name)
    return default if v is None else v.strip().lower() in {"1", "true", "yes", "on"}


# --- Phase 4: deployment, security, operations (read at call time so tests can override) ---
ENV = os.environ.get("LARCHIVE_ENV", "development")              # "production" turns on strict startup checks
LOG_LEVEL = os.environ.get("LARCHIVE_LOG_LEVEL", "INFO")
LOG_FORMAT = os.environ.get("LARCHIVE_LOG_FORMAT", "text")       # "json" for log aggregators
AUTH = os.environ.get("LARCHIVE_AUTH", "none")                   # none | local | package.module:ClassName
ALLOW_NO_AUTH = _env_bool("LARCHIVE_ALLOW_NO_AUTH", False)       # explicit opt-out in production
SECRET_KEY = os.environ.get("LARCHIVE_SECRET_KEY", "")           # signs session cookies (>=16 chars in production)
SESSION_HOURS = float(os.environ.get("LARCHIVE_SESSION_HOURS", "8"))
COOKIE_SECURE = _env_bool("LARCHIVE_COOKIE_SECURE", ENV == "production")   # needs HTTPS; 0 only for local http tests
TRUST_PROXY = _env_bool("LARCHIVE_TRUST_PROXY", False)           # behind nginx/Caddy/ALB: trust X-Forwarded-*
AUDIT_DB = Path(os.environ.get("LARCHIVE_AUDIT_DB", DATA_DIR / "audit" / "audit.db"))
USERS_PATH = Path(os.environ.get("LARCHIVE_USERS", DATA_DIR / "auth" / "users.json"))
EXPERIMENT_PATH = MODELS_DIR / "experiment_results.csv"
REFRESH_YEARS = float(os.environ.get("LARCHIVE_REFRESH_YEARS", "3"))
DEMO = _env_bool("LARCHIVE_DEMO", False)                         # public portfolio demo: shows a banner
GUEST_ROLE = os.environ.get("LARCHIVE_GUEST_ROLE", "analyst")    # role for LARCHIVE_AUTH=guest (viewer or analyst)
AUDIT_ENABLED = _env_bool("LARCHIVE_AUDIT", True)                # guest mode turns this off: no visitor IPs are stored

# Basemap for maps. 'carto-darkmatter' needs internet; use 'white-bg' on restricted networks.
MAP_STYLE = os.environ.get("LARCHIVE_MAP_STYLE", "carto-darkmatter")

# --- Phase 2: forecasting / hotspot settings ---
TEST_DAYS = 60                 # most recent days held out for honest evaluation
TOP_K_DISTRICTS = 5            # "patrol the top-k districts per shift" metric
MIN_DISTRICT_INCIDENTS = 500   # ignore stray district codes with almost no data
HOTSPOT_CELL_M = 250           # grid cell size for density hotspots (metres)
HOTSPOT_PERCENTILE = 95        # cells above this density percentile are "hot"
HOTSPOT_RECENT_DAYS = 365      # density measured over this recent window
MIN_HOTSPOT_CELLS = 3          # smaller clumps are treated as noise

for _d in (RAW_DIR, DB_DIR, SAMPLE_DIR, MODELS_DIR):
    _d.mkdir(parents=True, exist_ok=True)
