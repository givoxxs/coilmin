"""One shape for every error a client can see: {"error": {"code", "message", "params"}}."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

CODES = {400: "bad_request", 401: "login_required", 404: "not_found", 405: "method_not_allowed", 413: "too_large"}
MAX_FIELDS = 100  # a file with one wrong column would otherwise give thousands


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, headers: Mapping[str, str] | None = None, **params: Any):
        super().__init__(message)
        self.status, self.code, self.message, self.headers, self.params = status, code, message, headers, params

    def response(self) -> JSONResponse:
        body = {"error": {"code": self.code, "message": self.message, "params": self.params}}
        return JSONResponse(body, self.status, headers=dict(self.headers or {}))


def not_found(what: str) -> ApiError:
    return ApiError(404, f"{what}_not_found", f"This {what} does not exist (any more).")


def bad_fields(fields: list[dict[str, str]]) -> ApiError:
    text = f"{fields[0]['path']}: {fields[0]['message']}" if fields else "Some values are not valid."
    return ApiError(422, "validation_failed", text, fields=fields[:MAX_FIELDS], count=len(fields))


def describe(errors: list[Any], skip: int = 0) -> list[dict[str, str]]:
    """Pydantic's error list as paths like `coils.3.width_mm`; `skip` drops leading parts such as "body"."""
    return [
        {"path": ".".join(str(p) for p in e["loc"][skip:]), "message": e["msg"].removeprefix("Value error, ")} for e in errors
    ]


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error(request: Request, e: ApiError) -> JSONResponse:
        return e.response()

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, e: HTTPException) -> JSONResponse:
        message = "There is nothing at this address." if e.status_code == 404 else str(e.detail)
        return ApiError(e.status_code, CODES.get(e.status_code, "http_error"), message, e.headers).response()

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, e: RequestValidationError) -> JSONResponse:
        errors = e.errors()
        if any(x["type"] == "json_invalid" for x in errors):
            return ApiError(400, "bad_json", "The request body is not valid JSON.").response()
        return bad_fields(describe(errors, skip=1)).response()
