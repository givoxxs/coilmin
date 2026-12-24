"""The workbook and the CSV file, read back the way Excel and an ERP import would read them."""

import csv
import io
import json
import math
import re
import sys
import time
import zipfile
from copy import deepcopy
from datetime import datetime
from pathlib import Path

import pytest
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "samples"))

from coilmin.domain import CoilRow, Constraints, OrderRow, RunRow, Settings
from coilmin.quick import check
from coilmin_server.exporter import TEXT, number, plan_csv, plan_xlsx
from coilmin_server.importer import inspect, read
from make import by_hand
from make import rows as demo_rows

SHEETS = {"en": ["Summary", "Runs", "Strips", "Orders"], "vi": ["Tổng hợp", "Các lần xả", "Các băng", "Đơn hàng"]}
UNITS = [("mm", "kg", "EUR"), ("mm", "t", "VND"), ("in", "lb", "USD")]


def demo(**settings):
    s = Settings(**{"currency": "EUR"} | settings)
    coils, orders = demo_rows(5)
    proven = json.loads((ROOT / "tests" / "fixtures" / "certificates" / "demo.json").read_text())
    plan = by_hand(s, coils, orders)
    return s, coils, orders, plan, check(s, coils, orders, Constraints(), plan, proven)["view"]


@pytest.fixture(scope="module")
def plain():
    return demo()


def small(coils, orders, runs, **settings):
    s = Settings(**settings)
    coils = [CoilRow(**{"grade": "S235", "thickness_mm": 2, "width_mm": 1250, "weight_kg": 10000} | c) for c in coils]
    orders = [OrderRow(**{"grade": "S235", "thickness_mm": 2, "width_mm": 200, "weight_kg": 5000} | o) for o in orders]
    return s, check(s, coils, orders, Constraints(), [RunRow(**r) for r in runs])["view"]


PARTS = {"trim": "Edge trim and scrap strips", "remnant": "Value lost on leftover widths kept", "stock_strips": "Strips cut for stock",
         "returned": "Coil rests taken back to stock", "shortage": "Orders short or not delivered", "head_tail": "Head and tail scrap",
         "handling": "Coil handling", "setup": "Setups"}  # fmt: skip


def split(view, share=0.75):
    """The view with head and tail apart from the handling, as the engine makes it."""
    view = deepcopy(view)
    totals, parts = view["totals"], view["totals"]["breakdown"]
    both = parts["handling"] + parts.pop("head_tail", 0)
    parts |= {"head_tail": both * share, "handling": both * (1 - share)}
    totals["head_tail_kg"] = 123.4
    for run in view["runs"]:
        both = run["handling_cost"] + run.pop("head_tail_cost", 0)
        run |= {"head_tail_cost": both * share, "handling_cost": both * (1 - share)}
    return view


def joined(view):
    """The view as versions before that stored it."""
    view = deepcopy(split(view, 0))
    del view["totals"]["breakdown"]["head_tail"], view["totals"]["head_tail_kg"]
    for run in view["runs"]:
        del run["head_tail_cost"]
    return view


def sheets(view, settings, title="Week 51", lang="en"):
    book = load_workbook(io.BytesIO(plan_xlsx(view, settings, title, lang)))
    assert book.sheetnames == SHEETS[lang]
    for ws, name in zip(book, SHEETS["en"], strict=True):  # the tests below ask for the sheets by their English names
        ws.title = name
    return book


def table(ws):
    """Rows as dicts up to the empty line above the totals, and the totals."""
    rows = list(ws.iter_rows(values_only=True))
    head = rows[0]
    end = next((i for i, r in enumerate(rows) if i and not any(v is not None for v in r)), len(rows))
    return [dict(zip(head, r, strict=True)) for r in rows[1:end]], dict(zip(head, rows[-1], strict=True)) if end < len(
        rows
    ) else {}


def summary(ws):
    return {r[0]: r[1:] for r in ws.iter_rows(values_only=True) if r[0]}


# --- workbook ---


def test_summary_tells_cost_loss_floor_and_where_the_money_goes(plain):
    settings, _, _, _, view = plain
    view = split(view)
    totals = view["totals"]
    got = summary(sheets(view, settings)["Summary"])
    assert got["Plan cost"] == pytest.approx(
        (totals["total_cost"], totals["total_floor"], totals["total_cost"] - totals["total_floor"])
    )
    assert got["of which metal loss"][:2] == pytest.approx((totals["metal_cost"], totals["metal_floor"]))
    assert got["Metal loss, share of the metal used"][:2] == pytest.approx(
        (totals["metal_pct"] / 100, totals["metal_floor_pct"] / 100)
    )
    whole = totals["total_cost"]
    for part, name in PARTS.items():
        assert got[name][:2] == pytest.approx((totals["breakdown"][part], totals["breakdown"][part] / whole)), name
    assert totals["breakdown"].keys() == PARTS.keys()
    assert sum(totals["breakdown"].values()) == pytest.approx(whole)
    assert got["Head and tail scrap (kg)"][0] == 123.4
    assert "The metal loss and its floor do not contain the head and tail of the coils." in got
    assert got["Runs"][0] == len(view["runs"])


@pytest.mark.parametrize("lang", ["en", "vi"])
def test_head_and_tail_have_rows_and_a_column_of_their_own(plain, lang):
    settings, _, _, _, view = plain
    wb = sheets(split(view), settings, lang=lang)
    head, handling = [("Head and tail scrap", "Coil handling"), ("Cắt bỏ đầu, đuôi cuộn", "Lên xuống cuộn")][lang == "vi"]
    assert {head, f"{head} (kg)", handling} <= summary(wb["Summary"]).keys()
    rows, total = table(wb["Runs"])
    for name, key in ((head, "head_tail_cost"), (handling, "handling_cost")):
        want = [r[key] for r in split(view)["runs"]]
        assert [r[f"{name} (EUR)"] for r in rows] == pytest.approx(want)
        assert total[f"{name} (EUR)"] == pytest.approx(sum(want))


def test_plans_stored_before_that_say_what_their_handling_contains(plain):
    settings, _, _, _, view = plain
    old = joined(view)
    wb = sheets(old, settings)
    got = summary(wb["Summary"])
    assert got["Coil handling, head and tail"][0] == pytest.approx(old["totals"]["breakdown"]["handling"])
    assert not [name for name in got if name.startswith("Head and tail")]
    heads = [c.value for c in wb["Runs"][1]]
    assert heads[-1] == "Coil handling, head and tail (EUR)" and "Head and tail scrap (EUR)" not in heads


@pytest.mark.parametrize("floor", [{}, {"metal_floor_pct": None}, {"metal_floor_pct": 1.5}])
def test_no_metal_has_no_percentage(floor):
    settings, view = small([{"id": "C1"}], [{"id": "A"}], [])
    view["totals"] |= {"metal_pct": None} | floor
    row = summary(sheets(view, settings)["Summary"])["Metal loss, share of the metal used"]
    assert row == (None, 0.015 if floor.get("metal_floor_pct") else None, None)


def test_without_a_proof_no_floor_is_shown():
    settings, view = small([{"id": "C1"}], [{"id": "A"}], [{"coil": "C1", "strips": [{"order": "A", "count": 3}]}])
    assert "total_floor" not in view["totals"]
    got = summary(sheets(view, settings)["Summary"])
    assert got["Plan cost"][1:] == (None, None)
    assert "No floor has been proven for this plan yet." in got


@pytest.mark.parametrize(("width", "weight", "currency"), UNITS)
@pytest.mark.parametrize("lang", ["en", "vi"])
def test_numbers_are_numbers_in_the_users_units(width, weight, currency, lang):
    settings, _, _, _, view = demo(width_unit=width, weight_unit=weight, currency=currency)
    wb = sheets(view, settings, lang=lang)
    assert wb.sheetnames == ["Summary", "Runs", "Strips", "Orders"]
    mm, kg = {"mm": 1, "in": 25.4}[width], {"kg": 1, "t": 1000, "lb": 0.45359237}[weight]
    runs, strips, orders = wb["Runs"], wb["Strips"], wb["Orders"]
    names = {ws.title: [c.value for c in ws[1]] for ws in (runs, strips, orders)}
    assert all(names[n].count(x) == 1 for n in names for x in names[n])
    for ws in (runs, strips, orders):
        for c in ws[2]:
            unit = re.search(r"\((\S+)\)$", ws.cell(1, c.column).value)
            if unit and c.value is not None and "×" not in str(c.value):
                assert isinstance(c.value, int | float), ws.cell(1, c.column).value
                assert unit[1] in (width, weight, currency)
                assert c.number_format != "General"
    first = view["runs"][0]
    assert runs["G2"].value * mm == pytest.approx(first["width_mm"], abs=2e-3)
    assert runs["I2"].value * kg == pytest.approx(first["consumed_kg"], abs=2e-3)
    piece = first["pieces"][1]
    assert [strips.cell(3, c).value * mm for c in (8, 9, 10)] == pytest.approx(
        [piece[k] for k in ("width_mm", "from_mm", "to_mm")], abs=2e-3
    )
    assert strips["H3"].number_format == ("0.0000" if width == "in" else "#,##0.0")
    assert runs["Q2"].number_format == ("#,##0" if currency == "VND" else "#,##0.00")
    assert ("Khổ cuộn" in runs["G1"].value) == (lang == "vi")


def test_every_piece_of_every_coil_is_listed_from_edge_to_edge(plain):
    settings, _, _, _, view = plain
    rows, _ = table(sheets(view, settings)["Strips"])
    assert len(rows) == sum(len(r["pieces"]) for r in view["runs"])
    for run in view["runs"]:
        mine = [r for r in rows if r["Run"] == run["n"]]
        assert mine[0]["From reference edge (mm)"] == 0
        assert mine[-1]["To (mm)"] == run["width_mm"]
        for a, b in zip(mine, mine[1:], strict=False):
            assert a["To (mm)"] == b["From reference edge (mm)"]
        assert [r["Strip no."] for r in mine if r["Piece"] == "Strip"] == list(
            range(1, sum(s["count"] for s in run["strips"]) + 1)
        )


def test_totals_stand_apart_from_the_filtered_rows(plain):
    settings, _, _, _, view = plain
    wb = sheets(view, settings)
    rows, total = table(wb["Runs"])
    assert len(rows) == len(view["runs"])
    last = wb["Runs"].cell(1, wb["Runs"].max_column).column_letter
    assert wb["Runs"].auto_filter.ref == f"A1:{last}{len(rows) + 1}"
    assert total["Run"] == "Total"
    assert total["Weight used (kg)"] == pytest.approx(view["totals"]["consumed_kg"], abs=0.1)
    orders, total = table(wb["Orders"])
    assert len(orders) == len(view["orders"])
    assert total["Cost of shortage (EUR)"] == pytest.approx(view["totals"]["breakdown"]["shortage"])
    assert isinstance(orders[0]["Due date"], datetime)


def test_the_size_of_every_sheet_is_right_in_the_file(plain):
    settings, _, _, _, view = plain
    data = plan_xlsx(view, settings, "Week 51", "en")
    whole = load_workbook(io.BytesIO(data))
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for k, ws in enumerate(whole, 1):
            assert f'<dimension ref="{ws.dimensions}"' in z.read(f"xl/worksheets/sheet{k}.xml").decode(), ws.title


def test_a_new_setup_and_a_new_coil_start_with_a_line(plain):
    settings, _, _, _, view = plain
    wb = sheets(view, settings)
    for name, group in (("Runs", "B"), ("Strips", "A")):
        cells = [c for (c,) in wb[name][f"{group}2:{group}{len(table(wb[name])[0]) + 1}"]]
        lines = [c.border.top.style == "thin" for c in cells]
        assert lines == [False, *(a.value != b.value for a, b in zip(cells, cells[1:], strict=False))]
        assert any(lines)
        assert {(c.font.name, c.font.sz, c.alignment.vertical) for c in cells} == {("Arial", 10, "top")}


def test_the_largest_plan_is_written_in_seconds(plain):
    settings, _, _, _, view = plain
    view = deepcopy(view)
    for name in ("runs", "orders"):
        rows = view[name]
        view[name] = [rows[k % len(rows)] | ({"n": k + 1} if name == "runs" else {}) for k in range(5000)]
    start = time.monotonic()
    data = plan_xlsx(view, settings, "Week 51", "en")
    assert time.monotonic() - start < 20  # it took a minute with a cell object for every cell
    ws = load_workbook(io.BytesIO(data), read_only=True)["Strips"]
    assert ws.max_row == 1 + sum(len(r["pieces"]) for r in view["runs"])


def test_orders_that_need_attention_stand_out(plain):
    settings, _, _, _, view = plain
    ws = sheets(view, settings)["Orders"]
    rows = list(ws.iter_rows(min_row=2, max_row=len(view["orders"]) + 1))
    assert all(len({c.fill.fill_type for c in r}) == 1 for r in rows)
    marked = {r[0].value for r in rows if r[0].fill.fill_type}
    assert marked == {o["id"] for o in view["orders"] if o["state"] in ("short", "none", "over")}
    assert marked


@pytest.mark.parametrize("lang", ["en", "vi"])
def test_orders_that_no_coil_can_serve_are_listed_first(plain, lang):
    settings, _, _, _, view = plain
    lost = [
        OrderRow(id="=X1", customer="Nam Á", grade="DX51D", thickness_mm=3, width_mm=140, weight_kg=4000, due="2026-12-30"),
        OrderRow(id="S1", grade="DX51D", thickness_mm=3, width_mm=90, weight_kg=9000, kind="stock"),
    ]
    data = plan_xlsx(view, settings, "Week 51", lang, [o.model_dump(mode="json") for o in lost])
    book = load_workbook(io.BytesIO(data))
    ws = book[SHEETS[lang][3]]
    rows, total = table(ws)
    assert len(rows) == len(view["orders"]) + 2
    say = {name: text[lang == "vi"] for name, text in TEXT.items()}
    first = rows[0]
    assert [first[say[k]] for k in ("order", "customer", "state", "grade", "in_runs")] == [
        "=X1", "Nam Á", say["state.unserved"], "DX51D", None,
    ]  # fmt: skip
    assert [first[f"{say[k]} (kg)"] for k in ("ordered", "least", "most", "planned", "missing")] == [4000, None, None, 0, None]
    assert ws["A2"].fill.fill_type and ws["A3"].fill.fill_type
    assert total[f"{say['planned']} (kg)"] == pytest.approx(sum(o["delivered_kg"] for o in view["orders"]))
    got = summary(book[SHEETS[lang][0]])
    assert got[say["orders_unserved"]][0] == 1 and got[f"{say['unserved_kg']} (kg)"][0] == 4000  # stock is no order
    assert got[say["orders_short"]][0] == view["totals"]["orders_short"]


def test_no_word_about_orders_without_a_coil_where_there_are_none(plain):
    settings, _, _, _, view = plain
    assert TEXT["orders_unserved"][0] not in summary(sheets(view, settings)["Summary"])


def test_sheets_are_ready_to_read_and_to_print(plain):
    settings, _, _, _, view = plain
    wb = sheets(view, settings, title="R&D week 51")
    for ws in wb:
        assert ws.page_setup.fitToWidth == 1 and ws.sheet_properties.pageSetUpPr.fitToPage
        assert ws.page_setup.fitToHeight in (0, None)
        assert int(ws.page_setup.paperSize) == 9
        assert ws.oddFooter.left.text == "R&&D week 51"
        if ws.title != "Summary":
            assert ws.freeze_panes == "A2"
            assert ws.print_title_rows == "$1:$1"
            for c in ws[1]:
                assert ws.column_dimensions[c.column_letter].width >= max(map(len, c.value.split()))
    inch = demo(width_unit="in", weight_unit="lb")
    assert int(sheets(inch[4], inch[0])["Runs"].page_setup.paperSize) == 1


def test_long_texts_get_the_lines_they_need():
    ids = [f"SALES-ORDER-2026-{i:04}" for i in range(6)]
    strips = [{"order": i, "count": 1} for i in ids]
    settings, view = small(
        [{"id": "C1"}], [{"id": i, "width_mm": 100 + k} for k, i in enumerate(ids)], [{"coil": "C1", "strips": strips}]
    )
    ws = sheets(view, settings)["Runs"]
    cell = ws["L2"]
    assert all(i in cell.value for i in ids)
    assert cell.alignment.wrap_text
    assert ws.row_dimensions[2].height >= 15 * len(cell.value) / ws.column_dimensions["L"].width


NASTY = [
    '=HYPERLINK("http://x","y")',
    "+49 170",
    "-5",
    "@SUM(A1)",
    "=1+1",
    "<b>&amp;",
    "Công ty Thép ộ ẫ",
    "a\x07b\x0b",
    "'quoted",
    "1,5; 2",
    "</t></is></c>",
    "]]>&#65;",
]


def nasty():
    orders = [{"id": n, "customer": n, "width_mm": 80 + k} for k, n in enumerate(NASTY)]
    run = {"coil": "=C1", "strips": [{"order": n, "count": 1} for n in NASTY]}
    return small([{"id": "=C1", "location": "@home", "grade": "S235"}], orders, [run], name="=cmd()")


def test_text_never_becomes_a_formula():
    settings, view = nasty()
    data = plan_xlsx(view, settings, "=1+1", "en")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name in z.namelist():
            assert b"<f>" not in z.read(name), name
    wb = load_workbook(io.BytesIO(data))
    assert wb["Summary"]["A1"].value == "=1+1"
    for ws in wb:
        for row in ws.iter_rows():
            for c in row:
                assert c.data_type != "f"
                if isinstance(c.value, str) and c.value[:1] in "=+-@":
                    assert c.quotePrefix, c.value
    ids = [r["Order"] for r in table(wb["Orders"])[0]]
    assert ids == [n.replace("\x07", "").replace("\x0b", "") for n in NASTY]


def test_broken_rules_are_named_in_plain_words():
    orders = [{"id": "A", "width_mm": 700}]
    settings, view = small([{"id": "C1"}], orders, [{"coil": "C1", "strips": [{"order": "A", "count": 2}]}])
    assert view["problems"]
    for lang, words in (("en", "too wide for the coil"), ("vi", "lớn hơn khổ cuộn")):
        text = "\n".join(str(r[0]) for r in sheets(view, settings, lang=lang)["Summary"].iter_rows(values_only=True))
        assert words in text
        assert " nm" not in text
    assert "Lần xả 1, cuộn C1: " in text


def test_a_plan_without_runs():
    settings, view = small([{"id": "C1"}], [{"id": "A"}], [])
    wb = sheets(view, settings)
    assert wb["Runs"].max_row == 1
    assert table(wb["Orders"])[0][0]["State"] == "Not planned"
    assert len(plan_csv(view, settings).decode("utf-8-sig").splitlines()) == 1


@pytest.mark.parametrize(
    ("value", "digits", "least", "en", "vi"),
    [(1250.5, 3, 0, "1,250.5", "1.250,5"), (1250.0, 3, 0, "1,250", "1.250"), (2.0, 3, 2, "2.00", "2,00"), (0.0787, 4, 4, "0.0787", "0,0787"),
     (-0.0001, 2, None, "0.00", "0,00"), (100.0, 0, None, "100", "100"), (1234567.891, 2, None, "1,234,567.89", "1.234.567,89")],
)  # fmt: skip
def test_numbers_in_texts(value, digits, least, en, vi):
    assert number(value, digits, "en", least) == en
    assert number(value, digits, "vi", least) == vi


# --- CSV ---


@pytest.mark.parametrize(("width", "weight", "currency"), UNITS)
def test_csv_can_be_imported_again_and_is_the_same_plan(width, weight, currency):
    settings, coils, orders, _, view = demo(width_unit=width, weight_unit=weight, currency=currency)
    data = plan_csv(view, settings)
    assert data.startswith(b"\xef\xbb\xbf")
    guess = inspect(data, "plan.csv", "actual")
    assert guess["guessed_from"] == "header"
    result = read(data, "plan.csv", guess | {"kind": "actual"})
    assert result["errors"] == []
    again = check(settings, coils, orders, Constraints(), [RunRow(**r) for r in result["rows"]])["view"]
    assert again["totals"]["total_cost"] == pytest.approx(view["totals"]["total_cost"], abs=0.05)
    assert [r["segments"] for r in again["runs"]] == [r["segments"] for r in view["runs"]]
    assert [r["keep_remnant"] for r in again["runs"]] == [r["keep_remnant"] for r in view["runs"]]


def test_csv_has_one_line_for_each_order_in_each_run(plain):
    settings, _, _, _, view = plain
    rows = list(csv.DictReader(io.StringIO(plan_csv(view, settings).decode("utf-8-sig"))))
    assert len(rows) == sum(len(r["strips"]) for r in view["runs"])
    for order in view["orders"]:
        mine = [r for r in rows if r["Order"] == order["id"]]
        assert sum(float(r["Total weight (kg)"]) for r in mine) == pytest.approx(order["delivered_kg"], abs=0.1)
        assert sum(int(r["Strip coils"]) for r in mine) == order["strip_coils"]
    assert all(re.fullmatch(r"-?\d+(\.\d+)?", r["Weight used (kg)"]) for r in rows)


@pytest.mark.parametrize("weight", ["kg", "lb", "t"])
def test_csv_weights_cannot_be_taken_for_thousands(weight):
    settings, view = small([{"id": "C1", "weight_kg": 858.136}], [{"id": "A", "weight_kg": 500}],
                           [{"coil": "C1", "strips": [{"order": "A", "count": 5}]}], weight_unit=weight)  # fmt: skip
    data = plan_csv(view, settings)
    used = next(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))[f"Weight used ({weight})"]
    assert len(used.partition(".")[2]) != 3
    result = read(data, "plan.csv", inspect(data, "plan.csv", "actual") | {"kind": "actual"})
    assert result["rows"][0]["consumed_kg"] == pytest.approx(view["runs"][0]["consumed_kg"], abs=0.0005)


@pytest.mark.parametrize("lang", ["en", "vi"])
def test_the_count_of_strips_is_not_taken_for_the_most_allowed(plain, lang):
    """The columns "strips" and "most strips" stand side by side, and the importer goes by their names."""
    settings, *_, view = plain
    guess = inspect(plan_xlsx(view, settings, "Week 51", lang), "plan.xlsx", "actual")
    runs = load_workbook(io.BytesIO(plan_xlsx(view, settings, "Week 51", lang)))[guess["sheet"]]
    names = [c.value for c in runs[1]]
    assert names[guess["mapping"]["strips"]] == {"en": "Number of strips", "vi": "Tổng số băng"}[lang]


@pytest.mark.parametrize("weight", ["kg", "lb", "t"])
def test_a_plan_on_the_limit_keeps_all_rules_when_it_comes_back(weight):
    """The rest of the coil and the order are both exactly at the last gram that is allowed."""
    coils = [{"id": "C1", "weight_kg": 9583.375}]
    delivered = 7583.375 * 4 * 200 / 1250
    orders = [{"id": "A", "weight_kg": math.ceil(delivered * 1000) / 1000, "over_pct": 0}]
    rules = {"weight_unit": weight, "partial_min_return_kg": 2000, "head_tail_m": 0}
    run = {"coil": "C1", "consumed_kg": 7583.375, "strips": [{"order": "A", "count": 4}]}
    settings, view = small(coils, orders, [run], **rules)
    assert view["problems"] == []
    data = plan_csv(view, settings)
    result = read(data, "plan.csv", inspect(data, "plan.csv", "actual") | {"kind": "actual"})
    assert result["errors"] == []
    _, again = small(coils, orders, [RunRow(**result["rows"][0]).model_dump()], **rules)
    assert again["problems"] == []
    assert again["totals"]["total_cost"] == view["totals"]["total_cost"]


def test_csv_text_is_harmless_in_excel_and_comes_back_unchanged():
    settings, view = nasty()
    data = plan_csv(view, settings)
    for row in csv.reader(io.StringIO(data.decode("utf-8-sig"))):
        assert all(cell[:1] not in ("=", "+", "-", "@", "\t", "\r") for cell in row)
    result = read(data, "plan.csv", inspect(data, "plan.csv", "actual") | {"kind": "actual"})
    assert result["errors"] == []
    clean = {n.replace("\x07", "").replace("\x0b", "") for n in NASTY}
    assert {s["order"] for s in result["rows"][0]["strips"]} >= clean - {"'quoted"}
    assert result["rows"][0]["coil"] == "=C1"


def test_the_name_of_a_shipped_line_is_written_in_the_language_of_the_reader():
    settings, view = small(
        [{"id": "C1"}], [{"id": "A", "width_mm": 700}], [{"coil": "C1", "strips": [{"order": "A", "count": 1}]}]
    )
    for name, lang, shown in (
        ("Demo slitting line", "vi", "Dây chuyền: Dây chuyền mẫu"),
        ("Demo slitting line", "en", "Line: Demo slitting line"),
        ("run", "vi", "Dây chuyền: run"),  # a name of the user stays as it is
    ):
        named = settings.model_copy(update={"name": name})
        assert sheets(view, named, lang=lang)["Summary"]["A2"].value.endswith(shown)


@pytest.mark.parametrize("state", ["ok", "short", "over", "none", "stock"])
def test_an_order_is_called_the_same_on_the_screen_and_in_excel(state):
    screen = (ROOT / "web/src/i18n/common.vi.ts").read_text(encoding="utf-8")
    assert f"'orderState.{state}': '{TEXT[f'state.{state}'][1]}'" in screen


def test_an_order_without_a_coil_is_called_the_same_on_the_screen_and_in_excel():
    for lang, text in zip(("en", "vi"), TEXT["state.unserved"], strict=True):
        assert f"'plan.orders.noCoil': '{text}'" in (ROOT / f"web/src/i18n/plan.{lang}.ts").read_text(encoding="utf-8")
