"""What the server tests share: a small batch, an app on an empty data folder, and stand-ins for the search worker."""

from __future__ import annotations

import json
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from coilmin_server.app import create_app
from coilmin_server.config import Config
from fastapi.testclient import TestClient

COILS = [
    {"id": f"C{i}", "grade": "S235JR", "thickness_mm": 2, "width_mm": w, "weight_kg": kg}
    for i, (w, kg) in enumerate([(1250, 15000), (1250, 12000), (1000, 9000), (1500, 18000)])
]
ORDERS = [
    {"id": f"SO-{i}", "customer": "Shelving Co", "grade": "S235JR", "thickness_mm": 2, "width_mm": w, "weight_kg": kg}
    for i, (w, kg) in enumerate([(200, 5000), (310, 7000), (145, 3000), (96, 2500), (410, 6000)])
]
RUN = {"coil": "C0", "strips": [{"order": "SO-0", "count": 2}, {"order": "SO-1", "count": 2}, {"order": "SO-2", "count": 1}]}


def config(folder: Path, **changes: Any) -> Config:
    return Config(**{"data": folder / "data", "web": folder / "web", "workers": 2} | changes)


@contextmanager
def running(cfg: Config, **options: Any) -> Iterator[TestClient]:
    with TestClient(create_app(cfg), **{"base_url": "http://localhost"} | options) as client:
        yield client


def ok(answer: Any, status: int = 200) -> Any:
    assert answer.status_code == status, answer.text
    return answer.json()


def error(answer: Any, status: int, code: str) -> dict[str, Any]:
    """Every error has the same shape; returns its params."""
    assert answer.status_code == status, answer.text
    body = answer.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "params"}
    assert body["error"]["code"] == code
    assert body["error"]["message"]
    return body["error"]["params"]


def small_batch(client: TestClient, name: str = "Week 51") -> dict[str, Any]:
    batch = ok(client.post("/api/batches", json={"name": name}), 201)
    return ok(client.patch(f"/api/batches/{batch['id']}", json={"rev": batch["rev"], "coils": COILS, "orders": ORDERS}))


def start(client: TestClient, batch_id: str, seconds: float = 2, **more: Any) -> str:
    return ok(client.post(f"/api/batches/{batch_id}/solve", json={"seconds": seconds, **more}), 202)["job"]


def events(client: TestClient, job_id: str) -> list[dict[str, Any]]:
    """Blocks until the stream ends, because the test client delivers an answer as a whole."""
    answer = client.get(f"/api/jobs/{job_id}/events")
    assert answer.status_code == 200, answer.text
    assert answer.headers["content-type"].startswith("text/event-stream")
    return [json.loads(line.removeprefix("data:")) for line in answer.text.splitlines() if line.startswith("data:")]


def wait_for(condition: Any, seconds: float = 20) -> Any:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if found := condition():
            return found
        time.sleep(0.02)
    raise AssertionError("it did not happen in time")


def fake_worker(folder: Path, body: str) -> tuple[str, ...]:
    """A worker that behaves as `body` says. `request` is the parsed first line; `emit` writes an event."""
    script = folder / "fake_worker.py"
    script.write_text(
        "import json, os, subprocess, sys, time\n"
        "request = json.loads(sys.stdin.readline())\n"
        "def emit(**event): print(json.dumps(event), flush=True)\n" + body
    )
    return (sys.executable, str(script))
