"""Backups are taken while the server is running and put back while it is not."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from coilmin_server.backup import restore, save
from test_server_kit import config, ok, running, small_batch


def names(folder: Path) -> set[str]:
    with running(config(folder)) as client:
        return {b["name"] for b in ok(client.get("/api/batches"))}


def test_a_backup_of_a_running_server_brings_everything_back(tmp_path: Path) -> None:
    kept = io.BytesIO()
    with running(config(tmp_path)) as client:
        small_batch(client, "Week 51")
        save(tmp_path / "data", kept)
        small_batch(client, "Week 52")
        with pytest.raises(SystemExit, match="running"):
            restore(tmp_path / "data", io.BytesIO(kept.getvalue()))
    assert names(tmp_path) == {"Week 51", "Week 52"}

    old = restore(tmp_path / "data", io.BytesIO(kept.getvalue()))
    assert names(tmp_path) == {"Week 51"}

    assert old is not None
    with old.open("rb") as f:
        restore(tmp_path / "data", f)
    assert names(tmp_path) == {"Week 51", "Week 52"}


def test_a_backup_moves_to_a_new_computer(tmp_path: Path) -> None:
    kept = io.BytesIO()
    with running(config(tmp_path / "a")) as client:
        small_batch(client)
        save(tmp_path / "a" / "data", kept)
    assert restore(tmp_path / "b" / "data", io.BytesIO(kept.getvalue())) is None
    assert names(tmp_path / "b") == {"Week 51"}


def test_a_file_that_is_no_backup_changes_nothing(tmp_path: Path) -> None:
    kept = io.BytesIO()
    with running(config(tmp_path)) as client:
        small_batch(client)
        save(tmp_path / "data", kept)
    for wrong in (b"", b"hello", kept.getvalue()[: len(kept.getvalue()) // 2]):
        with pytest.raises(SystemExit, match="Nothing was changed"):
            restore(tmp_path / "data", io.BytesIO(wrong))
    assert names(tmp_path) == {"Week 51"}
    assert not [p.name for p in (tmp_path / "data").iterdir() if "restore" in p.name]


def damage(folder: Path, place: int, length: int) -> bytes:
    with (folder / "data/coilmin.sqlite3").open("r+b") as f:
        f.seek(place)
        f.write(b"\xff" * length)
    return (folder / "data/coilmin.sqlite3").read_bytes()


@pytest.mark.parametrize("place", [0, 3 * 4096], ids=["header", "middle"])
def test_a_damaged_database_gives_no_backup(tmp_path: Path, place: int) -> None:
    with running(config(tmp_path)) as client:
        small_batch(client)
    damage(tmp_path, place, 4 * 4096)
    out = io.BytesIO()
    with pytest.raises(SystemExit, match=r"No backup was written\. Keep your older backups"):
        save(tmp_path / "data", out)
    assert out.getvalue() == b""


@pytest.mark.parametrize("place", [0, 3 * 4096], ids=["header", "middle"])
def test_a_good_backup_replaces_a_damaged_database(tmp_path: Path, place: int) -> None:
    kept = io.BytesIO()
    with running(config(tmp_path)) as client:
        small_batch(client)
        save(tmp_path / "data", kept)
    damaged = damage(tmp_path, place, 4 * 4096)
    (tmp_path / "data/coilmin.sqlite3-shm").write_bytes(b"left behind")
    old = restore(tmp_path / "data", io.BytesIO(kept.getvalue()))
    assert old is not None and len(old.read_bytes()) == len(damaged)
    if place == 0:  # it cannot even be copied, so all of it is moved aside
        assert old.read_bytes() == damaged
    assert names(tmp_path) == {"Week 51"}


def test_no_database_no_backup(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="no database"):
        save(tmp_path, io.BytesIO())
