"""Checks that come before every request, and the headers that go with every answer."""

from __future__ import annotations

import asyncio
import logging
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .access import COOKIE, Access
from .config import UPLOAD_MB
from .errors import ApiError

log = logging.getLogger("coilmin.server")

MAX_BODY = (UPLOAD_MB + 1) * 1024 * 1024  # room for the form around the largest file
SKIP_BODY = 8 * MAX_BODY  # read and dropped, so that the browser gets to see the answer

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
OPEN_PATHS = {"/api/health", "/api/session", "/api/login"}

APP_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; img-src 'self' data: blob:; "
    "font-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
HEADERS = {
    "Content-Security-Policy": APP_CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",  # not no-referrer: browsers would then send "Origin: null" with our own requests
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), geolocation=(), microphone=(), payment=(), usb=()",
}


class Guard:
    def __init__(self, app: ASGIApp, hosts: frozenset[str] | None, access: Access):
        self._app = app
        self._hosts = hosts
        self._access = access

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        path = scope["path"].removeprefix(scope.get("root_path", ""))  # what the router will look at
        is_api = path == "/api" or path.startswith("/api/")
        started = False

        async def send_with_headers(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                headers = MutableHeaders(scope=message)
                for name, value in HEADERS.items():
                    headers.setdefault(name, value)
                if is_api:
                    headers.setdefault("Cache-Control", "no-store")
            await send(message)

        try:
            request = Request(scope)
            if path != "/api/health":  # says nothing worth protecting; load balancers ask by address
                self._check_host(request.headers)
            if is_api:
                if request.method not in SAFE_METHODS:
                    check_origin(request.headers)
                if path not in OPEN_PATHS and self._access.required:
                    token = request.cookies.get(COOKIE)
                    if not await asyncio.to_thread(self._access.signed_in, token):
                        raise ApiError(401, "login_required", "Please sign in.")
            await self._app(scope, await _limited(request.headers, receive), send_with_headers)
        except ApiError as e:
            await e.response()(scope, receive, send_with_headers)
        except Exception:
            log.exception("unexpected error in %s %s", scope["method"], scope["path"])
            if started:
                raise
            answer = ApiError(500, "internal_error", "Something went wrong on the server. See the server log.").response()
            await answer(scope, receive, send_with_headers)

    def _check_host(self, headers: Headers) -> None:
        """Against DNS rebinding: a foreign page must not reach us under its own name."""
        name = headers.get("host", "").strip().lower()
        if not name.endswith("]"):  # an IPv6 address without a port
            name = name.rpartition(":")[0] or name
        if self._hosts is not None and name.rstrip(".") not in self._hosts:
            text = f"This server does not answer to the name {name[:100]!r}. Add it to COILMIN_HOSTS if it should."
            raise ApiError(400, "unknown_host", text, host=name[:100])


def check_origin(headers: Headers) -> None:
    """Only our own pages may change anything. Programs other than browsers send neither header and carry no cookie that
    somebody else could abuse."""
    site = headers.get("sec-fetch-site")
    origin = headers.get("origin")
    if site is not None:  # browsers set it themselves, and unlike Origin it survives a proxy that rewrites Host
        ok = site in ("same-origin", "none")
    elif origin is not None:
        theirs = _authority(origin)
        ok = theirs is not None and theirs == _authority("//" + headers.get("host", ""), urlsplit(origin).scheme)
    else:
        ok = True
    if not ok:
        raise ApiError(403, "cross_origin", "Requests from other web sites are not allowed.")


def _authority(url: str, scheme: str = "") -> tuple[str, int | None] | None:
    try:
        parts = urlsplit(url, scheme)
        port = parts.port or {"http": 80, "https": 443}.get(parts.scheme)
    except ValueError:
        return None
    return (parts.hostname, port) if parts.hostname else None


async def _limited(headers: Headers, receive: Receive) -> Receive:
    """Read the whole body, at most MAX_BODY bytes of it, whatever Content-Length says or does not say."""
    parts: list[bytes] = []
    size = 0
    more = True
    while more:
        message = await receive()
        if message["type"] == "http.disconnect":
            raise ApiError(400, "bad_request", "The connection was closed too early.")
        size += len(message.get("body", b""))
        more = message.get("more_body", False)
        if size <= MAX_BODY:
            parts.append(message.get("body", b""))
        elif size > SKIP_BODY:
            break
    if size > MAX_BODY:
        raise ApiError(413, "too_large", f"The request is larger than {UPLOAD_MB} MB.", max_mb=UPLOAD_MB)
    whole: Message | None = {"type": "http.request", "body": b"".join(parts), "more_body": False}

    async def replay() -> Message:
        nonlocal whole
        if whole is not None:
            message, whole = whole, None
            return message
        return await receive()

    return replay
