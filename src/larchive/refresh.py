"""Refresh pipeline: fetch -> clean -> analyse -> train, swapping results in ATOMICALLY.

Everything is built beside the live files and renamed into place only if every step
succeeds, so a failed download or crash never leaves the dashboard with half-built data.
The dashboard notices the new files by itself and reloads; no restart needed.

    python lar.py refresh                      # one run
    python lar.py refresh --loop --every-hours 24
"""
from __future__ import annotations

import argparse
import logging
import os
import time
from datetime import date, timedelta
from pathlib import Path

from larchive import config, logging_conf
from larchive.analysis import hotspots, keywords, patterns, risk_model
from larchive.data import build_db, fetch

log = logging.getLogger("larchive.refresh")
STALE_LOCK_S = 6 * 3600


class RefreshBusy(RuntimeError):
    pass


class _Lock:
    def __init__(self):
        self.path = config.DB_PATH.with_name(".refresh.lock")

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists() and time.time() - self.path.stat().st_mtime > STALE_LOCK_S:
            self.path.unlink()                                   # crashed run left it behind
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            raise RefreshBusy("Another refresh is already running.")
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return self

    def __exit__(self, *exc):
        self.path.unlink(missing_ok=True)


def refresh(years: float | None = None, source_csv: Path | None = None, skip_fetch: bool = False) -> None:
    years = years or config.REFRESH_YEARS
    live_db = Path(config.DB_PATH)
    new_db = live_db.with_name(live_db.name + ".new")
    t0 = time.time()
    with _Lock():
        try:
            if source_csv is None:
                source_csv = config.RAW_CSV
                if not skip_fetch:
                    since = (date.today() - timedelta(days=int(365 * years))).isoformat()
                    tmp_csv = source_csv.with_name(source_csv.name + ".new")
                    log.info("fetching incidents since %s", since)
                    n = fetch.fetch(since, 3_000_000, str(tmp_csv))
                    if n == 0:
                        raise RuntimeError("The portal returned no rows; keeping existing data.")
                    os.replace(tmp_csv, source_csv)
            if not Path(source_csv).exists():
                raise FileNotFoundError(f"{source_csv} not found")

            new_db.unlink(missing_ok=True)
            log.info("cleaning and loading %s", source_csv)
            report = build_db.build(Path(source_csv), new_db)
            log.info("rows kept: %s (dropped: %s)", report["rows_out"],
                     {k: v for k, v in report.items() if k.startswith("dropped")})

            config.DB_PATH = new_db            # run the analyses against the NEW database
            try:
                for step in (hotspots, keywords, patterns, risk_model):
                    log.info("running %s", step.__name__.rsplit(".", 1)[-1])
                    step.run()
            finally:
                config.DB_PATH = live_db
            os.replace(new_db, live_db)        # the swap: one atomic rename
            log.info("refresh complete in %.0fs", time.time() - t0)
        except Exception:
            new_db.unlink(missing_ok=True)
            log.exception("refresh FAILED; existing data left untouched")
            raise


def main() -> None:
    logging_conf.setup()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--years", type=float, default=None, help=f"history to download (default {config.REFRESH_YEARS})")
    ap.add_argument("--source", type=Path, default=None, help="use this CSV instead of downloading")
    ap.add_argument("--skip-fetch", action="store_true", help="rebuild from the existing data/raw CSV")
    ap.add_argument("--loop", action="store_true", help="keep running, refreshing on a schedule")
    ap.add_argument("--every-hours", type=float, default=24)
    ap.add_argument("--delay-first", action="store_true", help="with --loop: wait one interval before the first run")
    a = ap.parse_args()
    if a.loop and a.delay_first:
        time.sleep(a.every_hours * 3600)
    while True:
        try:
            refresh(a.years, a.source, a.skip_fetch)
        except RefreshBusy as exc:
            log.warning("%s", exc)
        except Exception:
            if not a.loop:
                raise SystemExit(1)
        if not a.loop:
            return
        log.info("next refresh in %.1f hours", a.every_hours)
        time.sleep(a.every_hours * 3600)


if __name__ == "__main__":
    main()
