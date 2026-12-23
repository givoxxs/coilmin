"""Child processes. Each gets its own process group, so a kill also reaches the processes it started itself."""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path

import coilmin

REAP_SECONDS = 5.0
POLL_SECONDS = 0.5


def child_env() -> dict[str, str]:
    """Our environment without the password, and with the engine importable however the server was started."""
    env = {k: v for k, v in os.environ.items() if k != "COILMIN_PASSWORD"}
    engine = str(Path(coilmin.__file__).resolve().parents[1])
    env["PYTHONPATH"] = os.pathsep.join(p for p in (engine, env.get("PYTHONPATH")) if p)
    return env


def end_group(proc: subprocess.Popen[bytes]) -> None:
    """Kill whatever is left of the group, and wait until it is gone. Safe to call when it already is."""
    with suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()
    # In a container the server is often process 1 and inherits orphans. Nobody else would collect them.
    give_up = time.monotonic() + REAP_SECONDS
    with suppress(ChildProcessError):
        while time.monotonic() < give_up:
            if os.waitpid(-proc.pid, os.WNOHANG) == (0, 0):
                time.sleep(0.01)


class Processes:
    """Starts children and remembers them, so that none outlives the server."""

    def __init__(self) -> None:
        self._live: set[subprocess.Popen[bytes]] = set()
        self._lock = threading.Lock()
        self._closed = False

    def start(self, command: Sequence[str]) -> subprocess.Popen[bytes]:
        pipe = subprocess.PIPE
        with self._lock:
            if self._closed:
                raise RuntimeError("the server is stopping")
            proc = subprocess.Popen(command, stdin=pipe, stdout=pipe, stderr=pipe, env=child_env(), start_new_session=True)
            self._live.add(proc)
        return proc

    def end(self, proc: subprocess.Popen[bytes]) -> None:
        end_group(proc)
        with self._lock:
            self._live.discard(proc)

    def run(
        self, command: Sequence[str], data: bytes, seconds: float, unwanted: threading.Event | None = None
    ) -> tuple[int, bytes, bytes]:
        """Exit code, stdout and stderr of a helper that reads `data`. Raises subprocess.TimeoutExpired when the time is up,
        or as soon as nobody wants the answer any more."""
        proc = self.start(command)
        end = time.monotonic() + seconds
        rest: bytes | None = data
        try:
            while True:
                try:
                    out, err = proc.communicate(rest, timeout=POLL_SECONDS)
                    return proc.returncode, out, err
                except subprocess.TimeoutExpired:
                    if time.monotonic() > end or (unwanted and unwanted.is_set()):
                        raise
                rest = None  # communicate() remembers what is left to send
        finally:
            self.end(proc)
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                with suppress(OSError):
                    stream.close()

    def kill_all(self) -> None:
        """Also refuses to start new ones: this is the end of the server."""
        with self._lock:
            self._closed = True
            live = list(self._live)
        for proc in live:
            with suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, signal.SIGKILL)
