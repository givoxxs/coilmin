"""Helpers that run in a child process with a time limit: the independent checker and the coil width advisor."""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .errors import ApiError
from .planning import Data
from .processes import Processes

log = logging.getLogger("coilmin.server")

HERE = Path(__file__).resolve().parent
CHECK_SECONDS = 120.0
ADVICE_SECONDS = 120.0


def verify(processes: Processes, checker: Path, plan: Mapping[str, Any]) -> bool | None:
    """The verdict of the checker that shares no code with the engine on these plan columns; None if it could not give one.
    A plan without runs is not worth asking about: that can take minutes and cuts nothing."""
    if not json.loads(plan["runs"]):
        return None
    script = checker / "python" / "coilmin_check.py"
    if not script.is_file():
        log.warning("no independent checker at %s, the plan stays unverified", script)
        return None
    command = [sys.executable, "-I", str(HERE / "run_checker.py"), str(script)]
    try:
        code, out, err = processes.run(command, plan["certificate"].encode(), CHECK_SECONDS)
        if code:
            log.error("the independent checker failed: %s", _tail(err))
            return None
        report = json.loads(out)
    except (subprocess.TimeoutExpired, RuntimeError, ValueError) as e:
        log.error("the independent checker gave no verdict: %s", type(e).__name__)
        return None
    if report["problems"] and all(p["code"] == "LIMIT" for p in report["problems"]):  # too much work, but nothing wrong so far
        log.warning("the independent checker gave no verdict: %s", report["problems"][0]["message"])
        return None
    if not report["valid"]:
        log.critical("INTERNAL ERROR: the independent checker rejects a certificate: %s", json.dumps(report["problems"]))
    return bool(report["valid"])


def advice(processes: Processes, data: Data, step_mm: float, workers: int, unwanted: threading.Event) -> list[dict[str, Any]]:
    request = json.dumps(data.json() | {"step_mm": step_mm, "workers": workers}).encode()
    try:
        command = [sys.executable, "-P", str(HERE / "run_advisor.py")]
        code, out, err = processes.run(command, request, ADVICE_SECONDS, unwanted)
    except subprocess.TimeoutExpired as e:
        text = f"The advice took longer than {ADVICE_SECONDS:.0f} seconds. Try a larger step."
        raise ApiError(503, "advice_too_slow", text) from e
    if code:
        log.error("the advisor failed with exit code %d: %s", code, _tail(err))
        raise ApiError(500, "advice_failed", "The advice could not be worked out. See the server log.")
    return json.loads(out)


def _tail(err: bytes) -> str:
    return "\n".join(err.decode(errors="replace").splitlines()[-20:])
