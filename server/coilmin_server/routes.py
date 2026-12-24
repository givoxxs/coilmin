"""The HTTP API of docs/API.md, section 2."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from typing import Annotated, Any, Literal
from weakref import WeakValueDictionary

from coilmin.domain import CoilRow, OrderRow, Settings
from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from fastapi.sse import EventSourceResponse
from pydantic import TypeAdapter, ValidationError

from . import __version__, downloads, importer, schemas
from .access import COOKIE, SESSION_DAYS, Access
from .config import MAX_ROWS, MAX_SECONDS, UPLOAD_MB, Config
from .demo import NAMES, demo_columns
from .errors import ApiError, bad_fields
from .helpers import advice, verify
from .jobs import Jobs
from .planning import Data, Planning, batch_columns, load_batch
from .processes import Processes
from .store import Store, dumps

log = logging.getLogger("coilmin.server")

WRONG_PASSWORD_DELAY = 0.5


@dataclass(frozen=True)
class Services:
    config: Config
    store: Store
    access: Access
    planning: Planning
    jobs: Jobs
    processes: Processes
    advisor: asyncio.Semaphore  # one at a time, it keeps a core busy
    checks: WeakValueDictionary[str, asyncio.Lock]  # one check per batch at a time


def services(request: Request) -> Services:
    return request.app.state.services


Ops = Annotated[Services, Depends(services)]
Lang = Annotated[str, Query(max_length=20)]

router = APIRouter(prefix="/api")


def created(body: Any) -> JSONResponse:
    return JSONResponse(body, 201)


# --- session ---------------------------------------------------------------------------------------------------------


@router.get("/health")
async def health() -> dict[str, bool]:  # async: answers even while every thread is busy
    return {"ok": True}


def session_info(ops: Services, signed_in: bool) -> dict[str, Any]:
    limits = {"upload_mb": UPLOAD_MB, "rows": MAX_ROWS, "max_seconds": MAX_SECONDS}
    return {"auth_required": ops.access.required, "signed_in": signed_in, "version": __version__, "limits": limits}


@router.get("/session")
def session(request: Request, ops: Ops) -> dict[str, Any]:
    return session_info(ops, ops.access.signed_in(request.cookies.get(COOKIE)))


@router.post("/login")
async def login(body: schemas.Login, request: Request, ops: Ops) -> JSONResponse:
    if not ops.access.required:
        return JSONResponse(session_info(ops, True))
    client = request.client.host if request.client else "unknown"
    if not ops.access.try_password(client, body.password):
        log.warning("wrong password")
        await asyncio.sleep(WRONG_PASSWORD_DELAY)
        raise ApiError(401, "wrong_password", "The password is not right.")
    token = await asyncio.to_thread(ops.access.open_session)
    answer = JSONResponse(session_info(ops, True))
    secure = request.url.scheme == "https"
    answer.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="strict", secure=secure)
    return answer


@router.post("/logout")
def logout(request: Request, ops: Ops) -> JSONResponse:
    ops.access.close_session(request.cookies.get(COOKIE))
    answer = JSONResponse(session_info(ops, not ops.access.required))
    answer.delete_cookie(COOKIE, httponly=True, samesite="strict")
    return answer


# --- slitting lines --------------------------------------------------------------------------------------------------


def line_json(ops: Services, line_id: str) -> dict[str, Any]:
    return {"id": line_id, "settings": _settings(ops.store.line(line_id)["settings"])}


def _settings(text: str) -> dict[str, Any]:
    return Settings.model_validate_json(text).model_dump(mode="json")


@router.get("/lines")
def lines(ops: Ops) -> list[dict[str, Any]]:
    return [{"id": r["id"], "settings": _settings(r["settings"])} for r in ops.store.lines()]


@router.post("/lines")
def add_line(body: schemas.Line, ops: Ops) -> JSONResponse:
    return created(line_json(ops, ops.store.add_line(body.settings.model_dump_json())))


@router.put("/lines/{line_id}")
def change_line(line_id: str, body: schemas.Line, ops: Ops) -> dict[str, Any]:
    ops.store.set_line(line_id, body.settings.model_dump_json())
    return line_json(ops, line_id)


@router.delete("/lines/{line_id}")
def delete_line(line_id: str, ops: Ops) -> dict[str, bool]:
    ops.store.delete_line(line_id)
    return {"ok": True}


# --- batches ---------------------------------------------------------------------------------------------------------


@router.post("/search")
def search(body: schemas.Search, ops: Ops) -> list[dict[str, str]]:
    return ops.store.search(body.query, body.exclude, body.offset)


@router.get("/batches")
def batches(ops: Ops) -> list[dict[str, Any]]:
    return ops.planning.summaries()


@router.post("/batches")
def add_batch(body: schemas.NewBatch, ops: Ops) -> JSONResponse:
    if body.sample:
        columns = demo_columns(ops.config.samples, body.sample, body.lang)
        name = body.name or NAMES[body.sample]
    elif body.name:
        line = ops.store.line(body.line_id) if body.line_id else ops.store.lines()[0]
        settings = body.settings or Settings.model_validate_json(line["settings"])
        empty = Data(settings, [], [], schemas.Constraints())
        columns = batch_columns(empty) | {"actual": "[]", "sample": 0}
        name = body.name
    else:
        raise bad_fields([{"path": "name", "message": "A batch needs a name"}])
    return created(ops.planning.batch(ops.store.add_batch(columns | {"name": name})))


@router.get("/batches/{batch_id}")
def batch(batch_id: str, ops: Ops) -> dict[str, Any]:
    return ops.planning.batch(batch_id)


@router.patch("/batches/{batch_id}")
def change_batch(batch_id: str, body: schemas.BatchPatch, ops: Ops) -> dict[str, Any]:
    for what in ("coils", "orders"):
        _unique_ids(what, getattr(body, what) or [])
    columns: dict[str, Any] = {}
    if body.name is not None:
        columns["name"] = body.name
    if body.actual is not None:
        columns["actual"] = dumps([r.model_dump(mode="json") for r in body.actual])
    parts = ("settings", "coils", "orders", "constraints")
    if any(getattr(body, p) is not None for p in parts):
        # a wrong `rev` is caught when saving, so it does no harm if the other parts read here are already outdated
        old = load_batch(ops.store.batch(batch_id))
        new = {p: getattr(old, p) if getattr(body, p) is None else getattr(body, p) for p in parts}
        columns |= batch_columns(Data(**new))
    ops.store.change_batch(batch_id, body.rev, columns)
    return ops.planning.batch(batch_id)


def _unique_ids(what: str, rows: Sequence[CoilRow | OrderRow]) -> None:
    seen: set[str] = set()
    twice = []
    for i, row in enumerate(rows):
        if row.id in seen:
            twice.append({"path": f"{what}.{i}.id", "message": f"{row.id!r} is used more than once"})
        seen.add(row.id)
    if twice:
        raise bad_fields(twice)


@router.post("/batches/{batch_id}/duplicate")
def duplicate_batch(batch_id: str, ops: Ops) -> JSONResponse:
    row = ops.store.batch(batch_id)
    copied = ("sample", "coil_count", "order_count", "grades", "data_key", "settings", "constraints", "coils", "orders", "actual")
    values = {k: row[k] for k in copied} | {"name": f"{row['name'][:190]} (copy)"}
    return created(ops.planning.batch(ops.store.add_batch(values)))


@router.delete("/batches/{batch_id}")
async def delete_batch(batch_id: str, ops: Ops) -> dict[str, bool]:
    await ops.jobs.drop_batch(batch_id)
    await asyncio.to_thread(ops.store.delete_batch, batch_id)
    return {"ok": True}


# --- import ----------------------------------------------------------------------------------------------------------


def _upload(file: UploadFile) -> bytes:
    data = file.file.read(UPLOAD_MB * 1024 * 1024 + 1)
    if len(data) > UPLOAD_MB * 1024 * 1024:
        raise ApiError(413, "too_large", f"The file is larger than {UPLOAD_MB} MB.", max_mb=UPLOAD_MB)
    return data


def _import(work: Callable[..., dict[str, Any]], file: UploadFile, *args: Any) -> dict[str, Any]:
    try:
        return work(_upload(file), file.filename or "", *args)
    except importer.ImportProblem as e:
        raise ApiError(400, e.code, e.message, **e.params) from e


@router.post("/import/inspect")
def import_inspect(
    file: Annotated[UploadFile, File()],
    kind: Annotated[schemas.Kind, Form()],
    ops: Ops,
    sheet: Annotated[str | None, Form(max_length=200)] = None,
) -> dict[str, Any]:
    return _import(importer.inspect, file, kind, sheet or None)


@router.post("/import/read")
def import_read(file: Annotated[UploadFile, File()], options: Annotated[str, Form()]) -> dict[str, Any]:
    try:
        wanted = TypeAdapter(dict[str, Any]).validate_json(options)
    except ValidationError as e:
        raise bad_fields([{"path": "options", "message": "This has to be a JSON object"}]) from e
    return _import(importer.read, file, wanted)


@router.get("/templates/{kind}.xlsx")
def template(
    kind: schemas.Kind, width_unit: schemas.WidthUnit = "mm", weight_unit: schemas.WeightUnit = "kg", lang: Lang = "en"
) -> Response:
    data = importer.template(kind, width_unit, weight_unit, downloads.language(lang))
    return downloads.download(data, downloads.XLSX, f"coilmin-{kind}", "xlsx")


# --- searches --------------------------------------------------------------------------------------------------------


@router.post("/batches/{batch_id}/solve")
async def solve(batch_id: str, body: schemas.Solve, ops: Ops) -> JSONResponse:
    def prepare() -> tuple[Any, Data, list[Any]]:
        row = ops.store.batch(batch_id)
        if row["running_job"]:
            raise ApiError(409, "already_running", "A search for this batch is already running.", job=row["running_job"])
        if body.locked:
            ops.planning.check_locks(row, body.locked)
        return row, load_batch(row), json.loads(ops.store.plan(body.start_plan)["runs"]) if body.start_plan else []

    await ops.jobs.settle(batch_id)
    row, data, start = await asyncio.to_thread(prepare)
    locked = [r.model_dump(mode="json") for r in body.locked]
    return JSONResponse({"job": await ops.jobs.submit(batch_id, row["name"], data, body.seconds, locked, start, body.name)}, 202)


def job_json(ops: Services, job_id: str) -> dict[str, Any]:
    row = ops.store.job(job_id)
    error = json.loads(row["error"]) if row["error"] else None
    return {k: row[k] for k in ("id", "batch_id", "state", "seconds", "started_at", "plan_id")} | {"error": error}


@router.get("/jobs/{job_id}")
def job(job_id: str, ops: Ops) -> dict[str, Any]:
    return job_json(ops, job_id)


@router.get("/jobs/{job_id}/events", response_class=EventSourceResponse, dependencies=[Depends(job)])
async def job_events(job_id: str, ops: Ops) -> AsyncIterator[dict[str, Any]]:
    async for event in ops.jobs.follow(job_id):
        yield event


@router.post("/jobs/{job_id}/stop")
async def stop_job(job_id: str, ops: Ops) -> dict[str, Any]:
    await ops.jobs.stop(job_id)
    return await asyncio.to_thread(job_json, ops, job_id)


# --- plans -----------------------------------------------------------------------------------------------------------


@router.get("/plans/{plan_id}")
def plan(plan_id: str, ops: Ops) -> dict[str, Any]:
    return ops.planning.plan(plan_id)


@router.patch("/plans/{plan_id}")
def rename_plan(plan_id: str, body: schemas.Rename, ops: Ops) -> dict[str, Any]:
    ops.store.rename_plan(plan_id, body.name)
    return ops.planning.plan(plan_id)


@router.delete("/plans/{plan_id}")
def delete_plan(plan_id: str, ops: Ops) -> dict[str, bool]:
    ops.store.delete_plan(plan_id)
    return {"ok": True}


@router.post("/batches/{batch_id}/check")
async def check(batch_id: str, body: schemas.Check, request: Request, ops: Ops) -> dict[str, Any]:
    async with ops.checks.setdefault(batch_id, asyncio.Lock()):
        if await request.is_disconnected():  # the browser drops the last check at every further edit
            raise ApiError(400, "bad_request", "The connection was closed too early.")
        return await asyncio.to_thread(ops.planning.check, batch_id, body.runs, body.floor_from)


@router.post("/batches/{batch_id}/plans")
def add_plan(batch_id: str, body: schemas.EditedPlan, ops: Ops) -> JSONResponse:
    columns = ops.planning.edited_plan(batch_id, body.runs, body.floor_from) | {"name": body.name}
    if columns["feasible"]:  # the certificate of an impossible plan says so itself
        columns["verified"] = verify(ops.processes, ops.config.checker, columns)
    return created(ops.planning.plan(ops.store.add_plan(batch_id, columns)))


@router.post("/batches/{batch_id}/advice")
async def coil_advice(batch_id: str, body: schemas.Advice, request: Request, ops: Ops) -> list[dict[str, Any]]:
    data = await asyncio.to_thread(lambda: load_batch(ops.store.batch(batch_id)))
    async with ops.advisor:
        unwanted = threading.Event()
        work = asyncio.create_task(asyncio.to_thread(advice, ops.processes, data, body.step_mm, ops.config.workers, unwanted))
        while not work.done():
            if await request.is_disconnected():  # the user has moved on, and the next request is waiting for this one
                unwanted.set()
            await asyncio.wait([work], timeout=0.5)
        return work.result()


@router.get("/plans/{plan_id}/certificate.json")
def certificate_json(plan_id: str, ops: Ops) -> Response:
    return downloads.certificate_json(ops.store.plan(plan_id))


@router.get("/plans/{plan_id}/certificate.html")
def certificate_html(plan_id: str, ops: Ops, lang: Lang = "en", view: Literal["1"] | None = None) -> Response:
    renderer = ops.config.checker / "html" / "render.py"
    return downloads.certificate_html(ops.store.plan(plan_id), lang, renderer, inline=view is not None)


@router.get("/plans/{plan_id}/tickets.pdf")
def tickets_pdf(plan_id: str, ops: Ops, lang: Lang = "en", paper: Literal["a4", "letter"] = "a4") -> Response:
    return downloads.tickets_pdf(ops.store.plan(plan_id), lang, paper)


@router.get("/plans/{plan_id}/plan.xlsx")
def plan_xlsx(plan_id: str, ops: Ops, lang: Lang = "en") -> Response:
    return downloads.plan_xlsx(ops.store.plan(plan_id), lang)


@router.get("/plans/{plan_id}/plan.csv")
def plan_csv(plan_id: str, ops: Ops) -> Response:
    return downloads.plan_csv(ops.store.plan(plan_id))
