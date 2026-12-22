"""Generate a SYNTHETIC crime file in the portal's format, for tests and offline demos.

!! This is NOT real data. Patterns here are invented. Never report results from it. !!
Real data: `make fetch`.
"""
from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

from larchive import config

CRIMES = {  # type: (weight, peak hour, description, location)
    "THEFT": (30, 14, ["OVER $500", "$500 AND UNDER", "RETAIL THEFT"], ["STREET", "RETAIL STORE", "PARKING LOT"]),
    "BATTERY": (20, 22, ["SIMPLE", "DOMESTIC BATTERY SIMPLE", "AGGRAVATED: HANDGUN"], ["STREET", "RESIDENCE", "APARTMENT"]),
    "CRIMINAL DAMAGE": (12, 2, ["TO VEHICLE", "TO PROPERTY"], ["STREET", "RESIDENCE", "PARKING LOT"]),
    "ASSAULT": (9, 21, ["SIMPLE", "AGGRAVATED: OTHER DANG WEAPON"], ["STREET", "RESIDENCE"]),
    "NARCOTICS": (8, 17, ["POSS: CANNABIS", "POSS: HEROIN(WHITE)"], ["STREET", "SIDEWALK"]),
    "ROBBERY": (6, 23, ["ARMED: HANDGUN", "STRONGARM - NO WEAPON"], ["STREET", "SIDEWALK", "CTA PLATFORM"]),
    "BURGLARY": (5, 11, ["FORCIBLE ENTRY", "UNLAWFUL ENTRY"], ["RESIDENCE", "APARTMENT"]),
    "MOTOR VEHICLE THEFT": (5, 1, ["AUTOMOBILE", "THEFT/RECOVERY: AUTOMOBILE"], ["STREET", "PARKING LOT"]),
    "WEAPONS VIOLATION": (3, 23, ["UNLAWFUL POSSESSION - HANDGUN"], ["STREET", "SIDEWALK"]),
    "HOMICIDE": (1, 1, ["FIRST DEGREE MURDER"], ["STREET", "RESIDENCE"]),
}
# district -> (lat, lon) centres, roughly spread over the city
DISTRICTS = {d: (41.66 + 0.0145 * (i // 4) * 2 % 0.36, -87.78 + 0.03 * (i % 4) * 1.6)
             for i, d in enumerate([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 14, 15, 16, 17, 18, 19, 20, 22, 24, 25])}


def generate(n: int = 60_000, seed: int = 7, start="2022-01-01", end="2024-12-31") -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    names = list(CRIMES)
    w = np.array([CRIMES[c][0] for c in names], float)
    types = rng.choice(names, n, p=w / w.sum())

    dist_ids = np.array(list(DISTRICTS))
    dist_w = rng.dirichlet(np.ones(len(dist_ids)) * 2)
    districts = rng.choice(dist_ids, n, p=dist_w)

    days = pd.date_range(start, end, freq="D")
    dates = rng.choice(days, n)
    peaks = np.array([CRIMES[t][1] for t in types])
    hours = np.round(rng.normal(peaks, 4)).astype(int) % 24
    minutes = rng.integers(0, 60, n)
    ts = pd.to_datetime(dates) + pd.to_timedelta(hours, "h") + pd.to_timedelta(minutes, "m")

    centres = np.array([DISTRICTS[d] for d in districts])
    lat = centres[:, 0] + rng.normal(0, 0.012, n)
    lon = centres[:, 1] + rng.normal(0, 0.012, n)

    desc = [rng.choice(CRIMES[t][2]) for t in types]
    loc = [rng.choice(CRIMES[t][3]) for t in types]
    beats = districts * 100 + rng.integers(1, 6, n)
    areas = (districts * 3 + rng.integers(0, 3, n)) % 77 + 1
    return pd.DataFrame({
        "Beat": beats, "Community Area": areas,
        "ID": np.arange(20_000_000, 20_000_000 + n), "Case Number": [f"SYN{i:07d}" for i in range(n)],
        "Date": ts.strftime("%m/%d/%Y %I:%M:%S %p"), "Primary Type": types, "Description": desc,
        "Location Description": loc, "Arrest": rng.random(n) < 0.15, "Domestic": rng.random(n) < 0.12,
        "District": districts, "Latitude": lat, "Longitude": lon,
    })


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--rows", type=int, default=60_000)
    ap.add_argument("--out", default=str(config.SAMPLE_CSV))
    a = ap.parse_args()
    generate(a.rows).to_csv(a.out, index=False)
    print(f"Wrote SYNTHETIC sample ({a.rows:,} rows) -> {a.out}  (not real data)")


if __name__ == "__main__":
    main()
