"""db.py — lapisan database ganda: SQLite (lokal) atau PostgreSQL/Supabase.

Dipilih otomatis lewat env DATABASE_URL:
  - DATABASE_URL kosong  -> SQLite (maintenance.db)
  - DATABASE_URL terisi   -> PostgreSQL (mis. Supabase pooler)

Wrapper Postgres menerjemahkan placeholder `?` -> `%s` dan menyediakan
`lastrowid` (via RETURNING *) sehingga kode query tidak perlu diubah.
"""
import os
import sqlite3
from contextlib import contextmanager

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()


def is_pg(db):
    return getattr(db, "pg", False)


def _pg_sql(sql):
    """Terjemahkan placeholder sqlite `?` menjadi `%s` untuk psycopg2."""
    return sql.replace("?", "%s")


class _PgCursor:
    """Cursor psycopg2 dengan antarmuka mirip sqlite3.Cursor."""

    def __init__(self, cur):
        self._cur = cur
        self.lastrowid = None

    def execute(self, sql, args=()):
        sql = _pg_sql(sql)
        head = sql.lstrip().upper()
        want_id = head.startswith("INSERT") and "RETURNING" not in head
        if want_id:
            sql = sql.rstrip().rstrip(";") + " RETURNING *"
        self._cur.execute(sql, args or None)
        if want_id:
            row = self._cur.fetchone()
            if row:
                self.lastrowid = row.get("id")
        return self

    def executemany(self, sql, args):
        self._cur.executemany(_pg_sql(sql), args)
        return self

    def fetchone(self):
        return self._cur.fetchone()

    def fetchall(self):
        return self._cur.fetchall()

    def __getattr__(self, name):
        return getattr(self._cur, name)


class _PgDB:
    """Koneksi psycopg2 (autocommit) dengan antarmuka mirip sqlite3.Connection."""
    pg = True

    def __init__(self, conn):
        self._conn = conn

    def execute(self, sql, args=()):
        return _PgCursor(self._conn.cursor()).execute(sql, args)

    def executemany(self, sql, args):
        return _PgCursor(self._conn.cursor()).executemany(sql, args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


def connect_pg(url):
    import psycopg2
    from psycopg2.extras import RealDictCursor
    conn = psycopg2.connect(url, cursor_factory=RealDictCursor)
    conn.autocommit = True
    return _PgDB(conn)


def connect_sqlite(path):
    db = sqlite3.connect(path, isolation_level=None)  # transaksi diatur manual (tx)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def connect(db_path):
    """Koneksi baru untuk script (init_db). Pakai DATABASE_URL bila ada."""
    if DATABASE_URL:
        return connect_pg(DATABASE_URL)
    return connect_sqlite(db_path)


@contextmanager
def tx(db):
    """Transaksi atomik. SQLite: BEGIN IMMEDIATE (kunci penulis).
    Postgres: BEGIN biasa (read committed) — cukup untuk beban aplikasi ini."""
    db.execute("BEGIN IMMEDIATE" if not is_pg(db) else "BEGIN")
    try:
        yield
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise
