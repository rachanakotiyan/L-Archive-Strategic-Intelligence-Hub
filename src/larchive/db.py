"""Tiny SQLite helpers so no script opens connections by hand."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import pandas as pd

from larchive import config


class DatabaseMissing(RuntimeError):
    pass


@contextmanager
def connect(path: Path | None = None, *, must_exist: bool = True) -> Iterator[sqlite3.Connection]:
    path = Path(path or config.DB_PATH)
    if must_exist and not path.exists():
        raise DatabaseMissing(
            f"Database not found at {path}. Build it first: `make db` (or `make demo`)."
        )
    conn = sqlite3.connect(path)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def read_sql(query: str, params: tuple | dict = (), path: Path | None = None) -> pd.DataFrame:
    with connect(path) as conn:
        return pd.read_sql_query(query, conn, params=params)
