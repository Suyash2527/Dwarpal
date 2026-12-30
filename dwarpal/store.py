"""A thin database layer: SQLite on a laptop, PostgreSQL when DATABASE_URL is set."""

from __future__ import annotations

import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS audit (
        chain TEXT NOT NULL, seq INTEGER NOT NULL, body TEXT NOT NULL,
        prev TEXT NOT NULL, hash TEXT NOT NULL, PRIMARY KEY (chain, seq))""",
    """CREATE TABLE IF NOT EXISTS heads (
        chain TEXT PRIMARY KEY, seq INTEGER NOT NULL, hash TEXT NOT NULL, sig TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS approvals (
        id TEXT PRIMARY KEY, chain TEXT NOT NULL, call TEXT NOT NULL, digest TEXT NOT NULL,
        challenge TEXT NOT NULL, status TEXT NOT NULL, created DOUBLE PRECISION NOT NULL,
        expires DOUBLE PRECISION NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS passkeys (
        chain TEXT NOT NULL, cred_id TEXT NOT NULL, public_key TEXT NOT NULL,
        sign_count BIGINT NOT NULL, PRIMARY KEY (chain, cred_id))""",
    """CREATE TABLE IF NOT EXISTS enrolments (
        chain TEXT PRIMARY KEY, challenge TEXT NOT NULL, expires DOUBLE PRECISION NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS spend (
        day TEXT NOT NULL, scope TEXT NOT NULL, micros BIGINT NOT NULL, runs INTEGER NOT NULL,
        PRIMARY KEY (day, scope))""",
    # The next three are used when several servers share the work.
    """CREATE TABLE IF NOT EXISTS events (
        chain TEXT NOT NULL, n BIGINT NOT NULL, body TEXT NOT NULL, PRIMARY KEY (chain, n))""",
    """CREATE TABLE IF NOT EXISTS snapshots (
        chain TEXT PRIMARY KEY, version BIGINT NOT NULL, body TEXT NOT NULL, touched DOUBLE PRECISION NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS leases (
        chain TEXT PRIMARY KEY, owner TEXT NOT NULL, expires DOUBLE PRECISION NOT NULL)""",
]


class Store:
    def __init__(self, path: Path | None = None, url: str | None = None) -> None:
        self.url = url if url is not None else os.environ.get("DATABASE_URL", "")
        self._lock = threading.RLock()
        self.postgres = self.url.startswith(("postgres://", "postgresql://"))
        if self.postgres:
            import psycopg

            self._psycopg = psycopg
            self._conn: Any = self._connect()
            self._used = time.monotonic()
            self.name = "PostgreSQL"
        else:
            if path is None:
                raise ValueError("a file path is needed for SQLite")
            path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=FULL")
            self.name = "SQLite"
        with self.tx() as db:
            db.lock_chain("schema")  # two servers starting together would both try to create the tables
            for stmt in SCHEMA:
                db.execute(stmt)

    @contextmanager
    def tx(self) -> Iterator["Db"]:
        with self._lock:
            if self.postgres:
                self._wake()
                with self._conn.transaction():
                    yield Db(self._conn, True)
                self._used = time.monotonic()
            else:
                self._conn.execute("BEGIN IMMEDIATE")
                try:
                    yield Db(self._conn, False)
                except BaseException:
                    self._conn.execute("ROLLBACK")
                    raise
                self._conn.execute("COMMIT")

    def _connect(self) -> Any:
        # Prepared statements do not survive a connection pooler, so none are used.
        return self._psycopg.connect(self.url, autocommit=True, prepare_threshold=None, connect_timeout=10,
                                     keepalives_idle=30, tcp_user_timeout=10000)

    def _wake(self) -> None:
        """A database that went to sleep drops its connections without a word, so after a pause, ask first."""
        if not self._conn.closed and time.monotonic() - self._used > 20:
            try:
                self._conn.execute("SELECT 1")
            except self._psycopg.OperationalError:
                self._conn.close()
        if self._conn.closed:
            self._conn = self._connect()

    def close(self) -> None:
        self._conn.close()


class Db:
    def __init__(self, conn: Any, postgres: bool) -> None:
        self._conn, self._pg = conn, postgres

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> Any:
        return self._conn.execute(sql.replace("?", "%s") if self._pg else sql, params)

    def lock_chain(self, chain: str) -> None:
        """Serialise writers of one chain. SQLite already holds a write lock here."""
        if self._pg:
            self._conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (chain,))
