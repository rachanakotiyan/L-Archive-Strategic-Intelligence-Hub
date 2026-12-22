"""Download real crime records from the City of Chicago open-data portal.

Usage:
    python -m larchive.data.fetch --since 2022-01-01 --max-rows 500000

Set SOCRATA_APP_TOKEN (free, from the portal) to avoid rate limiting.
Only rows with coordinates are requested. Output: data/raw/chicago_crimes.csv
"""
from __future__ import annotations

import argparse
import csv
import os
import time

import requests

from larchive import config

FIELDS = [
    "id", "case_number", "date", "block", "iucr", "primary_type", "description",
    "location_description", "arrest", "domestic", "beat", "district", "ward",
    "community_area", "fbi_code", "year", "latitude", "longitude",
]
PAGE = 50_000


def _get(session: requests.Session, params: dict, retries: int = 5) -> list[dict]:
    for attempt in range(retries):
        try:
            resp = session.get(config.SOCRATA_URL, params=params, timeout=90)
            resp.raise_for_status()
            return resp.json()
        except requests.RequestException as exc:
            wait = 2 ** attempt
            print(f"  request failed ({exc}); retrying in {wait}s")
            time.sleep(wait)
    raise RuntimeError("Chicago data portal kept failing; try again later.")


def fetch(since: str, max_rows: int, out: str) -> int:
    session = requests.Session()
    token = os.environ.get("SOCRATA_APP_TOKEN")
    if token:
        session.headers["X-App-Token"] = token

    written = 0
    with open(out, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        offset = 0
        while written < max_rows:
            batch = _get(session, {
                "$select": ",".join(FIELDS),
                "$where": f"date >= '{since}T00:00:00' AND latitude IS NOT NULL AND district IS NOT NULL",
                "$order": "date, id",
                "$limit": min(PAGE, max_rows - written),
                "$offset": offset,
            })
            if not batch:
                break
            writer.writerows(batch)
            written += len(batch)
            offset += len(batch)
            print(f"  downloaded {written:,} rows")
    return written


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--since", default="2022-01-01", help="earliest incident date (YYYY-MM-DD)")
    ap.add_argument("--max-rows", type=int, default=500_000)
    ap.add_argument("--out", default=str(config.RAW_CSV))
    args = ap.parse_args()
    print(f"Fetching Chicago crimes since {args.since} (max {args.max_rows:,})...")
    n = fetch(args.since, args.max_rows, args.out)
    print(f"Done: {n:,} rows -> {args.out}")


if __name__ == "__main__":
    main()
