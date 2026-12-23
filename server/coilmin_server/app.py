"""The ASGI application: `uvicorn coilmin_server.app:app`."""

from __future__ import annotations

import asyncio
import logging
import signal
import sys
import threading
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from pathlib import PurePosixPath
from types import FrameType
from weakref import WeakValueDictionary

from coilmin.domain import Settings
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.types import Scope

from . import __version__, errors
from .access import Access
from .config import Config
from .guard import Guard
from .jobs import Jobs
from .planning import Planning
from .processes import Processes
from .routes import Services, router
from .store import Store

log = logging.getLogger("coilmin.server")


class WebFiles(StaticFiles):
    """The built screens. Addresses without a file, such as /batches/123, are handled by the page itself."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404)
        try:
            answer = await super().get_response("index.html" if path == "." else path, scope)
        except HTTPException as e:
            if e.status_code != 404 or PurePosixPath(path).suffix:
                raise
            path = "index.html"
            answer = await super().get_response(path, scope)
        # Vite puts a hash of the content into the names below assets/
        lasting = path.startswith("assets/")
        answer.headers["Cache-Control"] = "public, max-age=31536000, immutable" if lasting else "no-cache"
        return answer


def create_app(config: Config) -> FastAPI:
    store = Store(config.data)
    processes = Processes()
    access = Access(config.password, store)
    jobs = Jobs(config, store, processes)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        _log_to_stdout()
        store.open()
        try:
            if not store.lines():
                for line in (Settings(name="Slitting line (mm, kg)"), Settings.in_inches(name="Slitting line (inch, lb)")):
                    store.add_line(line.model_dump_json())
            planning = Planning(store)
            app.state.services = Services(
                config, store, access, planning, jobs, processes, asyncio.Semaphore(1), WeakValueDictionary()
            )
            jobs.open()
            log.info("Coilmin %s: data in %s, %d cores per search", __version__, config.data.resolve(), config.workers)
            if not config.password and config.bind not in ("127.0.0.1", "::1", "[::1]", "localhost"):
                log.warning("no password is set, and other computers can reach this server")
            with _before_shutdown(jobs):
                yield
            await jobs.close()
        finally:
            store.close()

    app = FastAPI(title="Coilmin", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.router.redirect_slashes = False
    app.add_middleware(Guard, hosts=config.hosts, access=access)
    errors.install(app)
    app.include_router(router)
    if (config.web / "index.html").is_file():
        app.router.default = WebFiles(directory=config.web)  # not a mount: that would hide "405 method not allowed"
    else:
        log.warning("no web screens in %s, only the API is available", config.web)
    return app


def _log_to_stdout() -> None:
    top = logging.getLogger("coilmin")
    if not top.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        top.addHandler(handler)
        top.setLevel(logging.INFO)


@contextmanager
def _before_shutdown(jobs: Jobs) -> Iterator[None]:
    """uvicorn waits for open connections before it tells the app to shut down, and an event stream never closes by
    itself. So hear the signal first, end the streams and the searches, then let uvicorn go on."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    loop = asyncio.get_running_loop()
    previous = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}

    def heard(number: int, frame: FrameType | None) -> None:
        loop.call_soon_threadsafe(jobs.interrupt)
        previous[signal.Signals(number)](number, frame)

    ours = [s for s, handler in previous.items() if callable(handler)]
    for s in ours:
        signal.signal(s, heard)
    try:
        yield
    finally:
        for s in ours:
            signal.signal(s, previous[s])


app = create_app(Config.from_env())
