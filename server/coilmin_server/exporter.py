"""A plan as an Excel workbook for planners and as a CSV file for other programs."""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from functools import cache
from itertools import pairwise
from math import ceil
from typing import Any
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

from coilmin.domain import Settings
from openpyxl import Workbook
from openpyxl.cell import Cell, WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.utils.datetime import to_excel
from openpyxl.worksheet.worksheet import Worksheet

from .importer import LENGTH, WEIGHT

WHOLE_CURRENCIES = {"VND", "JPY", "KRW", "IDR", "CLP", "HUF", "ISK", "PYG", "UGX", "XAF", "XOF"}  # no cents in daily use
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")

HEAD = PatternFill("solid", start_color="0B6E6E")
SOFT = PatternFill("solid", start_color="E2EEEE")
WARN = PatternFill("solid", start_color="FBECEB")
LINE = Side(style="thin", color="D3DAE0")
WIDEST = 60  # characters; longer texts go on in a second line
TALLEST, LONGEST = 409, 32_767  # points of a row and characters in a cell, the limits of Excel
RED, GREY = "B3261E", "55636F"

TEXT: dict[str, tuple[str, str]] = {
    # sheets
    "sheet.summary": ("Summary", "Tổng hợp"),
    "sheet.runs": ("Runs", "Các lần xả"),
    "sheet.strips": ("Strips", "Các băng"),
    "sheet.orders": ("Orders", "Đơn hàng"),
    # summary
    "slitting_plan": ("Slitting plan", "Kế hoạch xả băng"),
    "line": ("Line", "Dây chuyền"),
    "this_plan": ("This plan", "Kế hoạch này"),
    "floor": ("Proven floor", "Mức tối thiểu"),
    "possible": ("Still possible to save, at most", "Còn giảm được tối đa"),
    "plan_cost": ("Plan cost", "Tổng chi phí"),
    "metal_loss": ("of which metal loss", "trong đó hao hụt thép"),
    "metal_pct": ("Metal loss, share of the metal used", "Hao hụt thép so với giá trị thép cần dùng"),
    "floor_note": (
        "The floor is the least any plan can cost under the rules of this batch. The certificate of the plan proves it.",
        "Mức tối thiểu: nếu theo đúng quy tắc của lô này thì không kế hoạch nào tốn ít hơn số này. Phần chứng minh nằm trong "
        "chứng nhận. Riêng với tổng chi phí, số tiền giảm được thật thường ít hơn nhiều so với cột “Còn giảm được tối đa”, "
        "vì khó biết chắc cần ít nhất bao nhiêu lần canh dao.",
    ),
    "metal_note": (
        "The metal loss and its floor do not contain the head and tail of the coils.",
        "Hao hụt thép là tổng các dòng từ “Biên xén và băng phế” đến “Tiền phạt giao thiếu” trong bảng bên dưới, "
        "chưa gồm đầu và đuôi cuộn cắt bỏ. "
        "Mức tối thiểu của hao hụt thép cũng tính như vậy.",
    ),
    "no_floor": ("No floor has been proven for this plan yet.", "Coilmin chưa tính được mức tối thiểu cho kế hoạch này."),
    "cost_parts": ("Where the money goes", "Chi tiết chi phí"),
    "share": ("Share", "Tỷ lệ"),
    "trim": ("Edge trim and scrap strips", "Biên xén và băng phế"),
    "remnant": ("Value lost on leftover widths kept", "Giá trị bị giảm của băng dư nhập kho"),
    "stock_strips": ("Strips cut for stock", "Chi phí của băng cắt sẵn"),
    "returned": ("Coil rests taken back to stock", "Chi phí nhập lại kho"),
    "shortage": ("Orders short or not delivered", "Tiền phạt giao thiếu"),
    "head_tail": ("Head and tail scrap", "Cắt bỏ đầu, đuôi cuộn"),
    "handling": ("Coil handling", "Lên xuống cuộn"),
    "handling_all": ("Coil handling, head and tail", "Lên xuống cuộn và cắt bỏ đầu, đuôi cuộn"),  # in plans of earlier versions
    "setup": ("Setups", "Canh dao"),
    "total": ("Total", "Tổng cộng"),
    "all_costs": ("Total", "Tổng chi phí"),
    "quantities": ("Quantities", "Số lượng và khối lượng"),
    "coils": ("Coils used", "Số cuộn cần dùng"),
    "runs": ("Runs", "Số lần xả"),
    "setups": ("Different setups", "Số lần canh dao"),
    "consumed": ("Metal used", "Thép cần dùng, chưa kể đầu và đuôi cuộn"),
    "delivered": ("Cut for orders", "Cắt cho đơn hàng"),
    "stock_kg": ("Cut for stock", "Cắt sẵn để kho"),
    "trim_kg": ("Scrap: edges and scrap strips", "Phế liệu: biên xén và băng phế"),
    "remnant_kg": ("Leftover widths back to stock", "Băng dư nhập kho"),
    "returned_kg": ("Coil rests back to stock", "Phần cuộn còn lại, nhập lại kho"),
    "orders_short": ("Orders short", "Số đơn giao thiếu"),
    "short_kg": ("Weight missing on them", "Khối lượng thiếu so với mức giao ít nhất"),
    "orders_unserved": ("Orders without a suitable coil, not in the plan", "Số đơn không có cuộn phù hợp, chưa đưa vào kế hoạch"),
    "unserved_kg": ("Weight ordered on them", "Khối lượng khách đặt của các đơn đó"),
    "rules_broken": (
        "This plan breaks rules of the line. Correct it before cutting:",
        "Kế hoạch này vi phạm quy tắc của dây chuyền. Hãy sửa trước khi cắt:",
    ),
    # columns
    "run": ("Run", "Lần xả"),
    "setup_no": ("Setup", "Bộ dao"),
    "coil": ("Coil", "Cuộn"),
    "location": ("Location", "Vị trí kho"),
    "grade": ("Grade", "Mác thép"),
    "thickness": ("Thickness", "Độ dày"),
    "coil_width": ("Coil width", "Khổ cuộn"),
    "coil_weight": ("Coil weight", "Khối lượng cuộn"),
    "weight_used": ("Weight used", "Khối lượng dùng, chưa kể đầu và đuôi cuộn"),
    "rest": ("Coil rest to stock", "Phần cuộn còn lại, nhập lại kho"),
    "lengths": ("Cut across into", "Số đoạn cắt ngang"),
    "strips": ("Strips", "Các băng"),
    "strip_count": ("Number of strips", "Tổng số băng"),
    "max_strips": ("Strips allowed", "Số băng tối đa"),
    "scrap_width": ("Scrap width", "Bề rộng phế liệu"),
    "kept_width": ("Leftover width kept", "Khổ băng dư"),
    "metal_cost": ("Metal loss", "Hao hụt thép, chưa kể nhập lại kho và giao thiếu"),
    "position": ("Strip no.", "Thứ tự băng"),
    "piece": ("Piece", "Loại"),
    "order": ("Order", "Đơn hàng"),
    "customer": ("Customer", "Khách hàng"),
    "width": ("Width", "Khổ"),
    "from": ("From reference edge", "Bắt đầu, đo từ mép chuẩn"),
    "to": ("To", "Kết thúc, đo từ mép chuẩn"),
    "weight": ("Weight", "Khối lượng"),
    "strip_coils": ("Strip coils", "Số cuộn băng"),
    "strip_coil_weight": ("Weight per strip coil", "Khối lượng mỗi cuộn băng"),
    "due": ("Due date", "Hạn giao"),
    "kind": ("Type", "Loại"),
    "priority": ("Priority", "Ưu tiên"),
    "ordered": ("Ordered", "Khách đặt"),
    "least": ("At least", "Giao ít nhất"),
    "most": ("At most", "Giao nhiều nhất"),
    "planned": ("Planned", "Theo kế hoạch"),
    "missing": ("Missing", "Thiếu so với mức giao ít nhất"),
    "in_runs": ("In runs", "Cắt ở lần xả"),
    "state": ("State", "Tình trạng"),
    "shortage_cost": ("Cost of shortage", "Tiền phạt giao thiếu"),
    # values
    "piece.edge": ("Edge trim", "Biên xén"),
    "piece.strip": ("Strip", "Băng"),
    "piece.remnant": ("Leftover to stock", "Băng dư nhập kho"),
    "piece.scrap": ("Scrap strip", "Băng phế"),
    "state.ok": ("Complete", "Đạt yêu cầu"),
    "state.short": ("Short", "Giao thiếu"),
    "state.none": ("Not planned", "Chưa có băng"),
    "state.over": ("Too much", "Giao vượt"),
    "state.stock": ("For stock", "Không bắt buộc"),
    "state.unserved": ("No usable coil", "Không có cuộn phù hợp"),
    "kind.order": ("Order", "Đơn hàng"),
    "kind.stock": ("Stock", "Cắt sẵn"),
    "priority.must": ("Must", "Phải giao"),
    "priority.normal": ("Normal", "Bình thường"),
    "priority.low": ("Low", "Giao sau"),
    # rules of docs/CERTIFICATE.md, whose own messages speak of nanometres and grams
    "R1": ("The run is empty.", "Lần xả này không có băng nào."),
    "R2": ("An order does not fit this coil.", "Có đơn hàng không được cắt từ cuộn này."),
    "R3": ("The strips are too wide for the coil.", "Tổng khổ các băng và biên xén lớn hơn khổ cuộn."),
    "R4": ("There are more strips than the line can cut.", "Có nhiều băng hơn mức dây chuyền cắt được."),
    "R5": ("The leftover is too narrow or too light to keep.", "Băng dư quá hẹp hoặc quá nhẹ để nhập kho."),
    "R6": (
        "The coil is used too often, or for more metal than it holds.",
        "Cuộn được dùng quá số lần cho phép hoặc quá khối lượng đang có.",
    ),
    "R7": (
        "Only a part of the coil is used, and the rules do not allow it this way.",
        "Cuộn chỉ dùng dở, và quy tắc không cho phép dùng dở theo cách này.",
    ),
    "R8": ("The order gets more than it accepts.", "Đơn hàng được giao nhiều hơn mức cho phép."),
    "R9": ("A strip coil is too heavy or too light.", "Có cuộn băng quá nặng hoặc quá nhẹ so với yêu cầu của đơn hàng."),
}
WHERE = {"run": "lần xả", "coil": "cuộn", "order": "đơn hàng"}


# The lines Coilmin comes with: their names are stored in English, long before anybody has chosen a language.
SHIPPED_LINES = {
    "Slitting line (mm, kg)": "Dây chuyền xả băng (mm, kg)",
    "Slitting line (inch, lb)": "Dây chuyền xả băng (inch, lb)",
    "Demo slitting line": "Dây chuyền mẫu",
}


def line_name(name: str, lang: str) -> str:
    return SHIPPED_LINES.get(name, name) if lang == "vi" else name


def say(key: str, lang: str) -> str:
    return TEXT[key][lang == "vi"]


def problem_text(problem: dict[str, Any], lang: str) -> str:
    """ "Run 3, coil C1: The strips are too wide for the coil." """
    where = problem["where"]
    if lang == "vi":
        where = re.sub(r"(^|, )(run|coil|order) ", lambda m: f"{m[1]}{WHERE[m[2]]} ", where)
    text = say(problem["code"], lang) if problem["code"] in TEXT else problem["message"]
    return f"{where[:1].upper()}{where[1:]}: {text}"


@dataclass(frozen=True)
class Units:
    """Millimetres, kilograms and money in the units the user works with."""

    width: str
    weight: str
    currency: str

    @staticmethod
    def of(settings: Settings) -> Units:
        return Units(settings.width_unit, settings.weight_unit, settings.currency)

    @property
    def inch(self) -> bool:
        return self.width == "in"

    def length(self, mm: float) -> float:
        return round(mm / LENGTH[self.width], 4)

    def mass(self, kg: float) -> float:
        return round(kg / WEIGHT[self.weight], 6 if self.weight == "t" else 3)

    @property
    def money_digits(self) -> int:
        return 0 if self.currency in WHOLE_CURRENCIES else 2


def strips_by_order(run: dict[str, Any]) -> list[tuple[str, list[dict[str, Any]]]]:
    """The strips of each order, in the sequence in which they lie on the coil. Strips of one order lie side by side."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for p in run["pieces"]:
        if p["kind"] == "strip":
            groups.setdefault(p["order"], []).append(p)
    return list(groups.items())


def digits_needed(values: Iterable[float], most: int) -> int:
    """Decimals that show all the values exactly, up to `most`."""
    values = list(values)
    return next((d for d in range(most) if all(abs(v - round(v, d)) < 1e-6 for v in values)), most)


def number(value: float, digits: int, lang: str, least: int | None = None) -> str:
    """1,250.5 in English, 1.250,5 in Vietnamese. Zeros at the end are dropped down to `least` decimals."""
    text = f"{value:,.{digits}f}"
    if least is not None and digits:
        whole, _, rest = text.partition(".")
        rest = rest.rstrip("0").ljust(least, "0")
        text = f"{whole}.{rest}" if rest else whole
    if float(text.replace(",", "")) == 0:
        text = text.lstrip("-")
    return text.translate(str.maketrans(",.", ".,")) if lang == "vi" else text


# --- Excel ---


@dataclass(frozen=True)
class Column:
    head: str
    values: Sequence[Any]
    format: str = "General"
    total: float | None = None


def plan_xlsx(view: dict[str, Any], settings: Settings, title: str, lang: str, unserved: Sequence[dict[str, Any]] = ()) -> bytes:
    """`unserved` are orders as they were entered that no coil can serve. They are not in the view, but whoever reads the
    list has to see that nothing is cut for them."""
    units = Units.of(settings)
    book = Workbook()
    book.properties.title, book.properties.creator = _legal(title), "Coilmin"
    _summary(book.active, view, settings, title, lang, unserved)
    runs, strips, orders = (book.create_sheet(say(f"sheet.{name}", lang)) for name in ("runs", "strips", "orders"))
    listed = view | {"orders": [*map(_unserved, unserved), *view["orders"]]}
    alarming = [order["state"] in ("short", "none", "over", "unserved") for order in listed["orders"]]
    return _save(
        book,
        {
            runs: _table(runs, _run_columns(view, units, lang), title, units, lang, new_group="setup"),
            strips: _table(strips, _strip_columns(view, units, lang), title, units, lang, new_group="run"),
            orders: _table(orders, _order_columns(listed, units, lang), title, units, lang, marked=alarming),
        },
    )


def _save(book: Workbook, tables: dict[Worksheet, tuple[str, str]]) -> bytes:
    """The workbook with the rows from `_table` below the first row of their sheets. openpyxl writes everything else; it would
    need ten times as long for the rows, because it builds a tree for every cell."""
    draft, out = io.BytesIO(), io.BytesIO()
    book.save(draft)
    parts = {ws.path[1:]: table for ws, table in tables.items()}
    with ZipFile(draft) as source, ZipFile(out, "w", ZIP_DEFLATED) as target:
        for name in source.namelist():
            body = source.read(name)
            if name in parts:
                area, rows = parts[name]
                body = re.sub(rb'(?<=<dimension ref=")[^"]*', area.encode(), body, count=1)
                body = body.replace(b"</row>", b"</row>" + rows.encode(), 1)
            target.writestr(name, body)
    return out.getvalue()


def _font(size: float = 10, bold: bool = False, color: str | None = None) -> Font:
    return Font(name="Arial", size=size, bold=bold, color=color)


def _legal(text: str) -> str:
    return ILLEGAL_CHARACTERS_RE.sub("", text)[:LONGEST]


def _put(cell: Cell, value: Any) -> Cell:
    """Text stays text, also when it starts like a formula."""
    if isinstance(value, str):
        cell.value = value = _legal(value)
        cell.data_type = "s"
        cell.quotePrefix = value.startswith(FORMULA_START)
    else:
        cell.value = value
    return cell


def _cell(place: str, look: int, value: Any) -> str:
    """A cell in the XML of a sheet; `look` is the number of its style."""
    if value is None or value == "":
        return f'<c r="{place}" s="{look}"/>'
    if isinstance(value, str):  # always as text, never as a formula
        space = "" if value == value.strip() else ' xml:space="preserve"'
        return f'<c r="{place}" s="{look}" t="inlineStr"><is><t{space}>{escape(value)}</t></is></c>'
    return f'<c r="{place}" s="{look}"><v>{to_excel(value) if isinstance(value, date) else value}</v></c>'


def _formats(view: dict[str, Any], units: Units) -> dict[str, str]:
    def decimals(n: int) -> str:
        return "#,##0" + ("." + "0" * n if n else "")

    pieces = [p for r in view["runs"] for p in r["pieces"]]
    spots = [units.length(p[k]) for p in pieces for k in ("width_mm", "to_mm")]
    return {
        "thickness": "0.0000" if units.inch else "0.00#",
        "width": "0.0000" if units.inch else decimals(digits_needed(spots, 3)),
        "weight": decimals(3 if units.weight == "t" else 0),
        "money": decimals(units.money_digits),
    }


def _summary(
    ws: Worksheet, view: dict[str, Any], settings: Settings, title: str, lang: str, unserved: Sequence[dict[str, Any]]
) -> None:
    ws.title = say("sheet.summary", lang)
    ws.sheet_view.showGridLines = False
    units, totals = Units.of(settings), view["totals"]
    formats = _formats(view, units)
    money, kg = formats["money"], formats["weight"]
    row = 1

    def line(*values: Any, bold: bool = False, form: str = "General", grey: bool = False) -> None:
        nonlocal row
        for col, value in enumerate(values, 1):
            if value is None:
                continue
            cell = _put(ws.cell(row, col), value)
            cell.font = _font(bold=bold, color=GREY if grey else None)
            if col > 1:
                cell.number_format, cell.alignment = form, Alignment(horizontal="right")
            cell.border = Border(bottom=LINE)
        row += 1

    def heading(*texts: str) -> None:
        nonlocal row
        row += 1
        for col, text in enumerate(texts, 1):
            cell = ws.cell(row, col, text)
            cell.font, cell.fill = _font(bold=True, color="FFFFFF"), HEAD
            cell.alignment = Alignment(horizontal="right" if col > 1 else None, wrap_text=True, vertical="center")
        row += 1

    def remark(text: str, color: str = GREY) -> None:
        nonlocal row
        cell = _put(ws.cell(row, 1), text)
        cell.font, cell.alignment = _font(color=color), Alignment(wrap_text=True, vertical="top")
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=4)
        ws.row_dimensions[row].height = 15 * (1 + len(text) // 95)
        row += 1

    _put(ws.cell(row, 1), title or say("slitting_plan", lang)).font = _font(bold=True, size=18)
    row += 1
    _put(ws.cell(row, 1), f"{say('slitting_plan', lang)} · {say('line', lang)}: {line_name(settings.name, lang)}").font = _font(
        color=GREY
    )
    row += 1
    if view["problems"]:
        row += 1
        remark(say("rules_broken", lang), RED)
        ws.cell(row - 1, 1).font = _font(bold=True, color=RED)
        for problem in view["problems"]:
            remark(problem_text(problem, lang), RED)

    heading(units.currency, say("this_plan", lang), say("floor", lang), say("possible", lang))

    def against(label: str, cost: float | None, floor: float | None, form: str, bold: bool = False) -> None:
        line(label, cost, floor, None if cost is None or floor is None else max(0.0, cost - floor), form=form, bold=bold)

    loss, least = (None if (pct := totals.get(key)) is None else pct / 100 for key in ("metal_pct", "metal_floor_pct"))
    against(say("plan_cost", lang), totals["total_cost"], totals.get("total_floor"), money, bold=True)
    against(say("metal_loss", lang), totals["metal_cost"], totals.get("metal_floor"), money)
    against(say("metal_pct", lang), loss, least, "0.00%")
    remark(say("floor_note" if "total_floor" in totals else "no_floor", lang))
    remark(say("metal_note", lang))

    heading(say("cost_parts", lang), units.currency, say("share", lang))
    whole, parts = totals["total_cost"], totals["breakdown"]
    for key in ("trim", "remnant", "stock_strips", "returned", "shortage", "head_tail", "handling", "setup"):
        if key not in parts:
            continue
        cost = parts[key]
        line(_handling(view, lang) if key == "handling" else say(key, lang), cost, cost / whole if whole else 0, form=money)
        ws.cell(row - 1, 3).number_format = "0.0%"
    line(say("all_costs", lang), whole, bold=True, form=money)

    heading(say("quantities", lang), "")
    for key, value in (("coils", totals["coils"]), ("runs", len(view["runs"])), ("setups", totals["setups"])):
        line(say(key, lang), value, form="0")
    weights = {
        "consumed": "consumed_kg", "delivered": "delivered_kg", "stock_kg": "stock_strips_kg", "trim_kg": "trim_kg",
        "head_tail": "head_tail_kg", "remnant_kg": "remnant_kg", "returned_kg": "returned_kg",
    }  # fmt: skip
    for key, name in weights.items():
        if name in totals:
            line(f"{say(key, lang)} ({units.weight})", units.mass(totals[name]), form=kg)
    line(say("orders_short", lang), totals["orders_short"], form="0", bold=totals["orders_short"] > 0)
    line(f"{say('short_kg', lang)} ({units.weight})", units.mass(totals["short_kg"]), form=kg)
    if wanted := [o["weight_kg"] for o in unserved if o["kind"] == "order"]:  # nobody waits for stock
        line(say("orders_unserved", lang), len(wanted), form="0", bold=True)
        line(f"{say('unserved_kg', lang)} ({units.weight})", units.mass(sum(wanted)), form=kg)

    for letter, width in (("A", 48), ("B", 20), ("C", 20), ("D", 24)):
        ws.column_dimensions[letter].width = width
    _print_setup(ws, title, units, landscape=False)


def _handling(view: dict[str, Any], lang: str) -> str:
    """What the handling costs are called: plans stored by earlier versions count head and tail among them."""
    return say("handling" if "head_tail" in view["totals"]["breakdown"] else "handling_all", lang)


def _run_columns(view: dict[str, Any], units: Units, lang: str) -> dict[str, Column]:
    runs, f = view["runs"], _formats(view, units)
    w, kg, cur = f" ({units.width})", f" ({units.weight})", f" ({units.currency})"

    def width_of(run: dict[str, Any], *kinds: str) -> float:
        return units.length(sum(p["width_mm"] for p in run["pieces"] if p["kind"] in kinds))

    def strips(run: dict[str, Any]) -> str:
        digits = 4 if units.inch else 3
        groups = [(len(p), number(units.length(p[0]["width_mm"]), digits, lang, least=0), o) for o, p in strips_by_order(run)]
        return "; ".join(f"{count} × {size} ({order})" for count, size, order in groups)

    used = [units.mass(r["consumed_kg"]) for r in runs]

    def costs(head: str, name: str) -> Column:
        values = [r[name] for r in runs]
        return Column(head + cur, values, f["money"], sum(values))

    split = "head_tail" in view["totals"]["breakdown"]
    return {
        "run": Column(say("run", lang), [r["n"] for r in runs], "0"),
        "setup": Column(say("setup_no", lang), [r["setup"] for r in runs], "0"),
        "coil": Column(say("coil", lang), [r["coil"] for r in runs]),
        "location": Column(say("location", lang), [r["location"] for r in runs]),
        "grade": Column(say("grade", lang), [r["grade"] for r in runs]),
        "thickness": Column(say("thickness", lang) + w, [units.length(r["thickness_mm"]) for r in runs], f["thickness"]),
        "coil_width": Column(say("coil_width", lang) + w, [units.length(r["width_mm"]) for r in runs], f["width"]),
        "coil_weight": Column(say("coil_weight", lang) + kg, [units.mass(r["gross_kg"]) for r in runs], f["weight"]),
        "used": Column(say("weight_used", lang) + kg, used, f["weight"], sum(used)),
        "rest": Column(say("rest", lang) + kg, [units.mass(r["rest_kg"]) or None for r in runs], f["weight"]),
        "lengths": Column(say("lengths", lang), [r["segments"] for r in runs], "0"),
        "strips": Column(f"{say('strips', lang)}{w}", [strips(r) for r in runs]),
        "count": Column(say("strip_count", lang), [r["slots"] for r in runs], "0"),
        "allowed": Column(say("max_strips", lang), [r["max_strips"] for r in runs], "0"),
        "scrap": Column(say("scrap_width", lang) + w, [width_of(r, "edge", "scrap") for r in runs], f["width"]),
        "kept": Column(say("kept_width", lang) + w, [width_of(r, "remnant") or None for r in runs], f["width"]),
        "metal": costs(say("metal_cost", lang), "metal_cost"),
        **({"head_tail": costs(say("head_tail", lang), "head_tail_cost")} if split else {}),
        "handling": costs(_handling(view, lang), "handling_cost"),
    }


def _strip_columns(view: dict[str, Any], units: Units, lang: str) -> dict[str, Column]:
    f = _formats(view, units)
    w, kg = f" ({units.width})", f" ({units.weight})"
    customers = {o["id"]: o["customer"] for o in view["orders"]}
    rows: list[tuple[Any, ...]] = []
    for r in view["runs"]:
        number = 0
        for p in r["pieces"]:
            strip = p["kind"] == "strip"
            number += strip
            rows.append(
                (
                    r["n"],
                    r["setup"],
                    r["coil"],
                    number if strip else None,
                    say(f"piece.{p['kind']}", lang),
                    p.get("order"),
                    customers.get(p.get("order")),
                    units.length(p["width_mm"]),
                    units.length(p["from_mm"]),
                    units.length(p["to_mm"]),
                    units.mass(p["kg"]),
                    r["segments"] if strip else None,
                    units.mass(p["coil_kg"]) if strip else None,
                )
            )
    heads = {
        "run": (say("run", lang), "0"),
        "setup": (say("setup_no", lang), "0"),
        "coil": (say("coil", lang), "General"),
        "position": (say("position", lang), "0"),
        "piece": (say("piece", lang), "General"),
        "order": (say("order", lang), "General"),
        "customer": (say("customer", lang), "General"),
        "width": (say("width", lang) + w, f["width"]),
        "from": (say("from", lang) + w, f["width"]),
        "to": (say("to", lang) + w, f["width"]),
        "weight": (say("weight", lang) + kg, f["weight"]),
        "coils": (say("strip_coils", lang), "0"),
        "each": (say("strip_coil_weight", lang) + kg, f["weight"]),
    }
    return {name: Column(head, [row[c] for row in rows], form) for c, (name, (head, form)) in enumerate(heads.items())}


def _unserved(order: dict[str, Any]) -> dict[str, Any]:
    """An order that was entered, as a row among those of the view. The least and the most mean nothing without a plan."""
    nothing = {"min_kg": None, "max_kg": None, "short_kg": None, "strip_coils": None, "cost": None}
    return order | nothing | {"target_kg": order["weight_kg"], "delivered_kg": 0, "runs": [], "state": "unserved"}


def _order_columns(view: dict[str, Any], units: Units, lang: str) -> dict[str, Column]:
    orders, f = view["orders"], _formats(view, units)
    w, kg, cur = f" ({units.width})", f" ({units.weight})", f" ({units.currency})"

    def weights(name: str) -> list[float | None]:
        return [None if o[name] is None else units.mass(o[name]) for o in orders]

    def total(values: Iterable[float | None]) -> float:
        return sum(v for v in values if v is not None)

    cost = [o["cost"] for o in orders]
    return {
        "order": Column(say("order", lang), [o["id"] for o in orders]),
        "customer": Column(say("customer", lang), [o["customer"] for o in orders]),
        "state": Column(say("state", lang), [say(f"state.{o['state']}", lang) for o in orders]),
        "due": Column(say("due", lang), [date.fromisoformat(o["due"]) if o["due"] else None for o in orders], "yyyy-mm-dd"),
        "kind": Column(say("kind", lang), [say(f"kind.{o['kind']}", lang) for o in orders]),
        "priority": Column(say("priority", lang), [say(f"priority.{o['priority']}", lang) for o in orders]),
        "grade": Column(say("grade", lang), [o["grade"] for o in orders]),
        "thickness": Column(say("thickness", lang) + w, [units.length(o["thickness_mm"]) for o in orders], f["thickness"]),
        "width": Column(say("width", lang) + w, [units.length(o["width_mm"]) for o in orders], f["width"]),
        "ordered": Column(say("ordered", lang) + kg, weights("target_kg"), f["weight"]),
        "least": Column(say("least", lang) + kg, weights("min_kg"), f["weight"]),
        "most": Column(say("most", lang) + kg, weights("max_kg"), f["weight"]),
        "planned": Column(say("planned", lang) + kg, weights("delivered_kg"), f["weight"], total(weights("delivered_kg"))),
        "missing": Column(
            say("missing", lang) + kg, [v or None for v in weights("short_kg")], f["weight"], total(weights("short_kg"))
        ),
        "coils": Column(say("strip_coils", lang), [o["strip_coils"] for o in orders], "0"),
        "runs": Column(say("in_runs", lang), [", ".join(map(str, o["runs"])) for o in orders]),
        "cost": Column(say("shortage_cost", lang) + cur, cost, f["money"], total(cost)),
    }


def _table(
    ws: Worksheet,
    columns: dict[str, Column],
    title: str,
    units: Units,
    lang: str,
    new_group: str | None = None,
    marked: Sequence[bool] = (),
) -> tuple[str, str]:
    """Names in row 1, so that filters, pivot tables and imports work, and the totals apart from the filtered rows. The rows in
    between are not written but returned for `_save`, behind the area that the whole table covers."""
    count = len(next(iter(columns.values())).values)
    groups = columns[new_group].values if new_group else []
    starts = [False, *(a != b for a, b in pairwise(groups))] if groups else [False] * count
    marked = marked or [False] * count
    lines = [1] * count
    sums = count > 0 and any(column.total is not None for column in columns.values())

    @cache  # openpyxl takes longer to look up a style than to do anything else
    def look(form: str, starts: bool, marked: bool, wrap: bool, quoted: bool) -> int:
        cell = WriteOnlyCell(ws)
        cell.font, cell.number_format, cell.alignment = _font(), form, Alignment(vertical="top", wrap_text=wrap)
        if starts:
            cell.border = Border(top=LINE)
        if marked:
            cell.fill = WARN
        cell.quotePrefix = quoted  # so it stays text when somebody edits the cell
        return cell.style_id

    cells: list[list[str]] = []  # by column
    for c, column in enumerate(columns.values(), 1):
        head = ws.cell(1, c, column.head)
        head.font, head.fill = _font(bold=True, color="FFFFFF"), HEAD
        head.alignment = Alignment(wrap_text=True, vertical="center")
        values = [_legal(v) if isinstance(v, str) else v for v in column.values]
        shown = [_as_shown(v, column.format) for v in [*values, column.total]]
        words = max(map(len, column.head.split()))
        width = min(WIDEST, max(*map(len, shown), words, len(column.head) / 2, 5) + 3)
        letter = get_column_letter(c)
        ws.column_dimensions[letter].width = width
        cells.append([])
        for r, value in enumerate(values):
            needed = ceil((len(shown[r]) + 2) / width)
            lines[r] = max(lines[r], needed)
            quoted = isinstance(value, str) and value.startswith(FORMULA_START)
            cells[-1].append(_cell(f"{letter}{r + 2}", look(column.format, starts[r], marked[r], needed > 1, quoted), value))
        if sums and (column.total is not None or c == 1):
            cell = ws.cell(count + 3, c, say("total", lang) if c == 1 else column.total)
            cell.number_format, cell.font, cell.border = column.format, _font(bold=True), Border(top=Side(style="thin"))
    ws.row_dimensions[1].height = 34
    ws.freeze_panes = "A2"
    if count:
        ws.auto_filter.ref = f"A1:{letter}{count + 1}"
    _print_setup(ws, title, units, landscape=True)
    ws.print_title_rows = "1:1"
    rows = []
    for r, (needed, row) in enumerate(zip(lines, zip(*cells, strict=True), strict=True), 2):
        height = f' ht="{min(TALLEST, 15 * needed)}" customHeight="1"' if needed > 1 else ""
        rows.append(f'<row r="{r}"{height}>{"".join(row)}</row>')
    return f"A1:{letter}{count + (3 if sums else 1)}", "".join(rows)


def _as_shown(value: Any, form: str) -> str:
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, int | float) and form != "General":
        return f"{value:,.{len(form.partition('.')[2].rstrip('%'))}f}"
    return "" if value is None else str(value)


def _print_setup(ws: Worksheet, title: str, units: Units, landscape: bool) -> None:
    ws.page_setup.orientation = "landscape" if landscape else "portrait"
    ws.page_setup.paperSize = ws.PAPERSIZE_LETTER if units.inch else ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.page_margins.left = ws.page_margins.right = 0.4
    ws.page_margins.top = ws.page_margins.bottom = 0.6
    ws.oddFooter.left.text = _legal(title)[:80].replace("&", "&&")  # a single & starts a code in Excel's footers
    ws.oddFooter.right.text = "&P / &N"


# --- CSV ---


def plan_csv(view: dict[str, Any], settings: Settings) -> bytes:
    """One line for each order in each run. Can be imported again as "the plan that was run"."""
    units = Units.of(settings)
    w, kg = units.width, units.weight
    mass = units.mass  # to the gram: many good plans use a limit up to the last gram, and must keep it when they come back
    customers = {o["id"]: o["customer"] for o in view["orders"]}

    out = io.StringIO()
    write = csv.writer(out).writerow
    write(
        [
            "Run",
            "Setup",
            "Coil ID",
            "Grade",
            f"Thickness ({w})",
            f"Coil width ({w})",
            f"Weight used ({kg})",
            f"Coil rest to stock ({kg})",
            "Leftover kept",
            f"Leftover width ({w})",
            f"Leftover weight ({kg})",
            "Order",
            "Customer",
            "Strips",
            f"Strip width ({w})",
            f"From ({w})",
            f"To ({w})",
            "Lengths",
            "Strip coils",
            f"Weight per strip coil ({kg})",
            f"Total weight ({kg})",
        ]
    )
    for r in view["runs"]:
        kept = [p for p in r["pieces"] if p["kind"] == "remnant"]
        kg_per_mm = r["consumed_kg"] / r["width_mm"]
        for order, strips in strips_by_order(r):
            total = kg_per_mm * sum(p["width_mm"] for p in strips)
            row = [
                r["n"],
                r["setup"],
                r["coil"],
                r["grade"],
                units.length(r["thickness_mm"]),
                units.length(r["width_mm"]),
                mass(r["consumed_kg"]),
                mass(r["rest_kg"]),
                "yes" if r["keep_remnant"] else "no",
                units.length(sum(p["width_mm"] for p in kept)),
                mass(kg_per_mm * sum(p["width_mm"] for p in kept)),
                order,
                customers.get(order, ""),
                len(strips),
                units.length(strips[0]["width_mm"]),
                units.length(min(p["from_mm"] for p in strips)),
                units.length(max(p["to_mm"] for p in strips)),
                r["segments"],
                len(strips) * r["segments"],
                mass(total / len(strips) / r["segments"]),
                mass(total),
            ]
            write([_csv_text(v) if isinstance(v, str) else _plain_number(v) for v in row])
    return out.getvalue().encode("utf-8-sig")


def _csv_text(text: str) -> str:
    text = " ".join(_legal(text).split())
    return "'" + text if text.startswith(FORMULA_START) else text


def _plain_number(value: float) -> str:
    """Never with exactly three decimals: 858.136 could be read as 858136."""
    if not isinstance(value, float):
        return str(value)
    text = f"{value:.6f}".rstrip("0").rstrip(".")
    return text + "0" if len(text.partition(".")[2]) == 3 else text
