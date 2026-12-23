"""Turns a certificate into one self-contained HTML page that re-checks itself in the reader's browser.

Standard library only. The page contains the certificate, the JavaScript checker and the viewer from template.html, makes no
network requests, and works from disk.
"""

import base64
import hashlib
import html
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
LANGUAGES = ("en", "vi")


def render(certificate: dict, lang: str = "en") -> str:
    template = (HERE / "template.html").read_text("utf-8")
    title = certificate.get("title")
    parts = {
        "LANG": lang if lang in LANGUAGES else "en",
        "TITLE": html.escape(title) if isinstance(title, str) else "",
        "CERTIFICATE": _json_for_script(certificate),
        "CHECKER": _checker_for_page(),
    }
    # One pass, so that a title such as "{{CHECKER}}" stays a title.
    page = re.sub(r"\{\{(LANG|TITLE|CERTIFICATE|CHECKER)\}\}", lambda match: parts[match[1]], template)
    return page.replace("{{CSP}}", _policy(page), 1)


def _checker_for_page() -> str:
    """The JavaScript checker without its command line and its exports: such a text also runs as a classic script, in a worker."""
    library, command_line, _ = (HERE.parent / "js" / "coilmin-check.js").read_text("utf-8").partition("\n// Command line\n")
    if not command_line:
        raise ValueError("coilmin-check.js has no section 'Command line'")
    return re.sub(r"^export ", "", library, flags=re.MULTILINE)


def _json_for_script(value: object) -> str:
    """JSON that cannot end its script element: ASCII only, and without the characters that HTML gives a meaning."""
    text = json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    return text.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")


def _policy(page: str) -> str:
    """Allows exactly the scripts and the style sheet of this page, a worker made by them, and no connections at all."""
    scripts = re.findall(r'<script type="module"[^>]*>(.*?)</script>', page, re.DOTALL)
    styles = re.findall(r"<style>(.*?)</style>", page, re.DOTALL)
    return "; ".join(
        [
            "default-src 'none'",
            f"script-src {_hashes(scripts)}",
            f"style-src {_hashes(styles)}",
            "worker-src blob:",
            "img-src data:",
            "connect-src 'none'",
            "base-uri 'none'",
            "form-action 'none'",
        ]
    )


def _hashes(blocks: list[str]) -> str:
    return " ".join(f"'sha256-{base64.b64encode(hashlib.sha256(block.encode()).digest()).decode()}'" for block in blocks)
