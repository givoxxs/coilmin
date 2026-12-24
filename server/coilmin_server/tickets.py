"""Slit tickets: one page per run for the operator at the slitter, readable at arm's length and in black and white."""

from __future__ import annotations

import io
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from coilmin.domain import Settings
from reportlab import rl_config
from reportlab.graphics.barcode.code128 import Code128Auto
from reportlab.lib.pagesizes import A4, letter
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from .exporter import Units, digits_needed, number

rl_config.useA85 = 0  # writing the pages as text makes the file larger and takes longer, and nothing needs that any more

FONTS = Path(__file__).parent / "fonts"
PLAIN, BOLD = "CoilminCondensed-Regular", "CoilminCondensed-Bold"
MARGIN = 30
LEADING = 1.12  # distance of lines, in font sizes
FEET_PER_M = 1 / 0.3048

BLACK, DARK, MIDDLE, LIGHT, PALE = 0.0, 0.33, 0.6, 0.86, 0.95

# Height of a table row. When rows of the good height do not fit, they shrink down to the least one, because one page per run
# is worth more than large print. Only when that is not enough either, the table goes on on the next page.
ROW_MOST, ROW_GOOD, ROW_LEAST = 23, 15, 11.7
MAX_BOXES = 4  # places for actual weights when a strip is cut across into several coils

TEXT: dict[str, tuple[str, str]] = {
    "ticket": ("Slit ticket", "Phiếu xả băng"),
    "page": ("Page {n} of {m}", "Trang {n} / {m}"),
    "run": ("Run", "Lần xả"),
    "setup": ("Setup", "Bộ dao"),
    "same_setup": ("Same setup as previous run", "Giữ nguyên bộ dao của lần xả trước"),
    "other_scrap": ("Same setup, but set the cut for the scrap strip", "Giữ nguyên bộ dao, chỉ dời dao cắt băng phế"),
    "new_setup": ("New setup", "Canh dao theo phiếu này"),
    "coil": ("Coil", "Cuộn"),
    "grade": ("Grade", "Mác thép"),
    "thickness": ("Thickness", "Độ dày"),
    "width": ("Width", "Khổ"),
    "weight": ("Weight", "Khối lượng"),
    "location": ("Location", "Vị trí kho"),
    "no_barcode": ("No barcode: this coil id does not fit into one.", "Mã cuộn này không in được thành mã vạch, hãy nhập tay."),
    "whole": ("Use the whole coil: {kg}, about {m}", "Dùng cả cuộn: {kg}, khoảng {m}"),
    "part": ("Use only {kg} of this coil, about {m}", "Chỉ dùng {kg} của cuộn này, khoảng {m}"),
    "last_part": ("Use the rest of this coil: {kg}, about {m}", "Dùng hết phần còn lại của cuộn: {kg}, khoảng {m}"),
    "rest": ("Back to stock: {kg}", "Phần cuộn còn lại, nhập lại kho: {kg}"),
    "next_run": ("Leave the coil on: run {n} goes on with it", "Để cuộn trên máy: lần xả {n} dùng tiếp"),
    "later_run": ("Keep the rest for run {n}", "Để dành phần còn lại cho lần xả {n}"),
    "nothing_back": ("Nothing goes back to stock", "Không có gì nhập lại kho"),
    "remnant_back": ("Leftover width back to stock: {w}", "Băng dư nhập kho: khổ {w}"),
    "after_ends": ("Weights without head and tail", "Khối lượng ở đây đã trừ phần đầu và đuôi cuộn cắt bỏ"),
    "lengths": ("Cut across into {n} equal lengths of about {m}", "Cắt ngang thành {n} đoạn đều nhau, mỗi đoạn khoảng {m}"),
    "no_cross_cut": ("No cross cut: one length", "Không chia đoạn, mỗi băng cuốn thành một cuộn"),
    "reference": ("Reference edge", "Mép chuẩn"),
    "strip": ("Strip", "Băng"),
    "order": ("Order", "Đơn hàng"),
    "customer": ("Customer", "Khách hàng"),
    "knife_from": ("Cut at", "Vị trí dao"),
    "knife_to": ("Cut at", "Vị trí dao"),
    "knives": ("from reference edge", "tính từ mép chuẩn"),
    "each": ("Per coil", "Mỗi cuộn băng"),
    "pieces": ("Coils", "Số cuộn băng"),
    "actual": ("Actual weight", "Cân thực tế"),
    "edge": ("Edge trim", "Biên xén"),
    "remnant": ("Leftover, back to stock", "Băng dư, nhập kho"),
    "scrap": ("Scrap strip", "Băng phế"),
    "goes_on": ("Continued on the next page", "Xem tiếp trang sau"),
    "coil_weight": ("Actual coil weight", "Cân cả cuộn trước khi xả"),
    "rest_weight": ("Actual weight of the rest", "Cân phần cuộn còn lại"),
    "operator": ("Operator, signature", "Thợ đứng máy, ký tên"),
    "date": ("Date, shift", "Ngày, ca"),
    "remarks": ("Remarks", "Ghi chú"),
    "warning": (
        "Do not cut. This run breaks a rule, ask the planner.",
        "KHÔNG ĐƯỢC CẮT. Lần xả này vi phạm quy tắc, hãy hỏi người lập kế hoạch.",
    ),
    "no_runs": ("This plan has no runs, so there is nothing to cut.", "Kế hoạch này không có lần xả nào."),
}  # fmt: skip


def tickets_pdf(view: dict[str, Any], settings: Settings, title: str, lang: str, paper: str) -> bytes:
    _load_fonts()
    book = _Book(view, settings, title, "vi" if lang == "vi" else "en", letter if paper == "letter" else A4)
    return book.render()


@lru_cache(maxsize=1)
def _load_fonts() -> None:
    for name in (PLAIN, BOLD):
        pdfmetrics.registerFont(TTFont(name, FONTS / f"{name}.ttf"))


def _width(text: str, font: str, size: float) -> float:
    return pdfmetrics.stringWidth(text, font, size)


def _clean(text: str) -> str:
    """What the font can show. It has "ộ" in one piece but cannot stack accents, and it has Latin letters only."""
    known = pdfmetrics.getFont(PLAIN).face.charToGlyph
    out = ""
    for c in unicodedata.normalize("NFC", text):
        simpler = [c] if ord(c) in known else unicodedata.normalize("NFKD", c)
        if c.isprintable():
            out += "".join(x for x in simpler if ord(x) in known) or "?"
    return out


def _wrap(text: str, font: str, size: float, width: float) -> list[str]:
    """Lines no wider than `width`; words that are too long are broken, after a sign like - or / where there is one."""
    lines = [""]
    for word in text.split():
        candidate = f"{lines[-1]} {word}".strip()
        if _width(candidate, font, size) <= width:
            lines[-1] = candidate
            continue
        if lines[-1]:
            lines.append("")
        while _width(word, font, size) > width and len(word) > 1:
            cut = next(n for n in range(len(word) - 1, 0, -1) if n == 1 or _width(word[:n], font, size) <= width)
            cut = next((n for n in range(cut, cut // 2, -1) if word[n - 1] in "-/_.,;+"), cut)
            lines[-1] = word[:cut]
            lines.append("")
            word = word[cut:]
        lines[-1] = word
    return lines


def _fit(text: str, font: str, width: float, most: float, least: float, height: float) -> tuple[float, list[str]]:
    """The size and lines that fill the box best: one line if it is not much smaller, else as large as possible.

    Below the least size the text is cut off, with dots to show it.
    """
    in_one_line = min(most, width / max(1e-9, _width(text, font, 1)) * 0.999)
    if in_one_line >= max(least, 0.55 * most):
        return in_one_line, [text]
    size = most
    while True:
        lines = _wrap(text, font, size, width)
        room = max(1, int(height / (size * LEADING)))
        if len(lines) <= room:
            return size, lines
        if size <= least:
            last = lines[room - 1]
            while last and _width(last + "…", font, size) > width:
                last = last[:-1]
            return size, [*lines[: room - 1], last + "…"]
        size = max(least, size - 0.5)


@dataclass(frozen=True)
class Sheet:
    """One page: a run, or a part of it when it has very many strips."""

    run: int  # its place in the plan, from 0
    rows: list[dict[str, Any]]
    first: bool
    last: bool
    foot: float


class _Book:
    def __init__(self, view: dict[str, Any], settings: Settings, title: str, lang: str, size: tuple[float, float]):
        self.view, self.settings, self.title, self.lang = view, settings, _clean(title), lang
        self.units = Units.of(settings)
        self.width, self.height = size
        self.right = self.width - MARGIN
        self.inner = self.width - 2 * MARGIN
        self.customers = {o["id"]: _clean(o["customer"]) for o in view["orders"]}
        self.broken = {p["where"] for p in view["problems"]}
        self.runs_of: dict[str, list[int]] = {}  # numbers of the runs that use a coil
        for r in view["runs"]:
            self.runs_of.setdefault(r["coil"], []).append(r["n"])
        self.out = io.BytesIO()
        self.canvas = Canvas(self.out, pagesize=size)
        self.canvas.setTitle(f"{self.say('ticket')} - {self.title}")
        self.canvas.setCreator("Coilmin")

    def say(self, key: str, **values: Any) -> str:
        return TEXT[key][self.lang == "vi"].format(**values)

    # numbers as the operator reads them

    def length(self, mm: float, digits: int | None = None) -> str:
        if self.units.inch:
            return number(self.units.length(mm), 4, self.lang)
        return number(mm, 3, self.lang, least=0) if digits is None else number(mm, digits, self.lang)

    def mass(self, kg: float) -> str:
        return number(self.units.mass(kg), 3 if self.units.weight == "t" else 0, self.lang)

    def mass_unit(self, kg: float) -> str:
        return f"{self.mass(kg)} {self.units.weight}"

    def run_length(self, run: dict[str, Any], kg: float) -> str:
        metres = kg * 1000 / (run["width_mm"] * run["thickness_mm"] * self.settings.density_g_cm3)
        return f"{number(metres * FEET_PER_M, 0, self.lang)} ft" if self.units.inch else f"{number(metres, 0, self.lang)} m"

    # drawing

    def text(
        self, x: float, y: float, text: str, size: float, font: str = PLAIN, align: str = "left", gray: float = BLACK
    ) -> None:
        c = self.canvas
        c.setFillGray(gray)
        c.setFont(font, size)
        {"left": c.drawString, "right": c.drawRightString, "center": c.drawCentredString}[align](x, y, text)

    def fitted(
        self, x: float, top: float, width: float, height: float, text: str, most: float, least: float, font: str = BOLD
    ) -> None:
        """Text in a box, its first line hanging from `top`."""
        size, lines = _fit(text, font, width, most, least, height)
        for k, line in enumerate(lines):
            self.text(x, top - size * (0.8 + LEADING * k), line, size, font)

    def line(self, x0: float, y0: float, x1: float, y1: float, weight: float = 0.6, gray: float = BLACK) -> None:
        self.canvas.setStrokeGray(gray)
        self.canvas.setLineWidth(weight)
        self.canvas.line(x0, y0, x1, y1)

    def box(self, x: float, y: float, w: float, h: float, fill: float | None = None, border: float | None = 0.8) -> None:
        if fill is not None:
            self.canvas.setFillGray(fill)
        self.canvas.setStrokeGray(BLACK)
        self.canvas.setLineWidth(border or 0)
        self.canvas.rect(x, y, w, h, stroke=int(border is not None), fill=int(fill is not None))

    def hatch(self, x: float, y: float, w: float, h: float) -> None:
        c = self.canvas
        c.saveState()
        clip = c.beginPath()
        clip.rect(x, y, w, h)
        c.clipPath(clip, stroke=0, fill=0)
        at = x - h
        while at < x + w:
            self.line(at, y, at + h, y + h, 0.5, DARK)
            at += 3.5
        c.restoreState()

    # pages

    def render(self) -> bytes:
        runs = self.view["runs"]
        if not runs:
            self.text(MARGIN, self.height - 60, self.title, 16, BOLD)
            self.text(MARGIN, self.height - 84, self.say("no_runs"), 12)
            self.canvas.showPage()
        # The table decides how many pages a run needs, so all of them are divided up before the first page is drawn.
        sheets = [sheet for k in range(len(runs)) for sheet in self._divide(k)]
        for page, sheet in enumerate(sheets, 1):
            self._page(sheet, page, len(sheets))
            self.canvas.showPage()
        self.canvas.save()
        return self.out.getvalue()

    TOP = 260  # height of everything above the table on the first page of a run
    TOP_NEXT = 88  # the same on its further pages
    TABLE_HEAD = 30
    FOOT, FOOT_SMALL, NO_FOOT = 92, 44, 18

    def _divide(self, k: int) -> list[Sheet]:
        """The table rows of a run for each of its pages."""
        rows = []
        n = 0
        for p in self.view["runs"][k]["pieces"]:
            n += p["kind"] == "strip"
            rows.append(p | {"number": n})
        for foot, high in ((self.FOOT, ROW_GOOD), (self.FOOT_SMALL, ROW_LEAST)):
            if len(rows) * high <= self._space(True, foot):
                return [Sheet(k, rows, True, True, foot)]
        sheets: list[Sheet] = []
        while len(rows) * ROW_GOOD > self._space(not sheets, self.FOOT):
            room = min(len(rows) - 1, int(self._space(not sheets, self.NO_FOOT) / ROW_GOOD))
            sheets.append(Sheet(k, rows[:room], not sheets, False, self.NO_FOOT))
            rows = rows[room:]
        return [*sheets, Sheet(k, rows, False, True, self.FOOT)]

    def _space(self, first: bool, foot: float) -> float:
        """What is left for the rows of the table."""
        return self.height - 2 * MARGIN - (self.TOP if first else self.TOP_NEXT) - self.TABLE_HEAD - foot

    def _page(self, sheet: Sheet, page: int, pages: int) -> None:
        k = sheet.run
        run = self.view["runs"][k]
        change = "new_setup"
        if k > 0 and self.view["runs"][k - 1]["setup"] == run["setup"]:
            before, now = ([p["width_mm"] for p in r["pieces"] if p["kind"] == "scrap"] for r in (self.view["runs"][k - 1], run))
            change = "same_setup" if now in ([], before) else "other_scrap"
        y = self.height - MARGIN
        self.text(MARGIN, y - 9, self.say("ticket"), 11, BOLD)
        left = MARGIN + _width(self.say("ticket"), BOLD, 11) + 10
        where = self.say("page", n=page, m=pages)
        room = self.right - left - _width(where, BOLD, 11) - 12
        size, (name, *_) = _fit(self.title, PLAIN, room, 10, 10, 12)
        self.text(left, y - 9, name, size, gray=DARK)
        self.text(self.right, y - 9, where, 11, BOLD, "right")
        self.line(MARGIN, y - 15, self.right, y - 15, 1.2)
        y -= 20
        if sheet.first:
            y = self._identity(run, change, y)
            y = self._facts(run, y)
            y = self._use(run, y)
            self._drawing(run, y)
            y = self.height - MARGIN - self.TOP
        else:
            self.fitted(MARGIN, y - 6, self.inner - 150, 50, _clean(run["coil"]), 34, 12)
            self.text(self.right, y - 32, f"{self.say('run')} {run['n']}", 26, BOLD, "right")
            y = self.height - MARGIN - self.TOP_NEXT
        self._table(run, sheet, y)
        if sheet.last:
            self._foot(run, sheet.foot)

    def _identity(self, run: dict[str, Any], change: str, top: float) -> float:
        """Coil id with barcode on the left, run and setup on the right."""
        side = 158
        x = self.right - side
        coil = _clean(run["coil"])
        self.text(MARGIN, top - 9, self.say("coil"), 9, gray=DARK)
        self.fitted(MARGIN, top - 11, self.inner - side - 14, 46, coil, 46, 13)
        self._barcode(run["coil"], MARGIN, top - 90, self.inner - side - 14, 30)

        self.box(x, top - 92, side, 90, border=1.2)
        self.text(x + 8, top - 13, self.say("run"), 9, gray=DARK)
        self.text(x + 8, top - 44, str(run["n"]), 34, BOLD)
        self.line(x + side / 2, top - 2, x + side / 2, top - 56)
        self.text(x + side / 2 + 8, top - 13, self.say("setup"), 9, gray=DARK)
        self.text(x + side / 2 + 8, top - 44, str(run["setup"]), 34, BOLD)
        self.line(x, top - 56, x + side, top - 56)
        if not self.broken.isdisjoint((f"run {run['n']}", f"run {run['n']}, coil {run['coil']}", f"coil {run['coil']}")):
            self.box(x, top - 92, side, 36, fill=BLACK)
            size, lines = _fit(self.say("warning"), BOLD, side - 12, 11, 8, 32)
            for n, text in enumerate(lines):
                self.text(x + 6, top - 68 - n * size * LEADING, text, size, BOLD, gray=1)
        else:
            same = change == "same_setup"
            if same:
                self.box(x, top - 92, side, 36, fill=BLACK)
            size, lines = _fit(self.say(change), BOLD, side - 16, 13, 9, 32)
            middle = top - 74 + (len(lines) - 1) * size * 0.56 - size * 0.3
            for n, text in enumerate(lines):
                self.text(x + side / 2, middle - n * size * LEADING, text, size, BOLD, "center", 1 if same else BLACK)
        return top - 98

    def _barcode(self, coil: str, x: float, y: float, width: float, height: float) -> None:
        """Code 128 holds plain ASCII. A code for a slightly different id would be worse than none, so there is none then."""
        code = None
        if all(" " <= c <= "~" for c in coil):
            narrow = Code128Auto(coil, barWidth=1, barHeight=height, quiet=False)
            bar = min(1.3, width / (narrow.width + 20))  # 10 bars of white on both sides
            if bar >= 0.5:  # 0.18 mm, the least that office printers and hand scanners manage
                code = Code128Auto(coil, barWidth=bar, barHeight=height, quiet=False)
                self.canvas.setFillGray(BLACK)
                self.canvas.setStrokeGray(BLACK)
                code.drawOn(self.canvas, x, y)
        if code is None:
            self.text(x, y + 12, self.say("no_barcode"), 9, gray=DARK)

    def _facts(self, run: dict[str, Any], top: float) -> float:
        unit = self.units.width
        thickness = number(
            self.units.length(run["thickness_mm"]), 4 if self.units.inch else 3, self.lang, least=4 if self.units.inch else 2
        )
        facts = [
            ("grade", _clean(run["grade"]), 0.27),
            ("thickness", f"{thickness} {unit}", 0.18),
            ("width", f"{self.length(run['width_mm'])} {unit}", 0.21),
            ("weight", self.mass_unit(run["gross_kg"]), 0.18),
            ("location", _clean(run["location"]) or "–", 0.16),
        ]
        x = MARGIN
        self.box(MARGIN, top - 40, self.inner, 40, fill=PALE)
        for k, (key, value, share) in enumerate(facts):
            w = self.inner * share
            if k:
                self.line(x, top - 40, x, top)
            self.text(x + 6, top - 10, self.say(key), 8.5, gray=DARK)
            self.fitted(x + 6, top - 14, w - 10, 25, value, 18, 7)
            x += w
        return top - 44

    def _use(self, run: dict[str, Any], top: float) -> float:
        """How much of the coil to run, what happens to the rest, and cuts across."""
        same_coil = self.runs_of[run["coil"]]
        later = [n for n in same_coil if n > run["n"]]
        amount = {"kg": self.mass_unit(run["consumed_kg"]), "m": self.run_length(run, run["consumed_kg"])}
        kept = sum(p["width_mm"] for p in run["pieces"] if p["kind"] == "remnant")
        kept_width = f"{self.length(kept)} {self.units.width}"
        nothing = self.say("remnant_back", w=kept_width) if kept else self.say("nothing_back")
        if run["whole"]:
            use, rest = self.say("whole", **amount), nothing
        else:
            finished = len(same_coil) > 1 and not later and run["rest_kg"] <= 0
            use = self.say("last_part" if finished else "part", **amount)
            rest = (
                self.say("next_run" if later[0] == run["n"] + 1 else "later_run", n=later[0]) if later
                else nothing if finished
                else self.say("rest", kg=self.mass_unit(run["rest_kg"]))
            )  # fmt: skip
        cuts = (
            self.say("lengths", n=run["segments"], m=self.run_length(run, run["consumed_kg"] / run["segments"]))
            if run["segments"] > 1
            else self.say("no_cross_cut")
        )
        half = self.inner / 2
        self.box(MARGIN, top - 40, self.inner, 40, border=0.8 if run["whole"] else 2)
        self.fitted(MARGIN + 6, top - 4, half - 8, 18, use, 13, 8)
        self.fitted(MARGIN + half + 4, top - 4, half - 10, 18, rest, 13, 8, PLAIN if run["whole"] else BOLD)
        self.fitted(
            MARGIN + 6,
            top - 22,
            half + 60,
            17,
            cuts,
            13 if run["segments"] > 1 else 11,
            8,
            BOLD if run["segments"] > 1 else PLAIN,
        )
        self.text(self.right - 6, top - 34, self.say("after_ends"), 8, align="right", gray=DARK)
        return top - 44

    def _drawing(self, run: dict[str, Any], top: float) -> None:
        """The coil from edge to edge, to scale, with the strips numbered as in the table."""
        high, y = 32, top - 44
        full = max([run["width_mm"], *(p["to_mm"] for p in run["pieces"])])
        scale = self.inner / full
        pieces = [p for p in run["pieces"] if p["width_mm"] > 0]
        strips = [p for p in pieces if p["kind"] == "strip"]
        orders = list(dict.fromkeys(p["order"] for p in strips))
        n = free_from = 0.0
        for p in pieces:
            x, w = MARGIN + max(0, p["from_mm"]) * scale, p["width_mm"] * scale
            if p["kind"] == "strip":
                n += 1
                self.box(x, y, w, high, fill=LIGHT if orders.index(p["order"]) % 2 else 1, border=0.8)
                label = str(int(n))
                size = min(18, max(7, w * 0.8 / _width(label, BOLD, 1)))
                space = _width(label, BOLD, size)
                # strips too narrow for a number each: as many numbers as fit without touching
                if x + w / 2 - space / 2 >= free_from:
                    self.text(x + w / 2, y + high / 2 - size * 0.34, label, size, BOLD, "center")
                    free_from = x + w / 2 + space / 2 + 2
            elif p["kind"] == "remnant":
                self.canvas.setDash(3, 2)
                self.box(x, y, w, high, fill=1, border=1)
                self.canvas.setDash()
                size, lines = _fit(self.say("remnant"), PLAIN, max(8, w - 6), 10, 6, high - 4)
                if w > 30:
                    for k, line in enumerate(lines):
                        self.text(
                            x + w / 2, y + high / 2 + size * (0.56 * len(lines) - 0.9 - LEADING * k), line, size, align="center"
                        )
            else:
                self.hatch(x, y, w, high)
                self.box(x, y, w, high, border=0.8)
        self.canvas.setFillGray(BLACK)
        mark = self.canvas.beginPath()  # points at the edge all positions are measured from
        mark.moveTo(MARGIN, y + high)
        mark.lineTo(MARGIN - 4, y + high + 7)
        mark.lineTo(MARGIN + 4, y + high + 7)
        mark.close()
        self.canvas.drawPath(mark, stroke=0, fill=1)
        self.text(MARGIN + 8, y + high + 3, f"{self.say('reference')} = 0", 9, BOLD)
        self.text(self.right, y + high + 3, f"{self.length(run['width_mm'])} {self.units.width}", 9, BOLD, "right")

    def _table(self, run: dict[str, Any], sheet: Sheet, top: float) -> None:
        unit, kg = self.units.width, self.units.weight
        shares = {
            "strip": 0.06, "order": 0.165, "customer": 0.155, "width": 0.1, "from": 0.105, "to": 0.105, "each": 0.11,
            "pieces": 0.09,
        }  # fmt: skip
        shares["actual"] = 1 - sum(shares.values())
        at: dict[str, tuple[float, float]] = {}
        x: float = MARGIN
        for key, share in shares.items():
            at[key] = (x, self.inner * share)
            x += self.inner * share

        head = {
            "strip": (self.say("strip"), ""), "order": (self.say("order"), ""), "customer": (self.say("customer"), ""),
            "width": (self.say("width"), unit), "each": (self.say("each"), kg), "pieces": (self.say("pieces"), ""),
            "actual": (self.say("actual"), kg),
        }  # fmt: skip
        self.box(MARGIN, top - self.TABLE_HEAD, self.inner, self.TABLE_HEAD, fill=LIGHT, border=None)
        for key, (upper, lower) in head.items():
            x, w = at[key]
            left = key in ("order", "customer")
            size, (line, *_) = _fit(upper, BOLD, w - 6, 9.5, 6.5, 12)
            place, align = (x + 3, "left") if left else (x + w / 2, "center")
            self.text(place, top - (12 if lower else 18), line, size, BOLD, align)
            if lower:
                self.text(place, top - 23, lower, 8.5, PLAIN, align)
        x, w = at["from"]
        size, (line, *_) = _fit(f"{self.say('knife_from')} ({unit})", BOLD, 2 * w - 6, 9.5, 7, 12)
        self.text(x + w, top - 12, line, size, BOLD, "center")
        size, (line, *_) = _fit(self.say("knives"), PLAIN, 2 * w - 6, 8.5, 6.5, 12)
        self.text(x + w, top - 23, line, size, PLAIN, "center")
        y = top - self.TABLE_HEAD
        self.line(MARGIN, y, self.right, y, 1.2)
        high = min(ROW_MOST, self._space(sheet.first, sheet.foot) / max(1, len(sheet.rows)))
        size = min(13, high * 0.76)
        digits = max(1, digits_needed([p[k] for p in run["pieces"] for k in ("width_mm", "from_mm", "to_mm")], 3))
        boxes = run["segments"] if run["segments"] <= MAX_BOXES else 1
        for p in sheet.rows:
            base = y - high / 2 - size * 0.34
            strip = p["kind"] == "strip"
            for key, value in (("width", p["width_mm"]), ("from", p["from_mm"]), ("to", p["to_mm"])):
                x, w = at[key]
                shown = self.length(value, digits)
                fit = min(size, (w - 6) / _width(shown, BOLD, 1))
                self.text(x + w - 4, base, shown, fit, BOLD if strip else PLAIN, "right", BLACK if strip else DARK)
            if strip:
                x, w = at["strip"]
                self.text(x + w / 2, base, str(p["number"]), size, BOLD, "center")
                for key, value, font in (
                    ("order", _clean(p["order"]), BOLD),
                    ("customer", self.customers.get(p["order"], ""), PLAIN),
                ):
                    x, w = at[key]
                    fit, lines = _fit(value, font, w - 6, size, 5.5, high - 1.5)
                    start = y - high / 2 + fit * (0.56 * len(lines) - 0.9)
                    for k, line in enumerate(lines):
                        self.text(x + 3, start - k * fit * LEADING, line, fit, font)
            else:
                self.text(at["order"][0] + 3, base, self.say(p["kind"]), size * 0.95, gray=DARK)
            if p["kind"] != "edge":
                x, w = at["each"]
                self.text(x + w - 4, base, self.mass(p["kg"] / run["segments"]), size, PLAIN, "right")
                x, w = at["pieces"]
                self.text(x + w / 2, base, str(run["segments"]), size, BOLD if run["segments"] > 1 else PLAIN, "center")
                x, w = at["actual"]
                for k in range(1, boxes):
                    self.line(x + w * k / boxes, y - high, x + w * k / boxes, y, 0.4, MIDDLE)
            for key in ("order", "customer", "width", "from", "each", "pieces", "actual"):
                if strip or key != "customer":
                    self.line(at[key][0], y, at[key][0], y - high, 0.4, MIDDLE)
            y -= high
            self.line(MARGIN, y, self.right, y, 0.4, MIDDLE)
        self.box(MARGIN, y, self.inner, top - y, border=1.2)
        if not sheet.last:
            self.text(self.right, y - 12, self.say("goes_on"), 10, BOLD, "right")

    def _foot(self, run: dict[str, Any], height: float) -> None:
        """Lines to write on. A long table leaves room for one row of them only."""
        first = [("coil_weight", self.units.weight), ("rest_weight", self.units.weight), ("date", ""), ("operator", "")]
        if run["rest_kg"] <= 0:
            del first[1]
        rows = [first] if height == self.FOOT_SMALL else [first, [("remarks", "")]]
        for k, blanks in enumerate(rows):
            y = MARGIN + 34 * (len(rows) - 1 - k)
            step = (self.inner + 14) / len(blanks)
            for column, (key, unit) in enumerate(blanks):
                x, w = MARGIN + column * step, step - 14
                self.text(x, y + 22, self.say(key), 9, gray=DARK)
                self.line(x, y, x + w, y, 0.8)
                if unit:
                    self.text(x + w, y + 3, unit, 9, align="right", gray=DARK)
