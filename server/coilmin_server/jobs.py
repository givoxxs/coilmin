"""Searches: a queue, one worker process per running search, and the events browsers follow."""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import subprocess
import threading
from collections import deque
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any

from .config import Config
from .errors import ApiError
from .helpers import verify
from .planning import Data, plan_columns
from .processes import Processes
from .store import Store, now

log = logging.getLogger("coilmin.server")

Event = dict[str, Any]

START_SECONDS = 5.0  # for starting Python; everything else a worker prepares counts as search time
OVERRUN_SECONDS = 60.0  # a worker that needs this much more than its time limit hangs
OVERRUN_PER_ROW = 0.03  # thousands of coils and orders take minutes to prepare and to write down
RETRY_SECONDS = 5.0  # between attempts to store how a search ended
PLAN_PHASES = {"start", "build", "improve"}  # progress that reports a new best plan
LOG_LINES = 40


def failure(code: str, message: str) -> Event:
    return {"type": "error", "code": code, "message": message}


INTERRUPTED = failure("server_restarted", "The server was stopped before this search finished. Please start it again.")
CANCELLED = failure("stopped_before_start", "The search was stopped before it had started.")
DELETED = failure("batch_deleted", "The batch was deleted while this search was running.")
BROKEN = failure("internal_error", "Something went wrong on the server while saving the plan. See the server log.")


class Search:
    """One worker process. `run` blocks a thread; `stop` and `kill` may come from any other thread at any time."""

    def __init__(self, processes: Processes, command: Sequence[str], request: dict[str, Any]):
        self._processes = processes
        self._command = command
        self._request = request
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._listening = False  # the worker has its request, so "stop" lines may follow
        self._stop = False
        self._late = False  # the time is up
        self._has_plan = False
        self._killed: Event | None = None  # why

    def run(self, on_progress: Callable[[Event], None]) -> Event:
        """The worker's `result` or `error` event, or an error that says how it died."""
        with self._lock:
            if self._killed:
                return self._killed
            proc = self._proc = self._processes.start(self._command)
        last_words: deque[str] = deque(maxlen=LOG_LINES)

        def listen() -> None:
            last_words.extend(line.decode(errors="replace").rstrip() for line in proc.stderr)

        threads = [threading.Thread(target=f, daemon=True) for f in (lambda: self._watch(proc), listen)]
        for t in threads:
            t.start()
        self._send_request(proc)
        final = None
        for line in proc.stdout:
            event = _parse(line)
            if event and event["type"] == "progress":
                on_progress(event)
                if event.get("phase") in PLAN_PHASES:
                    self._hurry(has_plan=True)
            elif event:
                final = event
        for t in threads:
            t.join()
        with self._lock:
            self._proc = None
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                _quietly(stream.close)
        if final is None:
            final = self._killed or _death(proc.returncode, last_words)
            if last_words:
                log.error("last lines of the worker:\n%s", "\n".join(last_words))
        if final.get("stopped") == "user" and not self._stop:  # it was `_hurry`
            final["stopped"] = "time"
        return final

    def stop(self) -> None:
        """Ask for the best plan so far."""
        with self._lock:
            self._stop = True
            if self._proc and self._listening:
                self._tell_stop(self._proc)

    def _hurry(self, late: bool = False, has_plan: bool = False) -> None:
        """The worker's own clock may start only after its preparation. So once the time is up, ask for the plan as soon as
        there is one."""
        with self._lock:
            self._late |= late
            self._has_plan |= has_plan
            if self._late and self._has_plan and self._proc:
                self._tell_stop(self._proc)

    def kill(self, reason: Event) -> None:
        with self._lock:
            self._killed = reason
            if self._proc:
                _quietly(self._proc.kill)  # `_watch` takes care of its children

    def _send_request(self, proc: subprocess.Popen[bytes]) -> None:
        def send() -> None:
            proc.stdin.write(json.dumps(self._request).encode() + b"\n")
            proc.stdin.flush()

        _quietly(send)
        with self._lock:
            self._listening = True
            if self._stop:
                self._tell_stop(proc)

    @staticmethod
    def _tell_stop(proc: subprocess.Popen[bytes]) -> None:
        def send() -> None:
            proc.stdin.write(b"stop\n")
            proc.stdin.flush()

        _quietly(send)

    def _watch(self, proc: subprocess.Popen[bytes]) -> None:
        """Ends a worker that hangs, and always its leftover children: they would hold the output pipe open for ever."""
        rows = len(self._request["coils"]) + len(self._request["orders"])
        longest = self._request["seconds"] + OVERRUN_SECONDS + OVERRUN_PER_ROW * rows
        limit = min(longest, self._request["seconds"] + START_SECONDS)
        try:
            try:
                proc.wait(limit)
            except subprocess.TimeoutExpired:
                self._hurry(late=True)
                proc.wait(longest - limit)
        except subprocess.TimeoutExpired:
            text = "The search did not finish in time and was ended. Try again with fewer orders or more time."
            with self._lock:
                self._killed = self._killed or failure("worker_timeout", text)
        self._processes.end(proc)


def _quietly(action: Callable[[], object]) -> None:
    """For talking to a process that may already be gone; how it ended is found out elsewhere."""
    try:
        action()
    except (OSError, ValueError):
        log.debug("the worker process is gone", exc_info=True)


def _parse(line: bytes) -> Event | None:
    """None for anything that is not an event, for example a message some library prints."""
    try:
        event = json.loads(line)
    except ValueError:
        return None
    return event if isinstance(event, dict) and "type" in event else None


def _death(code: int, last_words: Sequence[str]) -> Event:
    log.error("a worker ended without a result, exit code %d", code)
    # -9 comes from the system: nothing here kills a worker without noting why. The pool breaks when it hits a child instead.
    if code == -9 or any("BrokenProcessPool" in line for line in last_words):
        text = (
            "The search was ended by the operating system, most likely because the memory ran out. "
            "Give the server more memory, or let it use fewer cores (COILMIN_WORKERS)."
        )
        return failure("out_of_memory", text)
    return failure("worker_crashed", "The search ended unexpectedly. The server log has the details.")


@dataclass(eq=False)
class Job:
    id: str
    batch_id: str
    title: str
    plan_name: str
    seconds: float
    data: Data
    search: Search
    events: list[Event] = field(default_factory=list)
    ended: bool = False
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task[None] | None = None
    retry: asyncio.Task[None] | None = None  # its end could not be stored yet

    def publish(self, event: Event) -> None:
        self.events.append(event)
        self.wake()

    def wake(self) -> None:
        self.changed.set()
        self.changed = asyncio.Event()


class Jobs:
    """All methods run on the event loop; blocking work goes to threads."""

    def __init__(self, config: Config, store: Store, processes: Processes):
        self._config = config
        self._store = store
        self._processes = processes
        self._live: dict[str, Job] = {}
        self._queue: list[Job] = []
        self._running: set[Job] = set()
        self._closing = False

    def open(self) -> None:
        self._loop = asyncio.get_running_loop()
        if n := self._store.fail_unfinished_jobs(INTERRUPTED):
            log.warning("%d search(es) were cut off by the last stop of the server", n)

    def interrupt(self) -> None:
        """The server is about to stop: end every search and every event stream."""
        if self._closing:
            return
        self._closing = True
        for job in self._live.values():
            job.search.kill(INTERRUPTED)
            job.wake()
        self._processes.kill_all()

    async def close(self) -> None:
        self.interrupt()
        for job in self._queue:
            await self._end(job, INTERRUPTED)
        await asyncio.gather(*(j.task for j in self._running if j.task))
        for job in list(self._live.values()):  # the last chance for ends that could not be stored
            if job.retry:
                job.retry.cancel()
            with suppress(sqlite3.Error):
                await self._store_end(job)

    async def submit(
        self, batch_id: str, title: str, data: Data, seconds: float, locked: list[Any], start: list[Any], plan_name: str
    ) -> str:
        request = data.json() | {
            "title": title,
            "created_at": now(),
            "seconds": seconds,
            "workers": self._config.workers,
            "locked": locked,
            "start": start,
        }
        if self._closing:
            raise ApiError(503, "server_stopping", "The server is stopping.")
        job_id = await asyncio.to_thread(self._store.add_job, batch_id, seconds)
        job = Job(
            job_id, batch_id, title, plan_name, seconds, data, Search(self._processes, self._config.worker_command, request)
        )
        self._live[job_id] = job
        self._queue.append(job)
        log.info("search %s for batch %s queued", job_id, batch_id)
        self._advance()
        return job_id

    async def stop(self, job_id: str) -> None:
        job = self._live.get(job_id)
        if job is None:
            return
        if job.ended:
            await self._store_end(job)
        elif job in self._queue:
            self._queue.remove(job)
            await self._end(job, CANCELLED)
            self._advance()
        else:
            await asyncio.to_thread(job.search.stop)

    async def settle(self, batch_id: str) -> None:
        """Before a new search: a search whose end could not be stored would block the batch. Fails if it still cannot be."""
        for job in [j for j in self._live.values() if j.batch_id == batch_id and j.ended]:
            await self._store_end(job)

    async def drop_batch(self, batch_id: str) -> None:
        """Before a batch is deleted. A search that is just storing its plan notices by itself that the batch is gone."""
        for job in [j for j in self._live.values() if j.batch_id == batch_id]:
            job.search.kill(DELETED)
            if job in self._queue:
                self._queue.remove(job)
                await self._end(job, DELETED)
                self._advance()

    async def follow(self, job_id: str) -> AsyncIterator[Event]:
        """Every event from the start, then live until the search has ended."""
        job = self._live.get(job_id)
        if job is None:
            for event in json.loads((await asyncio.to_thread(self._store.job, job_id))["events"]):
                yield event
            return
        n = 0
        while True:
            changed = job.changed  # taken before looking, so that nothing published meanwhile is missed
            while n < len(job.events):
                yield job.events[n]
                n += 1
            if job.ended or self._closing:
                return
            await changed.wait()

    def _advance(self) -> None:
        """Start what may start, and tell the others their place in the queue."""
        while self._queue and len(self._running) < self._config.jobs and not self._closing:
            job = self._queue.pop(0)
            self._running.add(job)
            job.task = asyncio.create_task(self._run(job))
        for position, job in enumerate(self._queue, 1):
            event = {"type": "queued", "position": position}
            if not job.events or job.events[-1] != event:
                job.publish(event)

    async def _run(self, job: Job) -> None:
        if not job.events:
            job.publish({"type": "queued", "position": 1})
        try:
            await asyncio.to_thread(self._store.start_job, job.id)
            job.publish({"type": "started", "seconds": job.seconds})
            log.info("search %s started", job.id)
            final = await asyncio.to_thread(self._work, job)
        except Exception:
            log.exception("search %s failed", job.id)
            final = BROKEN
        await self._end(job, final)
        self._running.discard(job)
        self._advance()

    def _work(self, job: Job) -> Event:
        """In a thread: the whole life of the worker process, the independent check, and storing the plan."""
        result = job.search.run(lambda event: self._loop.call_soon_threadsafe(job.publish, event))
        if result["type"] != "result":
            return failure(result["code"], result["message"])
        columns = plan_columns(job.data, job.title, "search", result["runs"], result)
        columns["verified"] = verify(self._processes, self._config.checker, columns)
        try:
            plan_id = self._store.add_plan(job.batch_id, columns, job.plan_name)
        except ApiError:  # deleted at the very last moment
            return DELETED
        log.info("search %s found plan %s (%s), verified: %s", job.id, plan_id, result["stopped"], columns["verified"])
        return {"type": "result", "plan_id": plan_id, "stopped": result["stopped"]}

    async def _end(self, job: Job, final: Event) -> None:
        """Stored first and announced afterwards: whoever hears of a plan can load it."""
        if final["type"] == "error":
            log.info("search %s ended without a plan: %s", job.id, final["code"])
        try:
            await asyncio.to_thread(self._store.finish_job, job.id, [*job.events, final])
            del self._live[job.id]
        except Exception:
            log.exception("the end of search %s could not be stored yet", job.id)
            job.retry = asyncio.create_task(self._keep_storing(job))
        job.ended = True
        job.publish(final)

    async def _store_end(self, job: Job) -> None:
        await asyncio.to_thread(self._store.finish_job, job.id, job.events)
        if self._live.pop(job.id, None):
            log.info("the end of search %s is stored now", job.id)

    async def _keep_storing(self, job: Job) -> None:
        """For example after the disk was full. Until then the database says that this search is running."""
        while job.id in self._live:
            await asyncio.sleep(RETRY_SECONDS)
            with suppress(sqlite3.Error):
                await self._store_end(job)
