"""Holds the loaded data and reloads it automatically when a refresh swaps in new files."""
from __future__ import annotations

import json
import logging
import threading

import pandas as pd

from larchive import config
from larchive.forecast import ModelMissing, RiskForecaster

from .data import DataStore

log = logging.getLogger("larchive.state")


class AppState:
    def __init__(self, store=None, forecaster=None, metrics=None, experiment=None, watch: bool = True):
        self.store, self.forecaster, self.metrics, self.experiment = store, forecaster, metrics or {}, experiment
        self.watch = watch
        self._lock = threading.Lock()
        self._sig = None
        if store is None:
            self._load()

    @property
    def ready(self) -> bool:
        return self.store is not None

    def _signature(self):
        sig = []
        for p in (config.DB_PATH, config.MODEL_PATH, config.METRICS_PATH, config.EXPERIMENT_PATH):
            try:
                sig.append(p.stat().st_mtime_ns)
            except OSError:
                sig.append(None)
        return tuple(sig)

    def _load(self) -> None:
        sig = self._signature()
        try:
            store = DataStore()
        except FileNotFoundError:
            self._sig = sig
            return
        try:
            forecaster = RiskForecaster.load()
        except ModelMissing:
            forecaster = None
        metrics = json.loads(config.METRICS_PATH.read_text()) if config.METRICS_PATH.exists() else {}
        experiment = pd.read_csv(config.EXPERIMENT_PATH) if config.EXPERIMENT_PATH.exists() else None
        self.store, self.forecaster, self.metrics, self.experiment = store, forecaster, metrics, experiment
        self._sig = sig
        log.info("data loaded: %s incidents through %s", f"{len(store.df):,}", store.last_day.date())

    def refresh_if_changed(self, wait: bool = False) -> None:
        """Notice new files and reload. Runs in a background thread so requests (and health checks) never block;
        until it finishes, the previous data keeps being served. wait=True runs it inline (tests)."""
        if not self.watch or self._signature() == self._sig:
            return
        if not self._lock.acquire(blocking=False):        # a reload is already running
            return

        def work():
            try:
                if self._signature() != self._sig:
                    log.info("new data detected; reloading")
                    self._load()
            except Exception:
                log.exception("reload failed; continuing with previous data")
                self._sig = self._signature()             # retry only when the files change again
            finally:
                self._lock.release()

        if wait:
            work()
        else:
            threading.Thread(target=work, daemon=True, name="larchive-reload").start()
