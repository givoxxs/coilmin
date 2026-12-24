"""Files made from stored plans: names, headers, and the code that writes them."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import unicodedata
from functools import lru_cache
from pathlib import Path
from types import ModuleType
from urllib.parse import quote

from coilmin.domain import Settings
from fastapi.responses import Response

from . import exporter, tickets
from .errors import ApiError
from .planning import plan_issues, stored_view

LANGUAGES = ("en", "vi")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_NAME = 120

# The certificate page brings its own scripts. The sandbox gives it an origin of its own, so even a page made from hostile
# batch data cannot call this server in the name of the person who looks at it.
PAGE_CSP = (
    "sandbox allow-scripts allow-modals allow-downloads; default-src 'none'; script-src 'unsafe-inline'; "
    "style-src 'unsafe-inline'; img-src data:; font-src data:; worker-src blob:; base-uri 'none'; form-action 'none'; "
    "frame-ancestors 'self'"
)


def language(lang: str) -> str:
    return lang if lang in LANGUAGES else "en"


def file_name(*parts: str) -> str:
    """Readable on every system: no path separators, no control or direction-changing characters, no leading dot."""
    text = " - ".join(parts)
    text = "".join("_" if c in '/\\:*?"<>|' else c for c in text if unicodedata.category(c)[0] != "C")
    return " ".join(text.split()).strip(". ")[:MAX_NAME].rstrip(". ") or "coilmin"


def attachment(name: str) -> str:
    """Content-Disposition with the real name (RFC 5987) and a plain one for old programs."""
    plain = unicodedata.normalize("NFKD", name.replace("đ", "d").replace("Đ", "D"))
    plain = "".join(c if c.isascii() else "_" for c in plain if not unicodedata.combining(c))
    return f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(name, safe='')}"


def download(data: bytes | str, media_type: str, stem: str, extension: str) -> Response:
    return Response(data, media_type=media_type, headers={"Content-Disposition": attachment(f"{stem}.{extension}")})


def _names(plan: sqlite3.Row) -> tuple[str, str]:
    return plan["title"], plan["name"]


def _parts(plan: sqlite3.Row) -> tuple[dict, Settings, str]:
    return stored_view(plan), Settings.model_validate_json(plan["settings"]), " - ".join(_names(plan))


def certificate_json(plan: sqlite3.Row) -> Response:
    return download(plan["certificate"], "application/json", file_name(*_names(plan), "certificate"), "json")


def certificate_html(plan: sqlite3.Row, lang: str, renderer: Path, inline: bool) -> Response:
    page = _page_module(renderer).render(json.loads(plan["certificate"]), language(lang))
    answer = download(page, "text/html", file_name(*_names(plan), "certificate"), "html")
    answer.headers["Content-Security-Policy"] = PAGE_CSP
    answer.headers["X-Frame-Options"] = "SAMEORIGIN"
    if inline:
        answer.headers["Content-Disposition"] = "inline"
    return answer


@lru_cache(maxsize=1)
def _page_module(path: Path) -> ModuleType:
    """The page belongs to the checker, which is deliberately not part of any Python package of ours."""
    if not path.is_file():
        raise ApiError(503, "not_installed", "The certificate page is not installed on this server.")
    spec = importlib.util.spec_from_file_location("coilmin_certificate_page", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tickets_pdf(plan: sqlite3.Row, lang: str, paper: str) -> Response:
    view, settings, title = _parts(plan)
    data = tickets.tickets_pdf(view, settings, title, language(lang), paper)
    return download(data, "application/pdf", file_name(*_names(plan), "tickets"), "pdf")


def plan_xlsx(plan: sqlite3.Row, lang: str) -> Response:
    view, settings, title = _parts(plan)
    planned = {order["id"] for order in view["orders"]}
    unserved = {i["id"]: i["order"] for i in plan_issues(plan) if "order" in i and i["id"] not in planned}
    data = exporter.plan_xlsx(view, settings, title, language(lang), list(unserved.values()))
    return download(data, XLSX, file_name(*_names(plan)), "xlsx")


def plan_csv(plan: sqlite3.Row) -> Response:
    view, settings, _ = _parts(plan)
    return download(exporter.plan_csv(view, settings), "text/csv; charset=utf-8", file_name(*_names(plan)), "csv")
