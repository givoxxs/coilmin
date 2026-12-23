"""Copy the database out and in.

    python -m coilmin_server.backup > coilmin.backup              any time, also while the server is running; nothing is
                                                                  written if the database is damaged
    python -m coilmin_server.backup --restore < coilmin.backup    only while the server is stopped; keeps the old database

Copying the file itself while the server is running can miss the latest changes, so use this instead.
"""

from __future__ import annotations

import argparse
import fcntl
import os
import shutil
import sqlite3
import sys
import tempfile
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO

from .config import Config
from .store import MIGRATIONS

NAME = "coilmin.sqlite3"
EXTRAS = ("-wal", "-shm")  # SQLite keeps the latest changes next to the database


def save(folder: Path, out: BinaryIO) -> None:
    """Writes nothing unless `restore` would accept it: a useless file may be about to replace the last good backup."""
    if not (folder / NAME).is_file():
        raise SystemExit(f"There is no database in {folder}.")
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        copy = Path(temp) / NAME
        try:
            _copy(folder / NAME, copy)
        except sqlite3.DatabaseError as e:
            raise SystemExit(f"The database could not be copied ({e}). No backup was written. Keep your older backups.") from None
        if not _complete(copy):
            raise SystemExit("The database is damaged. No backup was written. Keep your older backups.")
        with copy.open("rb") as f:
            shutil.copyfileobj(f, out)
    out.flush()


def restore(folder: Path, given: BinaryIO) -> Path | None:
    """Put a backup in place. Returns where the database that was there before has gone."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (folder / "coilmin.lock").open("w") as claim:
        try:
            fcntl.flock(claim, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SystemExit("The server is running. Stop it first.") from None
        new = folder / "restore.tmp"
        try:
            with new.open("wb") as f:
                shutil.copyfileobj(given, f)
                os.fsync(f.fileno())
            if not _complete(new):
                raise SystemExit("This is not a complete Coilmin backup. Nothing was changed.")
            if _schema(new) > len(MIGRATIONS):
                raise SystemExit("This backup is from a newer Coilmin. Update the program first. Nothing was changed.")
            old = _set_aside(folder) if (folder / NAME).is_file() else None
            for extra in EXTRAS:  # they belong to the old database
                (folder / (NAME + extra)).unlink(missing_ok=True)
            new.replace(folder / NAME)
            return old
        finally:
            new.unlink(missing_ok=True)


def _copy(source: Path, target: Path) -> None:
    """One self-contained file, with everything other connections have saved so far."""
    a, b = sqlite3.connect(source), sqlite3.connect(target)
    try:
        a.backup(b)
        b.execute("PRAGMA journal_mode = DELETE")
    finally:
        b.close()
        a.close()


def _set_aside(folder: Path) -> Path:
    old = folder / f"before-restore-{datetime.now(UTC):%Y%m%d-%H%M%S-%f}.sqlite3"
    try:
        _copy(folder / NAME, old)
    except sqlite3.DatabaseError as e:
        print(f"The database from before could not be copied ({e}). It is moved aside as it is.", file=sys.stderr)
        for extra in ("", *EXTRAS):  # under one name, so that they still belong together
            with suppress(FileNotFoundError):
                (folder / (NAME + extra)).replace(f"{old}{extra}")
    return old


def _complete(path: Path) -> bool:
    db = sqlite3.connect(path)
    try:
        tables = {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        return {"lines", "batches", "plans", "jobs"} <= tables and db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    except sqlite3.DatabaseError:
        return False
    finally:
        db.close()


def _schema(path: Path) -> int:
    db = sqlite3.connect(path)
    try:
        return db.execute("PRAGMA user_version").fetchone()[0]
    finally:
        db.close()


def main() -> None:
    p = argparse.ArgumentParser(prog="python -m coilmin_server.backup", description="Copy the Coilmin database out and in.")
    p.add_argument("--restore", action="store_true", help="read a backup from standard input and put it in place")
    folder = Config.from_env().data
    if p.parse_args().restore:
        old = restore(folder, sys.stdin.buffer)
        print("Restored." + (f" The database from before is {old.name} in the data folder." if old else ""))
        return
    if sys.stdout.isatty():
        raise SystemExit("Send the backup to a file: python -m coilmin_server.backup > coilmin.backup")
    save(folder, sys.stdout.buffer)


if __name__ == "__main__":
    main()
