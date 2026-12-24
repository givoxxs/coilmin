"""Searches: the real one from start to finish, and how the server copes when a worker misbehaves."""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from coilmin_server import helpers, jobs
from coilmin_server.processes import Processes
from coilmin_server.store import Store
from fastapi.testclient import TestClient
from test_server_kit import COILS, RUN, config, error, events, fake_worker, ok, running, small_batch, start, wait_for

TOO_LARGE = "{'code': 'LIMIT', 'where': 'claims.total.floor', 'message': 'cannot be checked: x'}"
WAIT_FOR_STOP = "emit(type='progress', seconds=0, phase='start', cost=None, floor=0)\nassert sys.stdin.readline() == 'stop\\n'\n"


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    with running(config(tmp_path)) as c:
        yield c


def state(client: TestClient, job_id: str) -> str:
    return ok(client.get(f"/api/jobs/{job_id}"))["state"]


def alive(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] != "Z"
    except OSError:
        return False


def test_a_search_from_start_to_finish(client: TestClient) -> None:
    batch = small_batch(client)
    job_id = start(client, batch["id"])
    assert ok(client.get(f"/api/batches/{batch['id']}"))["running_job"] == job_id
    params = error(client.post(f"/api/batches/{batch['id']}/solve", json={"seconds": 2}), 409, "already_running")
    assert params["job"] == job_id

    seen = events(client, job_id)
    assert [e["type"] for e in seen[:2]] == ["queued", "started"]
    assert {e["type"] for e in seen[2:-1]} == {"progress"}
    assert seen[-1]["type"] == "result"
    assert events(client, job_id) == seen  # a late subscriber gets the same story

    job = ok(client.get(f"/api/jobs/{job_id}"))
    assert (job["state"], job["plan_id"], job["error"]) == ("done", seen[-1]["plan_id"], None)
    plan = ok(client.get(f"/api/plans/{job['plan_id']}"))
    assert plan["feasible"] and not plan["stale"]
    assert plan["kind"] == "search" and plan["name"] == "Plan 1"
    assert plan["stopped"] == seen[-1]["stopped"]
    assert plan["totals"] == plan["view"]["totals"]
    assert 0 < plan["totals"]["total_floor"] <= plan["totals"]["total_cost"] + 1e-6
    assert plan["runs"] and plan["batch_id"] == batch["id"]
    assert plan["verified"] is True

    after = ok(client.get(f"/api/batches/{batch['id']}"))
    assert after["running_job"] is None and after["rev"] == batch["rev"]
    assert [p["id"] for p in after["plans"]] == [plan["id"]]
    summary = ok(client.get("/api/batches"))[0]
    assert summary["latest"]["plan_id"] == plan["id"]
    assert summary["latest"]["metal_pct"] == plan["totals"]["metal_pct"]

    # locked runs stay, and a search can begin with an earlier plan
    job_id = start(client, batch["id"], locked=[RUN], start_plan=plan["id"])
    again = ok(client.get(f"/api/plans/{events(client, job_id)[-1]['plan_id']}"))
    kept = next(r for r in again["runs"] if r["coil"] == RUN["coil"])
    assert kept["strips"] == RUN["strips"]


def test_a_real_search_can_be_stopped_early(client: TestClient) -> None:
    batch = ok(client.post("/api/batches", json={"name": "Demo", "sample": "metric"}), 201)
    job_id = start(client, batch["id"], seconds=60)
    began = time.monotonic()
    wait_for(lambda: state(client, job_id) == "running")
    assert ok(client.post(f"/api/jobs/{job_id}/stop"))["id"] == job_id
    last = events(client, job_id)[-1]
    assert time.monotonic() - began < 40
    assert last["type"] == "result"
    assert ok(client.get(f"/api/plans/{last['plan_id']}"))["stopped"] == "user"
    ok(client.post(f"/api/jobs/{job_id}/stop"))  # too late, but no error


def test_the_queue_tells_everybody_their_place(tmp_path: Path) -> None:
    worker = fake_worker(
        tmp_path, WAIT_FOR_STOP + "emit(type='error', code='nothing_to_plan', message='no order matches any coil')"
    )
    with running(config(tmp_path, worker_command=worker)) as client:
        ids = [start(client, small_batch(client, f"Batch {i}")["id"]) for i in range(3)]
        wait_for(lambda: state(client, ids[0]) == "running")
        assert [state(client, i) for i in ids] == ["running", "queued", "queued"]
        # stopping one that has not started ends it, and the one behind it moves up
        ok(client.post(f"/api/jobs/{ids[1]}/stop"))
        assert events(client, ids[1])[-1]["code"] == "stopped_before_start"
        ok(client.post(f"/api/jobs/{ids[0]}/stop"))
        assert events(client, ids[0])[-1]["code"] == "nothing_to_plan"
        wait_for(lambda: state(client, ids[2]) == "running")
        ok(client.post(f"/api/jobs/{ids[2]}/stop"))
        assert [e.get("position") for e in events(client, ids[2])[:3]] == [2, 1, None]


def test_two_searches_at_the_same_time(tmp_path: Path) -> None:
    worker = fake_worker(tmp_path, WAIT_FOR_STOP + "emit(type='error', code='x', message='x')")
    with running(config(tmp_path, worker_command=worker, jobs=2)) as client:
        ids = [start(client, small_batch(client, f"Batch {i}")["id"]) for i in range(3)]
        wait_for(lambda: [state(client, i) for i in ids] == ["running", "running", "queued"])
        ok(client.post(f"/api/jobs/{ids[1]}/stop"))
        wait_for(lambda: [state(client, i) for i in ids] == ["running", "failed", "running"])


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ("sys.stderr.write('Traceback: numbers went wrong\\n'); sys.exit(1)", "worker_crashed"),
        ("print('no event at all')", "worker_crashed"),
        ("os.kill(os.getpid(), 9)", "out_of_memory"),
        ("sys.stderr.write('concurrent.futures.process.BrokenProcessPool: gone\\n'); sys.exit(1)", "out_of_memory"),
        ("emit(type='error', code='bad_request', message='no')", "bad_request"),
    ],
)
def test_a_worker_that_dies_fails_the_job(tmp_path: Path, caplog: pytest.LogCaptureFixture, body: str, code: str) -> None:
    with running(config(tmp_path, worker_command=fake_worker(tmp_path, body))) as client:
        batch = small_batch(client)
        job_id = start(client, batch["id"])
        last = events(client, job_id)[-1]
        assert (last["type"], last["code"]) == ("error", code)
        job = ok(client.get(f"/api/jobs/{job_id}"))
        assert job["state"] == "failed"
        assert job["error"] == {"code": code, "message": last["message"]}
        assert ok(client.get(f"/api/batches/{batch['id']}"))["running_job"] is None
    if "stderr" in body:
        assert "numbers went wrong" in caplog.text or "BrokenProcessPool" in caplog.text


def test_children_of_a_dead_worker_do_not_keep_the_job_alive(tmp_path: Path) -> None:
    """They hold the output pipe open, so waiting for its end alone would take for ever."""
    body = "p = subprocess.Popen(['sleep', '60'])\nemit(type='progress', seconds=p.pid, phase='start', cost=None, floor=0)\nos._exit(3)"
    with running(config(tmp_path, worker_command=fake_worker(tmp_path, body))) as client:
        seen = events(client, start(client, small_batch(client)["id"]))
        assert seen[-1]["code"] == "worker_crashed"
        assert not alive(seen[-2]["seconds"])


def test_a_worker_that_hangs_is_killed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(jobs, "OVERRUN_SECONDS", -1.5)
    with running(config(tmp_path, worker_command=fake_worker(tmp_path, "time.sleep(60)"))) as client:
        last = events(client, start(client, small_batch(client)["id"]))[-1]
        assert last["code"] == "worker_timeout" and "fewer orders or more time" in last["message"]


def test_many_rows_give_a_worker_more_time_to_finish(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(jobs, "OVERRUN_SECONDS", -1.5)
    monkeypatch.setattr(jobs, "OVERRUN_PER_ROW", 5)
    worker = fake_worker(tmp_path, "time.sleep(1.5)\nemit(type='error', code='finished', message='x')")
    with running(config(tmp_path, worker_command=worker)) as client:
        assert events(client, start(client, small_batch(client)["id"]))[-1]["code"] == "finished"


NO_RUNS = (
    "emit(type='result', stopped='user', seconds=1, runs=[], issues=[], certificate={}, groups=None, "
    "view={'problems': [], 'totals': {'metal_value': 0, 'metal_pct': 0, 'metal_floor_pct': 0, 'orders_short': 5}})"
)


def test_preparation_counts_as_search_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The worker's own clock starts after it. The server asks for the plan when the time is up, but not before there is one."""
    monkeypatch.setattr(jobs, "START_SECONDS", -1.5)
    body = (
        "import select\n"
        "emit(type='progress', seconds=0, phase='floor', cost=9, floor=1)\n"
        "assert not select.select([sys.stdin], [], [], 2)[0], 'there is no plan yet'\n"
        "emit(type='progress', seconds=0, phase='build', cost=8, floor=1)\n"
        "assert sys.stdin.readline() == 'stop\\n'\n" + NO_RUNS
    )
    with running(config(tmp_path, worker_command=fake_worker(tmp_path, body))) as client:
        last = events(client, start(client, small_batch(client)["id"]))[-1]
        assert (last["type"], last["stopped"]) == ("result", "time")  # nobody has pressed Stop
        assert ok(client.get(f"/api/plans/{last['plan_id']}"))["stopped"] == "time"


def test_a_search_that_found_nothing_is_not_shown_as_a_perfect_plan(tmp_path: Path) -> None:
    with running(config(tmp_path, worker_command=fake_worker(tmp_path, WAIT_FOR_STOP + NO_RUNS))) as client:
        job_id = start(client, small_batch(client)["id"])
        wait_for(lambda: state(client, job_id) == "running")
        ok(client.post(f"/api/jobs/{job_id}/stop"))
        plan = ok(client.get(f"/api/plans/{events(client, job_id)[-1]['plan_id']}"))
        assert (plan["stopped"], plan["verified"]) == ("user", None)
        assert plan["totals"]["metal_pct"] is None and plan["totals"]["metal_floor_pct"] is None
        latest = ok(client.get("/api/batches"))[0]["latest"]
        assert latest == {"plan_id": plan["id"], "feasible": True, "metal_pct": None, "metal_floor_pct": None, "orders_short": 5}


def test_a_full_disk_at_the_end_of_a_search_does_not_block_the_batch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(jobs, "RETRY_SECONDS", 1000)
    finish, full = Store.finish_job, threading.Event()

    def finish_job(self: Store, *args: Any) -> None:
        if full.is_set():
            raise sqlite3.OperationalError("database or disk is full")
        finish(self, *args)

    monkeypatch.setattr(Store, "finish_job", finish_job)
    worker = fake_worker(tmp_path, "emit(type='error', code='x', message='x')")
    with running(config(tmp_path, worker_command=worker)) as client:
        for free_it in ("stop", "solve"):
            batch = small_batch(client)
            url = f"/api/batches/{batch['id']}/solve"
            full.set()
            job_id = start(client, batch["id"])
            assert events(client, job_id)[-1]["code"] == "x"
            assert events(client, job_id)[-1]["code"] == "x"  # a browser that comes back hears it too
            error(client.post(f"/api/jobs/{job_id}/stop"), 500, "internal_error")
            error(client.post(url, json={"seconds": 2}), 500, "internal_error")
            full.clear()
            if free_it == "stop":
                assert ok(client.post(f"/api/jobs/{job_id}/stop"))["state"] == "failed"
            events(client, start(client, batch["id"]))
            assert ok(client.get(f"/api/jobs/{job_id}"))["error"]["code"] == "x"


def test_the_end_of_a_search_is_stored_once_that_is_possible_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(jobs, "RETRY_SECONDS", 0.05)
    finish, attempts = Store.finish_job, []

    def finish_job(self: Store, *args: Any) -> None:
        attempts.append(args)
        if len(attempts) < 4:
            raise sqlite3.OperationalError("database or disk is full")
        finish(self, *args)

    monkeypatch.setattr(Store, "finish_job", finish_job)
    worker = fake_worker(tmp_path, "emit(type='error', code='x', message='x')")
    with running(config(tmp_path, worker_command=worker)) as client:
        batch = small_batch(client)
        job_id = start(client, batch["id"])
        wait_for(lambda: state(client, job_id) == "failed")
        assert ok(client.get(f"/api/batches/{batch['id']}"))["running_job"] is None


def test_deleting_a_batch_ends_its_search(tmp_path: Path) -> None:
    body = "emit(type='progress', seconds=os.getpid(), phase='start', cost=None, floor=0)\ntime.sleep(60)"
    with running(config(tmp_path, worker_command=fake_worker(tmp_path, body))) as client:
        batch = small_batch(client)
        job_id = start(client, batch["id"])
        wait_for(lambda: state(client, job_id) == "running")
        ok(client.delete(f"/api/batches/{batch['id']}"))
        error(client.get(f"/api/batches/{batch['id']}"), 404, "batch_not_found")
        error(client.get(f"/api/jobs/{job_id}/events"), 404, "job_not_found")


def test_stopping_the_server_ends_running_and_waiting_searches(tmp_path: Path) -> None:
    pid_file = tmp_path / "pid"
    body = f"open({str(pid_file)!r}, 'w').write(str(os.getpid()))\ntime.sleep(60)"
    cfg = config(tmp_path, worker_command=fake_worker(tmp_path, body))
    with running(cfg) as client:
        ids = [start(client, small_batch(client, f"Batch {i}")["id"]) for i in range(2)]
        wait_for(lambda: pid_file.exists() and pid_file.read_text())
    assert not alive(int(pid_file.read_text()))
    with running(cfg) as client:
        for job_id in ids:
            assert ok(client.get(f"/api/jobs/{job_id}"))["error"]["code"] == "server_restarted"
            assert events(client, job_id)[-1]["code"] == "server_restarted"


def test_searches_cut_off_by_a_crash_are_failed_at_the_next_start(tmp_path: Path) -> None:
    cfg = config(tmp_path, worker_command=fake_worker(tmp_path, "emit(type='error', code='x', message='x')"))
    with running(cfg) as client:
        batch = small_batch(client)
        job_id = start(client, batch["id"])
        events(client, job_id)
    with sqlite3.connect(cfg.data / "coilmin.sqlite3") as db:  # as a power cut would leave it
        db.execute("UPDATE jobs SET state = 'running', error = NULL, events = '[]'")
    with running(cfg) as client:
        assert ok(client.get(f"/api/jobs/{job_id}"))["state"] == "failed"
        assert events(client, job_id)[-1]["code"] == "server_restarted"
        assert ok(client.get(f"/api/batches/{batch['id']}"))["running_job"] is None
        start(client, batch["id"])


@pytest.mark.parametrize(
    ("script", "verdict"),
    [
        ("def check(c): return {'valid': False, 'problems': [{'code': 'R3', 'where': 'run 1', 'message': 'no'}]}", False),
        (f"def check(c): return {{'valid': False, 'problems': [{TOO_LARGE}]}}", None),
        # The checker gave up on a floor, but it did find something wrong before that.
        (
            f"def check(c): return {{'valid': False, 'problems': [{TOO_LARGE}, {{'code': 'R3', 'where': 'run 1', 'message': 'no'}}]}}",
            False,
        ),
        ("def check(c): raise KeyError('oops')", None),
        ("this is not Python", None),
        ("import time\ndef check(c): time.sleep(60)", None),
        (None, None),
    ],
)
def test_the_verdict_of_the_independent_checker_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, script: str | None, verdict: Any
) -> None:
    monkeypatch.setattr(helpers, "CHECK_SECONDS", 1.0)
    if script:
        (tmp_path / "checker/python").mkdir(parents=True)
        (tmp_path / "checker/python/coilmin_check.py").write_text(script)
    with running(config(tmp_path, checker=tmp_path / "checker")) as client:
        batch = small_batch(client)
        plan = ok(client.post(f"/api/batches/{batch['id']}/plans", json={"name": "By hand", "runs": [RUN]}), 201)
        assert plan["verified"] is verdict
        assert ok(client.get(f"/api/batches/{batch['id']}"))["plans"][0]["verified"] is verdict
    assert any(r.levelno >= (logging.CRITICAL if verdict is False else logging.WARNING) for r in caplog.records)


def test_a_helper_whose_answer_nobody_wants_is_ended() -> None:
    unwanted = threading.Event()
    threading.Timer(0.3, unwanted.set).start()
    began = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        Processes().run([sys.executable, "-c", "import time; time.sleep(60)"], b"x" * 10**6, 60, unwanted)
    assert time.monotonic() - began < 5


def test_bad_requests_for_a_search(client: TestClient) -> None:
    batch = small_batch(client)
    url = f"/api/batches/{batch['id']}/solve"
    for seconds in (1.9, 601, "soon", None):
        assert error(client.post(url, json={"seconds": seconds}), 422, "validation_failed")["fields"][0]["path"] == "seconds"
    error(client.post(url, content='{"seconds": NaN}', headers={"Content-Type": "application/json"}), 422, "validation_failed")
    error(client.post(url, json={"seconds": 2, "start_plan": "nope"}), 404, "plan_not_found")
    error(client.post("/api/batches/nope/solve", json={"seconds": 2}), 404, "batch_not_found")
    too_wide = {"coil": "C0", "strips": [{"order": "SO-4", "count": 4}]}
    assert error(client.post(url, json={"seconds": 2, "locked": [too_wide]}), 422, "bad_lock")["problems"]
    error(client.post(url, json={"seconds": 2, "locked": [{**RUN, "coil": "C9"}]}), 422, "bad_lock")
    error(client.get("/api/jobs/nope"), 404, "job_not_found")
    error(client.get("/api/jobs/nope/events"), 404, "job_not_found")
    error(client.post("/api/jobs/nope/stop"), 404, "job_not_found")


def test_nothing_to_plan_is_explained(client: TestClient) -> None:
    batch = ok(client.post("/api/batches", json={"name": "Only coils"}), 201)
    ok(client.patch(f"/api/batches/{batch['id']}", json={"rev": 1, "coils": COILS}))
    assert events(client, start(client, batch["id"]))[-1]["code"] == "nothing_to_plan"


def test_the_worker_does_not_get_the_password(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COILMIN_PASSWORD", "secret")
    body = "emit(type='error', code='seen', message=json.dumps([k for k in os.environ if k.startswith('COILMIN')]) + '.')"
    with running(config(tmp_path, worker_command=fake_worker(tmp_path, body))) as client:
        assert json.loads(events(client, start(client, small_batch(client)["id"]))[-1]["message"][:-1]) == []
    assert os.environ["COILMIN_PASSWORD"] == "secret"
