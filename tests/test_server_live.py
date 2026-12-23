"""A real uvicorn: events arrive while the search runs, a stop signal ends everything quickly, and what clients that go away,
many clients and clients behind a proxy do to the others."""

from __future__ import annotations

import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from coilmin_server.access import PER_CLIENT
from coilmin_server.app import create_app
from coilmin_server.planning import Planning
from test_server_kit import RUN, config, error, ok, small_batch, wait_for


@contextmanager
def server(folder: Path, **more: str) -> Iterator[tuple[subprocess.Popen[bytes], httpx.Client]]:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "COILMIN_DATA": str(folder / "data"), "COILMIN_WORKERS": "2", "COILMIN_WEB": str(folder), **more}
    command = [sys.executable, "-m", "uvicorn", "coilmin_server.app:app", "--port", str(port)]
    with (folder / "log").open("ab") as log:
        proc = subprocess.Popen(command, env=env, stdout=log, stderr=log)
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=20) as client:

            def up() -> bool:
                assert proc.poll() is None, (folder / "log").read_text()
                try:
                    return client.get("/api/health").status_code == 200
                except httpx.TransportError:
                    return False

            wait_for(up)
            yield proc, client
    finally:
        proc.kill()
        proc.wait()


def workers() -> set[int]:
    found = set()
    for p in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            if b"coilmin.worker" in p.read_bytes():
                found.add(int(p.parent.name))
        except OSError:
            continue
    return found


def test_events_arrive_live_and_a_stop_signal_ends_everything(tmp_path: Path) -> None:
    before = workers()
    with server(tmp_path) as (proc, client):
        batch = ok(client.post("/api/batches", json={"sample": "metric"}), 201)
        job = ok(client.post(f"/api/batches/{batch['id']}/solve", json={"seconds": 120}), 202)["job"]
        with client.stream("GET", f"/api/jobs/{job}/events") as answer:
            began = None
            for line in answer.iter_lines():
                if began is None and line.startswith("data:") and json.loads(line[5:])["type"] == "progress":
                    assert ok(client.get(f"/api/jobs/{job}"))["state"] == "running"
                    assert workers() - before
                    began = time.monotonic()
                    proc.send_signal(signal.SIGTERM)
            # only reached because the server ended the stream by itself
        proc.wait(10)
        assert time.monotonic() - began < 8
        wait_for(lambda: not workers() - before)
    assert "Traceback" not in (tmp_path / "log").read_text()

    with server(tmp_path) as (_, client):
        assert ok(client.get(f"/api/jobs/{job}"))["error"]["code"] == "server_restarted"
        assert ok(client.get("/api/batches"))[0]["running_job"] is None


def test_an_oversized_upload_without_a_length_gets_an_answer(tmp_path: Path) -> None:
    with server(tmp_path) as (_, client):
        answer = client.post("/api/batches", content=(b"x" * 2**20 for _ in range(30)))
        assert answer.status_code == 413
        assert answer.json()["error"]["code"] == "too_large"


@contextmanager
def server_here(folder: Path) -> Iterator[httpx.Client]:
    """In a thread of this process, so that a test can reach into it."""
    app = uvicorn.Server(uvicorn.Config(create_app(config(folder)), port=0, log_config=None))
    thread = threading.Thread(target=app.run)
    thread.start()
    try:
        wait_for(lambda: app.started)
        port = app.servers[0].sockets[0].getsockname()[1]
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=30) as client:
            yield client
    finally:
        app.should_exit = True
        thread.join()


def test_checks_that_nobody_waits_for_are_dropped_and_hold_nobody_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    check, asked, go = Planning.check, [], threading.Event()

    def slow_check(self: Planning, *args: Any) -> dict[str, Any]:
        asked.append(args)
        assert go.wait(60)
        return check(self, *args)

    monkeypatch.setattr(Planning, "check", slow_check)
    with server_here(tmp_path) as client, ThreadPoolExecutor(50) as pool:
        url = f"/api/batches/{small_batch(client)['id']}/check"

        def give_up(_: int) -> None:  # as the browser does at every further edit
            with pytest.raises(httpx.ReadTimeout):
                client.post(url, json={"runs": []}, timeout=httpx.Timeout(30, read=0.5))

        try:
            give_up(0)
            wait_for(lambda: asked)
            list(pool.map(give_up, range(50)))
            assert len(ok(client.get("/api/batches"))) == 1
            last = pool.submit(client.post, url, json={"runs": [RUN]})
            time.sleep(0.2)
        finally:
            go.set()
        assert ok(last.result())["feasible"]
    assert len(asked) == 2


def test_the_health_check_answers_while_every_thread_is_busy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    busy, go = [], threading.Event()

    def summaries(self: Planning) -> list[Any]:
        busy.append(1)
        assert go.wait(60)
        return []

    monkeypatch.setattr(Planning, "summaries", summaries)
    with server_here(tmp_path) as client, ThreadPoolExecutor(50) as pool:
        waiting = [pool.submit(client.get, "/api/batches") for _ in range(50)]
        try:
            wait_for(lambda: len(busy) >= 40)  # that is all of them
            assert ok(client.get("/api/health", timeout=10)) == {"ok": True}
        finally:
            go.set()
        assert [ok(w.result()) for w in waiting] == [[]] * 50


@pytest.mark.parametrize("trusted", [True, False])
def test_visitors_behind_a_proxy_are_told_apart(tmp_path: Path, trusted: bool) -> None:
    compose = (Path(__file__).parents[1] / "compose.yaml").read_text()
    name, default = re.search(r"^ +(\w+): \$\{COILMIN_PROXY:-(.+)\}$", compose, re.M).groups()
    assert default == "127.0.0.1"
    proxy = {name: default if trusted else "10.9.9.9"}

    def login(address: str, password: str) -> httpx.Response:
        headers = {"X-Forwarded-For": address, "X-Forwarded-Proto": "https"}
        return client.post("/api/login", json={"password": password}, headers=headers)

    with server(tmp_path, COILMIN_PASSWORD="right", **proxy) as (_, client), ThreadPoolExecutor(PER_CLIENT) as pool:
        for answer in pool.map(lambda _: login("10.0.0.5", "wrong"), range(PER_CLIENT)):
            error(answer, 401, "wrong_password")
        error(login("10.0.0.5", "right"), 429, "too_many_attempts")
        other = login("10.0.0.9", "right")
        if trusted:
            assert ok(other)["signed_in"] and "secure" in other.headers["set-cookie"].lower()
        else:  # anybody could write such a header
            error(other, 429, "too_many_attempts")
