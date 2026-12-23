"""One planning job in its own process: a JSON request on stdin, JSON events on stdout, one per line.

Request:  {"settings", "coils", "orders", "constraints", "title", "created_at", "seconds", "workers", "seed",
           "locked": [RunRow], "start": [RunRow]}
Events:   {"type": "progress", "seconds", "phase", "cost", "floor"}   money in currency, cost null before the first plan
          {"type": "result", "stopped", "seconds", "runs", "view", "certificate", "issues", "groups"}
          {"type": "error", "code", "message"}
A line "stop" on stdin ends the search early and still returns the best plan found.
"""

from __future__ import annotations

import json
import multiprocessing
import os
import sys
import threading
from collections.abc import Iterator
from dataclasses import asdict
from typing import Any

from .certificate import build
from .compile import Compiled, compile_instance, to_rows, to_runs
from .domain import CoilRow, Constraints, OrderRow, RunRow, Settings
from .model import Instance
from .search import Progress, solve
from .view import plan_view


def read_request(req: dict[str, Any]) -> Compiled:
    return compile_instance(
        Settings.model_validate(req["settings"]),
        [CoilRow.model_validate(c) for c in req["coils"]],
        [OrderRow.model_validate(o) for o in req["orders"]],
        Constraints.model_validate(req.get("constraints") or {}),
        req.get("title", ""),
    )


def plan(req: dict[str, Any], emit: Any, should_stop: Any = None) -> None:
    comp = read_request(req)
    if not comp.orders:
        emit(
            {
                "type": "error",
                "code": "nothing_to_plan",
                "message": "no order matches any coil",
                "issues": [asdict(i) for i in comp.issues],
            }
        )
        return
    locked, bad = to_runs(comp, [RunRow.model_validate(r) for r in req.get("locked") or []])
    if bad:
        emit({"type": "error", "code": "bad_lock", "message": bad[0].message})
        return
    inst: Instance = comp.instance.with_locks({r.coil for r in locked})
    comp.instance = inst
    start, _ = to_runs(comp, [RunRow.model_validate(r) for r in req.get("start") or []])  # whatever of it still exists
    upc = inst.units_per_currency

    def progress(p: Progress) -> None:
        cost = None if p.cost is None else p.cost / upc
        emit({"type": "progress", "seconds": round(p.seconds, 2), "phase": p.phase, "cost": cost, "floor": p.floor / upc})

    res = solve(
        inst, float(req.get("seconds", 30)), req.get("workers"), int(req.get("seed", 0)), locked, start, progress, should_stop
    )
    emit(
        {
            "type": "result",
            "stopped": res.stopped,
            "seconds": round(res.seconds, 2),
            "groups": {"all": res.moves["groups"][0], "settled": res.moves["groups"][1]} if "groups" in res.moves else None,
            "runs": [r.model_dump(mode="json") for r in to_rows(comp, res.runs)],
            "view": plan_view(comp, res.runs, res.total_floor, res.metal_floor),
            "certificate": build(
                comp, res.runs, res.total_floor, res.metal_floor, req.get("title", ""), req.get("created_at", "")
            ),
            "issues": [asdict(i) for i in comp.issues],
        }
    )


def _lines() -> Iterator[bytes]:
    """Lines from stdin without Python's buffered reader: a thread blocked in it would hold a lock that every forked
    solver process then waits for."""
    rest = b""
    while chunk := os.read(0, 1 << 16):
        *lines, rest = (rest + chunk).split(b"\n")
        yield from lines


def main() -> None:
    lines = _lines()
    req = json.loads(next(lines))
    stop = threading.Event()

    def listen() -> None:
        for line in lines:
            if line.strip() == b"stop":
                break
        stop.set()  # an explicit stop, or the parent is gone

    threading.Thread(target=listen, daemon=True).start()

    def emit(event: dict[str, Any]) -> None:
        sys.stdout.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")
        sys.stdout.flush()

    try:
        plan(req, emit, stop.is_set)
    except ValueError as e:
        emit({"type": "error", "code": "bad_request", "message": str(e)})
    # solver processes may still be busy with a hole nobody needs any more; they hold the output pipe open
    for p in multiprocessing.active_children():
        p.kill()
    os._exit(0)


if __name__ == "__main__":
    main()
