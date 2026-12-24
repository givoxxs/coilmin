"""SQLite storage. Every method is one short transaction; the values are plain JSON texts prepared by the callers."""

from __future__ import annotations

import fcntl
import json
import logging
import secrets
import sqlite3
import threading
import unicodedata
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from itertools import filterfalse
from pathlib import Path
from typing import Any

from .errors import ApiError, not_found

log = logging.getLogger("coilmin.server")

LIVE = "('queued', 'running')"

# One script per schema version, applied in order. Never edit one that has been released: add the next.
MIGRATIONS = [
    """
    CREATE TABLE lines (id TEXT PRIMARY KEY, settings TEXT NOT NULL);
    CREATE TABLE batches (
      id TEXT PRIMARY KEY, name TEXT NOT NULL, rev INTEGER NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
      sample INTEGER NOT NULL, coil_count INTEGER NOT NULL, order_count INTEGER NOT NULL, grades TEXT NOT NULL,
      data_key TEXT NOT NULL,
      settings TEXT NOT NULL, constraints TEXT NOT NULL, coils TEXT NOT NULL, orders TEXT NOT NULL, actual TEXT NOT NULL
    );
    CREATE TABLE plans (
      id TEXT PRIMARY KEY, batch_id TEXT NOT NULL REFERENCES batches (id) ON DELETE CASCADE,
      name TEXT NOT NULL, title TEXT NOT NULL, kind TEXT NOT NULL, created_at TEXT NOT NULL,
      stopped TEXT, seconds REAL, feasible INTEGER NOT NULL, verified INTEGER, groups TEXT, data_key TEXT NOT NULL,
      totals TEXT NOT NULL, issues TEXT NOT NULL, runs TEXT NOT NULL, view TEXT NOT NULL, certificate TEXT NOT NULL,
      settings TEXT NOT NULL, constraints TEXT NOT NULL, coils TEXT NOT NULL, orders TEXT NOT NULL
    );
    CREATE INDEX plans_of_batch ON plans (batch_id);
    CREATE TABLE jobs (
      id TEXT PRIMARY KEY, batch_id TEXT NOT NULL REFERENCES batches (id) ON DELETE CASCADE,
      state TEXT NOT NULL, seconds REAL NOT NULL, started_at TEXT, plan_id TEXT, error TEXT, events TEXT NOT NULL DEFAULT '[]'
    );
    CREATE INDEX jobs_of_batch ON jobs (batch_id);
    CREATE UNIQUE INDEX one_search_per_batch ON jobs (batch_id) WHERE state IN ('queued', 'running');
    CREATE TABLE sessions (token_hash TEXT PRIMARY KEY, expires_at TEXT NOT NULL);
    """,
]

SUMMARY = "id, name, kind, created_at, stopped, seconds, feasible, verified, data_key, totals"


def new_id() -> str:
    return secrets.token_hex(10)


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def fold(text: str) -> str:
    """Text as people type it in a hurry: no capitals, no accents, đ as d. The browser does the same, see searchText.ts."""
    if text.isascii():
        return text.casefold()
    plain = "".join(filterfalse(unicodedata.combining, unicodedata.normalize("NFD", text)))
    return plain.casefold().replace("đ", "d")


class Store:
    def __init__(self, folder: Path):
        self._folder = folder
        self._lock = threading.RLock()

    def open(self) -> None:
        self._folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._claim = (self._folder / "coilmin.lock").open("w")
        try:
            # a second server would take the first one's running searches for leftovers of a crash
            fcntl.flock(self._claim, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            self._claim.close()
            raise RuntimeError(f"another Coilmin server is already using the folder {self._folder}") from e
        self._db = sqlite3.connect(self._folder / "coilmin.sqlite3", isolation_level=None, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        try:
            for pragma in ("journal_mode = WAL", "synchronous = NORMAL", "foreign_keys = ON", "busy_timeout = 5000"):
                self._db.execute(f"PRAGMA {pragma}")
            self._migrate()
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        with self._lock:
            self._db.close()
            self._claim.close()

    def _migrate(self) -> None:
        version = self._db.execute("PRAGMA user_version").fetchone()[0]
        if version > len(MIGRATIONS):
            raise RuntimeError(f"the database is from a newer Coilmin (schema {version}, this one knows {len(MIGRATIONS)})")
        for n, script in enumerate(MIGRATIONS[version:], version + 1):
            self._db.executescript(f"BEGIN IMMEDIATE; {script}; PRAGMA user_version = {n}; COMMIT;")
            log.info("database is now at schema %d", n)

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield self._db
                self._db.execute("COMMIT")
            except BaseException:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise

    def _all(self, sql: str, *args: Any) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def _one(self, what: str, sql: str, *args: Any) -> sqlite3.Row:
        rows = self._all(sql, *args)
        if not rows:
            raise not_found(what)
        return rows[0]

    # --- lines ------------------------------------------------------------------------------------------------

    def lines(self) -> list[sqlite3.Row]:
        return self._all("SELECT id, settings FROM lines ORDER BY rowid")

    def line(self, line_id: str) -> sqlite3.Row:
        return self._one("line", "SELECT id, settings FROM lines WHERE id = ?", line_id)

    def add_line(self, settings: str) -> str:
        line_id = new_id()
        with self._tx() as db:
            db.execute("INSERT INTO lines (id, settings) VALUES (?, ?)", (line_id, settings))
        return line_id

    def set_line(self, line_id: str, settings: str) -> None:
        with self._tx() as db:
            if not db.execute("UPDATE lines SET settings = ? WHERE id = ?", (settings, line_id)).rowcount:
                raise not_found("line")

    def delete_line(self, line_id: str) -> None:
        with self._tx() as db:
            if not db.execute("DELETE FROM lines WHERE id = ?", (line_id,)).rowcount:
                raise not_found("line")
            if not db.execute("SELECT count(*) FROM lines").fetchone()[0]:
                raise ApiError(409, "last_line", "The last slitting line cannot be deleted.")

    # --- batches ----------------------------------------------------------------------------------------------

    def search(self, query: str, exclude: str | None, offset: int) -> list[dict[str, str]]:
        """Read a snapshot without occupying the write connection. One extra hit signals another page."""
        uri = (self._folder / "coilmin.sqlite3").resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.create_function("fold", 1, lambda text: fold(str(text or "")), deterministic=True)
            rows = db.execute(
                """
                WITH hits(batch, name, kind, id, label) AS (
                  SELECT id, name, 'batch', id, name FROM batches
                  UNION ALL
                  SELECT b.id, b.name, 'plan', p.id, p.name FROM plans p JOIN batches b ON p.batch_id=b.id
                  UNION ALL
                  SELECT b.id, b.name, 'orders', o.value->>'id',
                         (o.value->>'id') || coalesce(' · ' || nullif(o.value->>'customer', ''), '')
                    FROM batches b, json_each(CASE WHEN json_valid(b.orders) THEN b.orders END) o
                  UNION ALL
                  SELECT b.id, b.name, 'coils', c.value->>'id', c.value->>'id'
                    FROM batches b, json_each(CASE WHEN json_valid(b.coils) THEN b.coils END) c
                )
                SELECT * FROM hits WHERE batch IS NOT ? AND instr(fold(label), ?) > 0
                LIMIT 51 OFFSET ?
                """,
                (exclude, fold(query), offset),
            )
            return [dict(row) for row in rows]

    def batches(self) -> list[sqlite3.Row]:
        """Only small columns, so that the list stays fast and a damaged batch cannot break it. The latest plan is the latest
        that breaks no rule, or if all do the latest of these; never one that the independent checker rejected."""
        return self._all(f"""
            SELECT b.id, b.name, b.created_at, b.updated_at, b.sample, b.coil_count, b.order_count, b.grades,
              (SELECT count(*) FROM plans WHERE batch_id = b.id) AS plans,
              (SELECT id FROM jobs WHERE batch_id = b.id AND state IN {LIVE}) AS running_job,
              p.id AS latest_id, p.totals AS latest_totals, p.feasible AS latest_feasible
            FROM batches b LEFT JOIN plans p
              ON p.rowid = (SELECT rowid FROM plans WHERE batch_id = b.id AND verified IS NOT 0
                            ORDER BY feasible DESC, rowid DESC LIMIT 1)
            ORDER BY b.updated_at DESC, b.rowid DESC""")

    def batch(self, batch_id: str) -> sqlite3.Row:
        running = f"(SELECT id FROM jobs WHERE batch_id = b.id AND state IN {LIVE}) AS running_job"
        return self._one("batch", f"SELECT *, {running} FROM batches b WHERE id = ?", batch_id)

    def add_batch(self, values: Mapping[str, Any]) -> str:
        batch_id, at = new_id(), now()
        with self._tx() as db:
            _insert(db, "batches", {"id": batch_id, "rev": 1, "created_at": at, "updated_at": at, **values})
        return batch_id

    def change_batch(self, batch_id: str, rev: int, values: Mapping[str, Any]) -> None:
        with self._tx() as db:
            row = db.execute("SELECT rev FROM batches WHERE id = ?", (batch_id,)).fetchone()
            if row is None:
                raise not_found("batch")
            if row["rev"] != rev:
                raise ApiError(409, "stale_rev", "Somebody else saved this batch in between. Load it again.", rev=row["rev"])
            changed = {**values, "rev": rev + 1, "updated_at": now()}
            sets = ", ".join(f"{k} = ?" for k in changed)
            db.execute(f"UPDATE batches SET {sets} WHERE id = ?", (*changed.values(), batch_id))

    def delete_batch(self, batch_id: str) -> None:
        with self._tx() as db:
            if not db.execute("DELETE FROM batches WHERE id = ?", (batch_id,)).rowcount:
                raise not_found("batch")

    # --- plans ------------------------------------------------------------------------------------------------

    def plans_of(self, batch_id: str) -> list[sqlite3.Row]:
        return self._all(f"SELECT {SUMMARY} FROM plans WHERE batch_id = ? ORDER BY rowid DESC", batch_id)

    def plan(self, plan_id: str) -> sqlite3.Row:
        sql = "SELECT p.*, b.data_key AS batch_key FROM plans p JOIN batches b ON b.id = p.batch_id WHERE p.id = ?"
        return self._one("plan", sql, plan_id)

    def add_plan(self, batch_id: str, values: Mapping[str, Any], name: str = "Plan") -> str:
        """Without a name in `values` the plan is called `name` and the next free number."""
        plan_id = new_id()
        with self._tx() as db:
            if not db.execute("UPDATE batches SET updated_at = ? WHERE id = ?", (now(), batch_id)).rowcount:
                raise not_found("batch")
            taken = {r["name"] for r in db.execute("SELECT name FROM plans WHERE batch_id = ?", (batch_id,))}
            n = len(taken) + 1
            while f"{name} {n}" in taken:
                n += 1
            _insert(db, "plans", {"id": plan_id, "batch_id": batch_id, "name": f"{name} {n}", **values})
        return plan_id

    def rename_plan(self, plan_id: str, name: str) -> None:
        with self._tx() as db:
            if not db.execute("UPDATE plans SET name = ? WHERE id = ?", (name, plan_id)).rowcount:
                raise not_found("plan")

    def delete_plan(self, plan_id: str) -> None:
        with self._tx() as db:
            if not db.execute("DELETE FROM plans WHERE id = ?", (plan_id,)).rowcount:
                raise not_found("plan")

    # --- jobs -------------------------------------------------------------------------------------------------

    def job(self, job_id: str) -> sqlite3.Row:
        return self._one("job", "SELECT * FROM jobs WHERE id = ?", job_id)

    def add_job(self, batch_id: str, seconds: float) -> str:
        job_id = new_id()
        with self._tx() as db:
            if db.execute(f"SELECT 1 FROM jobs WHERE batch_id = ? AND state IN {LIVE}", (batch_id,)).fetchone():
                raise ApiError(409, "already_running", "A search for this batch is already running.")
            if not db.execute("SELECT 1 FROM batches WHERE id = ?", (batch_id,)).fetchone():
                raise not_found("batch")
            _insert(db, "jobs", {"id": job_id, "batch_id": batch_id, "state": "queued", "seconds": seconds})
        return job_id

    def start_job(self, job_id: str) -> None:
        with self._tx() as db:
            db.execute("UPDATE jobs SET state = 'running', started_at = ? WHERE id = ?", (now(), job_id))

    def finish_job(self, job_id: str, events: list[dict[str, Any]]) -> None:
        """The last event decides: `result` or `error`."""
        last = events[-1]
        done = last["type"] == "result"
        error = None if done else dumps({"code": last["code"], "message": last["message"]})
        with self._tx() as db:
            db.execute(
                "UPDATE jobs SET state = ?, plan_id = ?, error = ?, events = ? WHERE id = ?",
                ("done" if done else "failed", last.get("plan_id"), error, dumps(events), job_id),
            )

    def fail_unfinished_jobs(self, event: dict[str, Any]) -> int:
        """At start: nobody works on these any more."""
        rows = self._all(f"SELECT id FROM jobs WHERE state IN {LIVE}")
        for row in rows:
            self.finish_job(row["id"], [event])
        return len(rows)

    # --- sessions ---------------------------------------------------------------------------------------------

    def add_session(self, token_hash: str, expires_at: str) -> None:
        with self._tx() as db:
            db.execute("DELETE FROM sessions WHERE expires_at < ?", (now(),))
            db.execute("INSERT INTO sessions (token_hash, expires_at) VALUES (?, ?)", (token_hash, expires_at))

    def has_session(self, token_hash: str) -> bool:
        return bool(self._all("SELECT 1 FROM sessions WHERE token_hash = ? AND expires_at >= ?", token_hash, now()))

    def delete_session(self, token_hash: str) -> None:
        with self._tx() as db:
            db.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))


def _insert(db: sqlite3.Connection, table: str, values: Mapping[str, Any]) -> None:
    marks = ", ".join("?" * len(values))
    db.execute(f"INSERT INTO {table} ({', '.join(values)}) VALUES ({marks})", tuple(values.values()))
