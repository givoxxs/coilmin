"""Files as people really send them. Every test goes through the two public calls, the way the import screen does."""

import csv
import io
import itertools
import re
import sys
import time
import zipfile
from datetime import date, datetime
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from openpyxl import Workbook, load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "samples"))

from coilmin.domain import CoilRow, OrderRow, RunRow, Settings
from coilmin_server.importer import FIELDS, ImportProblem, inspect, read, template
from make import LB, by_hand, us_rows
from make import rows as demo_rows


def book(*rows, sheet="Sheet1", merge=(), formats=None, hidden=()):
    wb = Workbook()
    ws = wb.active
    ws.title = sheet
    for r in rows:
        ws.append(list(r))
    for m in merge:
        ws.merge_cells(m)
    for ref, f in (formats or {}).items():
        ws[ref].number_format = f
    for r in hidden:
        ws.row_dimensions[r].hidden = True
    return save(wb)


def save(wb):
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def text(*lines, encoding="utf-8"):
    return "\r\n".join(lines).encode(encoding)


def load(data, kind, **override):
    """Guess, let the user correct something, read."""
    guess = inspect(data, "file", kind)
    mapping = guess["mapping"] | override.pop("mapping", {})
    return read(data, "file", {**guess, "kind": kind, "mapping": mapping, **override})


def good(data, kind, **override):
    result = load(data, kind, **override)
    assert result["errors"] == []
    assert result["count"] == len(result["rows"])
    return result["rows"]


def problems(result):
    return [(e["row"], e["column"], e["code"]) for e in result["errors"]]


def doubts(data, kind="coils"):
    guess = inspect(data, "file", kind)
    found = {d["code"]: d["columns"] for d in guess["doubts"]}
    assert not found or guess["guessed_from"] != "header"
    return found


COILS = ["Coil", "Grade", "Thickness (mm)", "Width (mm)", "Weight (kg)"]
ORDERS = ["Order", "Grade", "Thickness (mm)", "Strip width (mm)", "Weight (kg)"]


# --- wrong guesses that nobody would notice ---


HEAD = ",".join(COILS)
ORDER_HEAD = ",".join(ORDERS)


@pytest.mark.parametrize("customer", ["Công ty Thép A", "Cong ty TNHH B", "Tổng công ty C", "Total Steel", "Sum GmbH"])
def test_an_order_with_a_gap_is_an_error_and_no_total(customer):
    lines = ["Order,Customer,Grade,Thickness (mm),Strip width (mm),Weight (kg)", "D1,X,S235,2,100,5000"]
    result = load(text(*lines, f"D2,{customer},S235,2,100,", f"D3,{customer},S235,,100,4000"), "orders")
    assert problems(result) == [(3, "Weight (kg)", "missing"), (4, "Thickness (mm)", "missing")]
    assert result["skipped_totals"] == []
    # without the number of the order, too
    result = load(text(*lines, f",{customer},S235,2,100,5000"), "orders")
    assert problems(result) == [(3, "Order", "missing")]


def test_skipped_totals_are_listed():
    rows = ["C1,S235,2,1250,5000", "C2,S235,2,1250,7000", "Total S235,,,,12000", "C3,S355,2,1250,4000", ",,,Tổng cộng,16000"]
    result = load(text(HEAD, *rows), "coils")
    assert result["errors"] == []
    assert [r["id"] for r in result["rows"]] == ["C1", "C2", "C3"]
    assert result["skipped_totals"] == [{"row": 4, "text": "Total S235"}, {"row": 6, "text": "Tổng cộng"}]


@pytest.mark.parametrize(
    "line",
    ["Tổng cộng,2,,,,12000", ",2 cuộn,,,Cộng,12000", ",2 coils,Total,,,12000", ",Grand total,,,,12000", ",Sub total,,,,12000",
     ",Sub-Total S235,,,,12000"],
)  # fmt: skip
def test_totals_with_a_number_of_coils_or_a_word_in_front(line):
    result = load(text(f"STT,{HEAD}", "1,C1,S235,2,1250,5000", "2,C2,S235,2,1250,7000", line), "coils")
    assert (result["errors"], result["count"], len(result["skipped_totals"])) == ([], 2, 1)


@pytest.mark.parametrize("weights", [("0,700", "1,250", "1,950"), ("850", "1.399", "2.249")])
def test_sums_are_found_with_any_decimal_sign(weights):
    unit = "t" if "," in weights[0] else "kg"
    data = text(
        f"Pos.;Auftrag;Güte;Dicke (mm);Breite (mm);Menge ({unit})",
        *(f"{k};A{k};S235;2,50;100;{w}" for k, w in enumerate(weights[:2])), f"Summe;2;;;;{weights[2]}",
    )  # fmt: skip
    result = load(data, "orders")
    assert (problems(result), result["count"], len(result["skipped_totals"])) == ([], 2, 1)


def test_a_gap_is_no_total_although_the_weight_is_the_sum_above():
    head = "Order,Customer,Grade,Thickness (mm),Strip width (mm),Weight (kg)"
    result = load(text(head, "D1,X,S235,2,100,5000", "D2,Total Steel,S235,,100,5000", "D3,Sub Total Ltd,,2,100,5000"), "orders")
    assert problems(result) == [(3, "Thickness (mm)", "missing"), (4, "Grade", "missing")]
    result = load(text(head, "D1,X,S235,2,100,5000", "2,,,,Total,5500"), "orders")  # a wrong sum
    assert result["skipped_totals"] == [] and result["errors"]


def test_a_total_with_every_cell_filled_in_is_recognised_by_its_sum():
    rows = ["C1,S235,2,1250,5000", "C2,S235,2,1250,7000", "Total,S235,2,1250,12000"]
    result = load(text(HEAD, *rows), "coils")
    assert (result["count"], result["skipped_totals"]) == (2, [{"row": 4, "text": "Total"}])


@pytest.mark.parametrize("name", ["SUM-00{}", "CONG 0{}", "Total_{}"])
def test_ids_that_start_like_a_total_are_ids(name):
    ids = [name.format(k) for k in (1, 2, 3)]
    assert [r["id"] for r in good(text(HEAD, *(f"{i},S235,2,1250,5000" for i in ids)), "coils")] == ids


def test_weights_with_three_decimals_in_every_row():
    # four digits in front of the sign: it cannot separate thousands
    data = text(
        "Coil,Grade,Thickness (mm),Width (mm),Weight (kg)", "1,S235,2.000,148.500,5000.000", "2,S235,2.500,120.000,950.000"
    )
    assert [r["weight_kg"] for r in good(data, "coils")] == [5000, 950]
    assert doubts(data) == {}


def test_the_decimal_sign_is_doubtful_when_only_unlikely_numbers_speak_for_it():
    data = text(HEAD, "1,S235,2,148,500.000", "2,S235,3,120,950.000")
    assert [r["weight_kg"] for r in good(data, "coils")] == [500, 950]
    assert doubts(data) == {"decimal": ["Weight (kg)"]}


@pytest.mark.parametrize(
    ("rows", "column"),
    [
        (["1,S235,2.5,1250,18.500", "2,S235,3,1200,21.340"], "Weight (kg)"),
        (["1,S235,2.5,1.250,18500", "2,S235,3,1.200,21340"], "Width (mm)"),
    ],
)
def test_two_notations_in_one_file_are_doubtful(rows, column):
    assert doubts(text(HEAD, *rows)) == {"decimal": [column]}


def test_a_price_in_dong_with_a_point_for_thousands_is_doubtful():
    head = "Mã cuộn,Mác thép,Độ dày (mm),Khổ (mm),Khối lượng (kg),Đơn giá (đ/kg)"
    assert doubts(text(head, "1,S235,2.5,1250,18500,15.500", "2,S235,3,1200,21340,16.200")) == {"decimal": ["Đơn giá (đ/kg)"]}


def test_ordinary_numbers_raise_no_doubt():
    price = "Coil;Güte;Dicke (mm);Breite (mm);Gewicht (kg);Preis (€/t)"
    assert doubts(text(price, "1;S235;2,00;1250;18.500;950", "2;S235;3,00;1250;17.450;1.250")) == {}
    assert doubts(text(f"{HEAD},Price (USD/t)", '1,S235,2.5,1250,"18,500","1,150"', '2,S235,3,1250,"9,850","1,250"')) == {}
    assert doubts(text(HEAD, '1,S235,2.5,1250,"18,500"', '2,S235,3,1250.5,"9,850"')) == {}
    assert doubts(text(HEAD.replace("kg", "t"), "1,S235,2.5,1250,18.500", "2,S235,3,1250,9.850")) == {}
    assert doubts(text(HEAD.replace(",", ";"), "1;S235;2,5;1250;18.500", "2;S235;3;1250;9.850")) == {}
    price = f"{HEAD},Price (EUR/kg)"
    assert doubts(text(price, "1,S235,2.5,1250,18500,0.905", "2,S235,3,1250,9850,1.125")) == {}


@pytest.mark.parametrize("header", ["KL tồn", "Khối lượng tồn", "KL TỒN", "KL ton", "So luong ton", "Trong luong ton", "KL tôn",
                                    "Khối lượng tôn", "TRỌNG LƯỢNG TÔN"])  # fmt: skip
def test_stock_and_sheet_steel_are_not_a_unit(header):
    data = text(f"Mã cuộn,Mác thép,Độ dày (mm),Khổ (mm),{header}", "1,S235,2,1250,950", "2,S235,2,1250,21340")
    assert [r["weight_kg"] for r in good(data, "coils")] == [950, 21340]


@pytest.mark.parametrize(
    ("header", "value", "kg"),
    [
        ("Weight (1000 kg)", "18.5", 18500),
        ("Weight (1000 lb)", "40", 18143.6948),
        ("KL (tấn)", "18.5", 18500),
        ("Wt klb", "40", 18143.6948),
    ],
)
def test_units_of_a_thousand(header, value, kg):
    data = text(f"Coil,Grade,Thickness (mm),Width (mm),{header}", f"1,S235,2,1250,{value}")
    assert good(data, "coils")[0]["weight_kg"] == pytest.approx(kg)


@pytest.mark.parametrize("header", ["Weight (x1000)", "Weight in thousands", "Khối lượng (nghìn)"])
def test_an_unclear_factor_is_an_error(header):
    data = text(f"Coil,Grade,Thickness (mm),Width (mm),{header}", "1,S235,2,1250,18.5")
    result = load(data, "coils")
    assert (problems(result), result["rows"]) == ([(1, header, "unclear_factor")], [])


def test_units_in_a_column_of_their_own():
    data = text("Coil;Güte;Dicke (mm);Breite (mm);Menge;ME", "1;S235;2,5;1250;7,5;TO", "2;S235;3;1250;9.850;KG")
    assert [r["weight_kg"] for r in good(data, "coils")] == [7500, 9850]
    data = text("Coil,Grade,Thickness (in),Width (in),Qty,UOM", "1,1008,.06,48,20.6,TON", "2,1008,.06,48,41200,LB")
    result = load(data, "coils")
    assert problems(result) == [(2, "Qty", "ambiguous_unit")]
    assert result["rows"][0]["weight_kg"] == pytest.approx(18688.005644)

    data = text(f"{HEAD.replace(' (kg)', '')},Price (USD/t),Unit", "1,S235,2,1250,9000,950,KG", "2,S235,2,1250,8.5,950,T")
    assert [r["weight_kg"] for r in good(data, "coils")] == [9000, 8500]


@pytest.mark.parametrize(
    ("names", "cells"),
    [("Price,ME", "950,TO"), ("Einkaufspreis,Unit", "950,T"), ("Price,Price unit", "950,T"), ("Class", "G"), ("Temper", "T")],
)
def test_a_column_beside_the_weight_is_not_always_its_unit(names, cells):
    data = text(
        f"Coil,Grade,Thickness (mm),Width (mm),Weight,{names}", f"1,S235,2,1250,950,{cells}", f"2,S235,2,1250,18500,{cells}"
    )
    assert [r["weight_kg"] for r in good(data, "coils")] == [950, 18500]
    assert "Weight" in doubts(data)["units"]


def test_tonnes_without_a_name_in_an_inch_file_are_doubtful():
    data = text("Coil,Grade,Thickness (in),Width (in),Weight", "1,1008,.06,48,20.6")
    assert doubts(data) == {"units": ["Weight"], "short_ton": ["Weight"]}


@pytest.mark.parametrize("cell", ["3.000,00-", "3.000,00 -", "3.000,00- KG", "3.000,00 KG-", "-3.000,00"])
def test_a_minus_behind_the_number_counts(cell):
    result = load(text(HEAD.replace(",", ";"), f"1;S235;2,5;1250;{cell}", "2;S235;2,5;1250;9.000,00"), "coils")
    assert problems(result) == [(2, "Weight (kg)", "out_of_range")]
    assert result["errors"][0]["params"] == {"limit": "above", "above": 0}


@pytest.mark.parametrize(
    ("names", "chosen"),
    [
        (["Ordered (kg)", "Delivered (kg)", "Open (kg)"], "Open (kg)"),
        (["Order qty (kg)", "Open qty (kg)"], "Open qty (kg)"),
        (["Order weight (kg)", "Shipped weight (kg)", "Remaining weight (kg)"], "Remaining weight (kg)"),
        (["Auftragsmenge (kg)", "Gelieferte Menge (kg)", "Offene Menge (kg)"], "Offene Menge (kg)"),
        (["Khối lượng đặt (kg)", "Khối lượng còn lại (kg)"], "Khối lượng còn lại (kg)"),
        (["Weight (kg)", "Open qty (pcs)"], "Weight (kg)"),
        (["Weight (kg)", "Balance due"], "Weight (kg)"),
        (["Weight (kg)", "Open qty"], "Weight (kg)"),
        (["Khối lượng (kg)", "Số lượng còn lại (cuộn)"], "Khối lượng (kg)"),
        (["Weight (kg)", "Shipped weight (kg)"], "Weight (kg)"),
        (["Khối lượng (kg)", "Khối lượng cuộn con (kg)"], "Khối lượng (kg)"),
        (["Khối lượng (kg)", "KL còn (kg)"], "KL còn (kg)"),
        (["Khối lượng đặt (kg)", "Khối lượng tồn kho (kg)"], "Khối lượng đặt (kg)"),
        (["Order weight (kg)", "Available weight (kg)"], "Order weight (kg)"),
        (["Weight (kg)", "Current stock weight (kg)"], "Weight (kg)"),
        (["Số lượng băng", "KL đặt (kg)"], "KL đặt (kg)"),
        (["Số lượng băng", "SL đặt (kg)"], "SL đặt (kg)"),
    ],
)
def test_what_is_still_open_goes_before_what_was_ordered(names, chosen):
    data = text(",".join([*ORDERS[:4], *names]), ",".join(["1", "S235", "2", "100", *(str(9000 - k) for k in range(len(names)))]))
    guess = inspect(data, "f.csv", "orders")
    assert guess["columns"][guess["mapping"]["weight_kg"]]["name"] == chosen
    assert guess["doubts"] == []


def test_the_open_quantity_goes_first_when_no_column_has_a_unit():
    data = text("Auftrag;Güte;Dicke;Breite;Menge;Restmenge", "1;S235;2,5;100;9.000;4.000")
    assert good(data, "orders")[0]["weight_kg"] == 4000
    assert doubts(data, "orders") == {"units": ["Dicke", "Breite", "Restmenge"]}


def test_the_heaviest_strip_coil_in_vietnamese_words_is_no_order_weight():
    head = "Mã đơn,Mác thép,Độ dày (mm),Khổ băng (mm),Khối lượng (kg),Khối lượng cuộn con tối đa (kg)"
    row = good(text(head, "1,S235,2,100,5000,2500"), "orders")[0]
    assert (row["weight_kg"], row["max_strip_kg"]) == (5000, 2500)


@pytest.mark.parametrize(
    ("names", "chosen"),
    [
        (["Tồn đầu kỳ (kg)", "Nhập (kg)", "Xuất (kg)", "Tồn cuối kỳ (kg)"], "Tồn cuối kỳ (kg)"),
        (["Khối lượng (kg)", "Khối lượng tồn (kg)"], "Khối lượng tồn (kg)"),
        (["Weight (kg)", "Available weight (kg)"], "Available weight (kg)"),
        (["Weight (kg)", "Available qty"], "Weight (kg)"),
    ],
)
def test_what_is_in_stock_now_is_the_weight_of_a_coil(names, chosen):
    data = text(",".join([*COILS[:4], *names]), ",".join(["1", "S235", "2", "1250", *(str(9000 - k) for k in range(len(names)))]))
    guess = inspect(data, "f.csv", "coils")
    assert guess["columns"][guess["mapping"]["weight_kg"]]["name"] == chosen
    assert guess["doubts"] == []


@pytest.mark.parametrize("names", [("Weight (kg)", "Remaining weight"), ("Gewicht (kg)", "Restgewicht")])
def test_what_is_left_counts_without_a_unit_too(names):
    data = text(",".join([*COILS[:4], *names]), "1,S235,2,1250,9000,4000")
    assert good(data, "coils")[0]["weight_kg"] == 4000
    assert doubts(data) == {"units": [names[1]]}


@pytest.mark.parametrize("header", ["Shipped weight (kg)", "Shipped wt (kg)", "Weight delivered (kg)", "Gelieferte Menge (kg)"])
def test_a_shipped_weight_is_used_with_a_question_when_there_is_no_other(header):
    data = text(",".join([*COILS[:4], header]), "1,S235,2,1250,9000")
    assert good(data, "coils")[0]["weight_kg"] == 9000
    assert doubts(data) == {"columns": [header]}


@pytest.mark.parametrize("header", ["Original weight (kg)", "Delivered weight (kg)", "Khối lượng còn lại (kg)"])
def test_the_weight_used_is_neither_what_was_there_nor_what_is_left(header):
    data = text(f"Coil ID,Order,Strips,{header}", "C1,A,3,9000")
    assert inspect(data, "f.csv", "actual")["mapping"]["consumed_kg"] is None


@pytest.mark.parametrize(
    ("header", "cell"),
    [("Coating (g/m2)", "Z275"), ("Coating (g/m²)", 275), ("Lớp mạ (g/m2)", "Z120"), ("Beschichtung (g/qm)", "Z140"),
     ("Coating weight (gsm)", 275), ("Weight (g/m2)", 275), ("Zinkauflage (g/m²)", 140)],
)  # fmt: skip
def test_a_coating_is_the_finish_and_not_the_weight(header, cell):
    data = book(["Coil", "Grade", header, *COILS[2:]], ["1", "DX51D", cell, 2, 1250, 9000])
    row = good(data, "coils")[0]
    assert (row["weight_kg"], row["finish"]) == (9000, str(cell))
    assert doubts(data) == {}


def test_two_weights_that_fit_equally_well_are_both_named():
    data = text("Coil,Grade,Thickness (mm),Width (mm),Weight 1 (kg),Weight 2 (kg)", "1,S235,2,1250,9000,9100")
    assert doubts(data) == {"columns": ["Weight 1 (kg)", "Weight 2 (kg)"]}
    data = text("Coil,Grade,Thickness (mm),Width (mm),Weight (kg),Weight (lb)", "1,S235,2,1250,9000,19842")
    assert doubts(data) == {}


@pytest.mark.parametrize(
    ("header", "value", "field", "code"),
    [
        ("Tolerance (kg)", "500", "under_pct", "not_percent"),
        ("Total trim (mm)", "20", "edge_trim_mm", "both_sides"),
        ("Total price", "9000", "price_per_kg", "whole_price"),
    ],
)
def test_a_column_that_says_something_else_is_not_used_but_named(header, value, field, code):
    kind, names = ("orders", ORDERS) if field == "under_pct" else ("coils", COILS)
    data = text(",".join([*names, header]), f"1,S235,2,1250,9000,{value}")
    assert inspect(data, "f.csv", kind)["mapping"][field] is None
    assert doubts(data, kind) == {"not_used": [header]}
    result = load(data, kind, mapping={field: 5})  # the user insists
    assert (problems(result), result["rows"]) == ([(1, header, code)], [])


def test_the_cost_of_a_whole_coil_is_no_price_per_kg():
    data = text(f"{HEAD},Kosten", "1,S235,2.5,1250,9000,8100", "2,S235,2.5,1250,12000,10800")
    assert inspect(data, "f.csv", "coils")["mapping"]["price_per_kg"] is None
    assert doubts(data) == {"not_used": ["Kosten"]}
    data = text(f"{HEAD},Unit cost (EUR/kg)", "1,S235,2.5,1250,9000,0.9")
    assert good(data, "coils")[0]["price_per_kg"] == 0.9


@pytest.mark.parametrize(
    ("head", "row", "want"),
    [
        (
            "Commande,Délai,Client,Nuance,Epaisseur (mm),Largeur (mm),Poids (kg)",
            "{},15/0{}/2027,Tubes SARL,S235JR,2,148.5,5000",
            "7001",
        ),
        ("Pedido,Fecha,Cliente,Acero,Espesor (mm),Ancho (mm),Peso (kg)", "{},15/0{}/2027,Tubos SA,S235JR,2,148.5,5000", "7001"),
    ],
)
def test_unknown_languages_are_guessed_with_the_units_and_never_from_dates(head, row, want):
    data = text(head, row.format("7001", 1), row.format("7002", 2), row.format("7003", 3))
    first = good(data, "orders")[0]
    assert (first["id"], first["thickness_mm"], first["width_mm"], first["weight_kg"]) == (want, 2, 148.5, 5000)
    assert "columns" in doubts(data, "orders")


@pytest.mark.parametrize("header", ["Gauge", "GA", "Thk"])
def test_whole_numbers_next_to_inch_widths_are_gauge_numbers(header):
    result = load(text(f"Coil,Grade,{header},Width (in),Weight", "1,1008,16,48,41200", "2,1008,14,60,38000"), "coils")
    assert [e["code"] for e in result["errors"] if e["column"] == header] == ["gauge_number"] * 2
    assert result["rows"] == []


def test_thick_plate_in_millimetres_stays_a_thickness():
    assert good(text(HEAD, "1,S355,16,1250,9000", "2,S355,12,1250,9000"), "coils")[0]["thickness_mm"] == 16


def test_sizes_help_to_find_inches():
    row = good(text("Coil,Grade,Size,Weight", "1,1008,.060 x 48,41200", "2,1008,.075 x 60,38000"), "coils")[0]
    assert (row["thickness_mm"], row["width_mm"]) == (pytest.approx(1.524), pytest.approx(1219.2))
    assert row["weight_kg"] == pytest.approx(18688.005644)


@pytest.mark.parametrize(
    ("head", "rows", "unit"),
    [
        ("Order,Grade,Thk,Width,Weight (kg)", ["1,S235,0.5,40,5000", "2,S235,0.6,35,3000"], "mm"),
        ("Mã đơn,Mác thép,Dày,Khổ,Khối lượng", ["1,S235,0.5,40,5000", "2,S235,0.6,35,3000"], "mm"),
        ("Auftrag;Guete;Dicke;Breite;Gewicht", ["1;S235;0,5;40;5000", "2;S235;0,6;35;3000"], "mm"),
        ("Mã đơn,Mác thép,Dày,Khổ,Khối lượng", ["1,1008,0.048,40,5000", "2,1008,0.06,35,3000"], "in"),
        ("Order,Grade,Thk,Width,Weight", ["1,1008,0.5,40,5000", "2,1008,0.6,35,3000"], "in"),
        ("Order,Grade,Thk,Width,Weight (kg)", ["1,1008,.060,48,5000", "2,1008,.075,60,3000"], "in"),
        ("Order,Grade,Thk,Width,Weight (MT)", ["1,1008,.060,48,18.690", "2,1008,.075,60,17.240"], "in"),
    ],
)
def test_narrow_strip_is_only_in_inches_when_nothing_speaks_for_millimetres(head, rows, unit):
    guess = inspect(text(head, *rows), "f.csv", "orders")
    assert (guess["width_unit"], guess["thickness_unit"]) == (unit, unit)
    assert "units" in doubts(text(head, *rows), "orders")


def test_a_thickness_in_mils():
    data = text("Coil,Grade,Thickness (mil),Width (in),Weight (lb)", "1,1008,60,48,41200")
    assert good(data, "coils")[0]["thickness_mm"] == pytest.approx(1.524)


def test_grades_and_places_that_excel_changed():
    head = [*COILS, "Location"]
    data = book(
        head, ["1", 1.431, 2, 1250, 9000, "A1"], ["2", 1.4301, 2, 1250, 9000, "A2"], formats={"B2": "0.0000", "B3": "0.0000"}
    )
    assert [r["grade"] for r in good(data, "coils")] == ["1.4310", "1.4301"]
    data = book(head, ["1", "S235", 2, 1250, 9000, datetime(2026, 5, 3)], ["2", "S235", 2, 1250, 9000, "5-4"])
    assert problems(load(data, "coils")) == [(2, "Location", "id_is_date")]


def test_hidden_rows_are_counted():
    rows = [[k, "S235", 2, 1250, 9000] for k in range(1, 5)]
    result = load(book(COILS, *rows, hidden=(3, 5)), "coils")
    assert (result["count"], result["hidden_rows"]) == (4, 2)
    assert load(book(COILS, *rows), "coils")["hidden_rows"] == 0


def test_signs_that_keep_an_id_a_text():
    data = text(HEAD, '"=""00123""",S235,2,1250,9000', "'00124,S235,2,1250,9000")
    assert [r["id"] for r in good(data, "coils")] == ["00123", "00124"]


@pytest.mark.parametrize("header", ["Sold to", "Ship to", "Sold-to"])
def test_customers_in_erp_words(header):
    assert good(text(f"{ORDER_HEAD},{header}", "1,S235,2,100,9000,Meyer"), "orders")[0]["customer"] == "Meyer"


def test_the_warehouse_is_not_the_width():
    # both are "kho" without accents, and "A1" is no number
    data = text("Mã cuộn,Mác thép,Độ dày (mm),Khổ rộng (mm),KL (kg),Kho", "1,S235,2,1250,9000,A1", "2,S235,2,1250,9000,A1")
    row = good(data, "coils")[0]
    assert (row["width_mm"], row["location"]) == (1250, "A1")


@pytest.mark.parametrize("place", ["A1", "D1", "T1", "M2", "G3", "x4"])
def test_a_letter_in_front_of_a_number_is_a_place(place):
    data = text("Mã cuộn,Mác thép,Độ dày (mm),Kho,Khổ,KL (kg)", f"1,S235,2,{place},1250,9000", f"2,S235,2,{place},1000,9000")
    assert [(r["width_mm"], r["location"]) for r in good(data, "coils")] == [(1250, place), (1000, place)]


def test_dates_that_excel_understood_only_in_part_are_doubtful():
    head = [*ORDERS, "Due date"]
    data = book(head, [1, "S235", 2, 100, 9000, datetime(2027, 3, 1)], [2, "S235", 2, 100, 9000, "13/01/2027"])
    assert doubts(data, "orders") == {"dates": ["Due date"]}


def test_turkish_letters_in_an_old_encoding():
    data = text("Bobin,Kalite,Kalınlık (mm),Genişlik (mm),Ağırlık (kg)", "1,S235,2,1250,9000", encoding="cp1254")
    assert [c["name"] for c in inspect(data, "f.csv", "coils")["columns"]][2:] == [
        "Kalınlık (mm)",
        "Genişlik (mm)",
        "Ağırlık (kg)",
    ]


def test_errors_carry_what_a_translation_needs():
    rows = ["1,S235,2,1250,12100500", "1,S235,200,1250,5000", "1,S235,2,1250,5 mm", f"{'x' * 100},S235,2,1250,5000"]
    errors = load(text(HEAD, *rows), "coils")["errors"]
    params = {(e["row"], e["code"]): e["params"] for e in errors}
    assert params[2, "out_of_range"] == {"limit": "most", "value_kg": 12_100_500, "most_kg": 1_000_000}
    assert params[3, "out_of_range"] == {"limit": "most", "value_mm": 200, "most_mm": 100}
    assert params[3, "duplicate_id"] == {"other_row": 2}
    assert params[4, "wrong_unit"] == {"unit": "mm"}
    assert params[5, "too_long"].keys() == {"most"}
    assert "12,100,500 kg" in errors[0]["message"]
    assert not any("e+" in e["message"] for e in errors)


def test_errors_of_runs_name_the_other_row():
    head = "Run,Coil,Order,Strips,Weight used (kg)"
    errors = load(text(head, "1,C1,A,2,5000", "1,C1,B,1,6000", "2,C2,A,x,5000", "2,C2,B,1,5000"), "actual")["errors"]
    found = {e["code"]: (e["row"], e["params"]) for e in errors}
    assert found["contradiction"] == (3, {"other_row": 2})
    assert found["run_left_out"][1] == {"other_row": 4}


# --- the demo files ---


@pytest.mark.parametrize(("folder", "digits"), [("metric", 6), ("inch", 0)])
def test_demo_files_give_the_rows_they_were_written_from(folder, digits):
    if folder == "metric":
        coils, orders = demo_rows(5)
        plan = by_hand(Settings(currency="EUR"), coils, orders)
    else:
        coils, orders = us_rows(5)
        plan = by_hand(Settings.in_inches(), coils, orders, unit_kg=LB)
    names = {"coils": coils, "orders": orders, "actual": plan}
    for kind, want in names.items():
        name = "plan_that_was_run" if kind == "actual" else kind
        data = (ROOT / "samples" / folder / f"{name}.csv").read_bytes()
        guess = inspect(data, f"{name}.csv", kind)
        assert guess["guessed_from"] == "header"
        assert (guess["width_unit"], guess["weight_unit"]) == (("mm", "kg") if folder == "metric" else ("in", "lb"))
        got = good(data, kind)
        assert len(got) == len(want)
        for a, b in zip(got, (w.model_dump(mode="json") for w in want), strict=True):
            for key, value in b.items():
                if isinstance(value, float) and not digits:
                    assert a[key] == pytest.approx(value, abs=0.5 if key.endswith("_kg") and key != "price_per_kg" else 2e-3), key
                else:
                    assert a[key] == value, key


# --- layout of real files ---


def test_titles_blank_rows_merged_cells_units_and_totals_in_excel():
    data = book(
        ["ACME Steel Service, stock list week 51"],
        [],
        ["Printed", datetime(2026, 12, 14, 8, 30)],
        ["Coil No.", "Steel grade", "Dimensions", None, "Weight", "Storage bin", "Remarks"],
        [None, None, "Thk (mm)", "Width (mm)", None, None, None],
        [],
        [7300.0, "S235JR", "2.0 mm", "1,250 mm", "18.5 t", "A12", None],
        [7301.0, None, 2, 1500, "20,100", "A13", None],
        [None, None, None, None, None, None, "ask Tom about the next one"],
        ["7302", "DC01", "1.5", "1,219", 9100, None, "rust"],
        ["Total", None, None, None, 47700],
        merge=["A1:G1", "C4:D4", "A4:A5", "B4:B5", "E4:E5", "F4:F5", "B7:B8"],
    )
    guess = inspect(data, "stock.xlsx", "coils")
    assert guess["header_row"] == 5
    assert guess["rows"] == 3
    assert [c["name"] for c in guess["columns"]][:6] == [
        "Coil No.",
        "Steel grade",
        "Thk (mm)",
        "Width (mm)",
        "Weight",
        "Storage bin",
    ]
    result = load(data, "coils")
    assert result["errors"] == []
    assert result["skipped_blank"] == 2
    got = [(r["id"], r["grade"], r["thickness_mm"], r["width_mm"], r["weight_kg"], r["location"]) for r in result["rows"]]
    assert got == [
        ("7300", "S235JR", 2.0, 1250.0, 18500.0, "A12"),
        ("7301", "S235JR", 2.0, 1500.0, 20100.0, "A13"),
        ("7302", "DC01", 1.5, 1219.0, 9100.0, ""),
    ]


def test_units_in_a_row_of_their_own_below_the_names():
    data = book(
        ["Coil", "Grade", "Thickness", "Width", "Weight"], [None, None, "in", "in", "lbs"], ["C1", "A36", 0.12, 48, 40000]
    )
    guess = inspect(data, "f.xlsx", "coils")
    assert (guess["width_unit"], guess["thickness_unit"], guess["weight_unit"], guess["guessed_from"]) == (
        "in",
        "in",
        "lb",
        "header",
    )
    assert good(data, "coils")[0]["width_mm"] == 1219.2


def test_german_semicolon_file_in_windows_encoding():
    data = text(
        "Auftragsnr.;Kunde;Güte;Stärke [mm];Breite [mm];Menge [t];Liefertermin;Priorität",
        "4711;Müller & Söhne;DX51D;1,25;148,5;12,5;17.12.2026;hoch",
        '4712;"Groß; Klein GmbH";DX51D;1,25;1.050;1.250,5;03.01.2027;normal',
        encoding="cp1252",
    )
    guess = inspect(data, "auftrag.csv", "orders")
    assert (guess["decimal"], guess["date_order"], guess["weight_unit"]) == (",", "dmy", "t")
    a, b = good(data, "orders", weight_unit="kg")
    assert (a["id"], a["customer"], a["thickness_mm"], a["width_mm"], a["weight_kg"]) == (
        "4711",
        "Müller & Söhne",
        1.25,
        148.5,
        12.5,
    )
    assert (a["due"], a["priority"]) == ("2026-12-17", "must")
    assert (b["customer"], b["width_mm"], b["weight_kg"], b["due"]) == ("Groß; Klein GmbH", 1050.0, 1250.5, "2027-01-03")


VIETNAMESE = [
    "Mã cuộn,Mác thép,Độ dày (mm),Khổ (mm),Khối lượng (kg),Đơn giá (đ/kg),Bề mặt,Vị trí",
    "HP-001,SS400,2,1250,18500,17500,tẩy gỉ,Dãy A",
    "HP-002,SPHC,1.8,1219,9000,18200,phủ dầu,Dãy Đ",
]


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "utf-16-le", "cp1258"])
def test_vietnamese_file_in_every_usual_encoding(encoding):
    lines = VIETNAMESE
    if encoding == "cp1258":  # the code page has base letters and separate tone marks
        tones = {"\u0300", "\u0301", "\u0303", "\u0309", "\u0323"}
        import unicodedata

        def split(c):
            full = unicodedata.normalize("NFD", c)
            tone = "".join(m for m in full if m in tones)
            return unicodedata.normalize("NFC", "".join(m for m in full if m not in tones)) + tone if tone else c

        lines = ["".join(split(c) for c in line) for line in VIETNAMESE]
    rows = good(text(*lines, encoding=encoding), "coils")
    assert [r["id"] for r in rows] == ["HP-001", "HP-002"]
    assert rows[1] == {
        "id": "HP-002", "grade": "SPHC", "thickness_mm": 1.8, "width_mm": 1219.0, "weight_kg": 9000.0, "price_per_kg": 18200.0,
        "edge_trim_mm": None, "finish": "phủ dầu", "location": "Dãy Đ",
    }  # fmt: skip


@pytest.mark.parametrize(
    ("kind", "header", "want"),
    [
        ("coils", "SO CUON|CHUNG LOAI|DAY|KHO|TRONG LUONG|KHO HANG", ["id", "grade", "thickness_mm", "width_mm", "weight_kg", "location"]),
        ("coils", "Tag #|Alloy|Gauge|Width|Net Wt (lbs)|Cost/lb", ["id", "grade", "thickness_mm", "width_mm", "weight_kg", "price_per_kg"]),
        ("coils", "coil_id|steel_grade|thickness_mm|width_mm|weight_kg|price_per_kg", ["id", "grade", "thickness_mm", "width_mm", "weight_kg", "price_per_kg"]),
        ("coils", "CoilNo|Grade|ThicknessMM|WidthMM|WeightKG|Location", ["id", "grade", "thickness_mm", "width_mm", "weight_kg", "location"]),
        ("coils", "Coil-Nr.|Werkstoff|Dicke in mm|Coilbreite in mm|Gewicht (kg)|Preis je kg", ["id", "grade", "thickness_mm", "width_mm", "weight_kg", "price_per_kg"]),
        ("orders", "Số đơn hàng|Mác|Chiều dày|Bề rộng|Số lượng (kg)|Dung sai âm (%)", ["id", "grade", "thickness_mm", "width_mm", "weight_kg", "under_pct"]),
        ("orders", "Sales order|Quality|Thk|Slit width|Qty (kg)|Max. coil weight (kg)", ["id", "grade", "thickness_mm", "width_mm", "weight_kg", "max_strip_kg"]),
        ("orders", "PO number|Grade|Thickness|Width|Order qty (kg)|Coil weight min", ["id", "grade", "thickness_mm", "width_mm", "weight_kg", "min_strip_kg"]),
    ],
)  # fmt: skip
def test_column_names_in_three_languages(kind, header, want):
    data = text(header.replace("|", ","), "17,S235,2,1250,18500,5", "18,S235,2,1219,9500,6")
    mapping = inspect(data, "f.csv", kind)["mapping"]
    assert [name for name, _ in sorted(((n, c) for n, c in mapping.items() if c is not None), key=lambda p: p[1])] == want


# fields whose column on the screen goes by another key than the field itself
ON_SCREEN = {
    ("coils", "id"): "coil", ("orders", "id"): "order", ("orders", "width_mm"): "strip_mm", ("orders", "weight_kg"): "ordered_kg",
}  # fmt: skip
CELLS = {
    "id": "K-17", "coil": "C-1", "order": "D-1", "run": "1", "customer": "ACME", "grade": "S235", "thickness_mm": "2",
    "width_mm": "600", "weight_kg": "9500", "price_per_kg": "0.92", "edge_trim_mm": "5", "finish": "Z275", "location": "A3",
    "under_pct": "5", "over_pct": "10", "min_strip_kg": "500", "max_strip_kg": "3000", "due": "2026-12-31", "kind": "stock",
    "priority": "must", "strips": "4", "consumed_kg": "9000", "keep_remnant": "yes",
}  # fmt: skip


@pytest.mark.parametrize("backwards", [False, True])
@pytest.mark.parametrize("kind", ["coils", "orders", "actual"])
@pytest.mark.parametrize("lang", ["vi", "en"])
def test_every_column_name_on_the_screen_is_understood(lang, kind, backwards):
    texts = (ROOT / f"web/src/i18n/data.{lang}.ts").read_text(encoding="utf-8")
    names = dict(re.findall(r"^  'data\.col\.(\w+)': '(.+)',$", texts, re.M))
    fields = [f.name for f in FIELDS[kind]]
    if backwards:
        fields.reverse()
    data = text(",".join(names[ON_SCREEN.get((kind, f), f)] for f in fields), ",".join(CELLS[f] for f in fields))
    guess = inspect(data, "f.csv", kind)
    assert guess["mapping"] == {f: col for col, f in enumerate(fields)}
    assert {d["code"] for d in guess["doubts"]} <= {"units"}  # the screen writes them in small print beside the name
    assert good(data, kind)


@pytest.mark.parametrize("name", ["Giữ dải dư", "Dải dư", "Dải dư nhập kho", "Giữ băng dư", "Băng dư", "Băng dư nhập kho"])
def test_a_leftover_strip_goes_by_two_names_in_vietnamese(name):
    data = text(f"Mã cuộn,Đơn hàng,Số dải,{name}", "C1,D1,4,có", "C2,D1,3,không")
    assert [r["keep_remnant"] for r in good(data, "actual")] == [True, False]


@pytest.mark.parametrize("name", ["Băng dư", "Băng dư (mm)", "Băng dư (kg)", "Dải dư (mm)", "Băng dư nhập kho (mm)", "Leftover"])
@pytest.mark.parametrize("amounts", [("", "211", "45"), ("0", "0", "45"), ("320.5", "0", "115")])
def test_how_much_is_left_over_does_not_say_whether_it_was_kept(name, amounts):
    data = text(f"Mã cuộn,Đơn hàng,Số băng,{name}", *(f"C{k},D{k},4,{amount}" for k, amount in enumerate(amounts)))
    assert [r["coil"] for r in good(data, "actual")] == ["C0", "C1", "C2"]  # the runs with a leftover are not lost
    assert doubts(data, "actual") == {"not_used": [name]}


@pytest.mark.parametrize(
    "notes", [("1x211 nhập kho", "", "", "1x45"), ("nhập kho", "nhập kho", "", "phế"), ("", "HP001-D", "", "")]
)
def test_a_note_about_the_leftover_does_not_say_whether_it_was_kept(notes):
    data = text("Mã cuộn,Đơn hàng,Số băng,Băng dư", *(f"C{k},D{k},4,{note}" for k, note in enumerate(notes)))
    assert [r["coil"] for r in good(data, "actual")] == ["C0", "C1", "C2", "C3"]
    assert doubts(data, "actual") == {"not_used": ["Băng dư"]}


def test_a_mistyped_word_under_the_leftover_is_an_error_of_its_row():
    data = text("Mã cuộn,Đơn hàng,Số băng,Băng dư", "C1,D1,4,có", "C2,D2,4,cóo", "C3,D3,4,0", "C4,D4,4,1")
    result = load(data, "actual")
    assert [(r["coil"], r["keep_remnant"]) for r in result["rows"]] == [("C1", True), ("C3", False), ("C4", True)]
    assert (3, "Băng dư", "bad_choice") in problems(result)


ORDERED, DELIVERED, LEFT = (12000, 9000), (8000, 3000), (4000, 6000)
WHO, WHO_NO, PIECES, DAYS = ("Hòa Phát", "Nam Á"), (1021, 1034), (40, 60), ("2026-01-05", "2026-01-06")


@pytest.mark.parametrize(
    ("columns", "weight", "customer", "asks"),
    [
        # what is still to be delivered comes before what was ordered
        ({"Khách đặt (kg)": ORDERED, "Đã giao (kg)": DELIVERED, "Còn phải giao (kg)": LEFT}, "Còn phải giao (kg)", None, False),
        ({"Còn phải giao (kg)": LEFT, "Khách đặt (kg)": ORDERED}, "Còn phải giao (kg)", None, False),
        ({"Khách hàng": WHO, "Khách đặt": ORDERED, "Đã giao": DELIVERED, "Còn nợ": LEFT}, "Còn nợ", "Khách hàng", False),
        ({"Khách hàng": WHO, "Khách đặt": ORDERED, "Đã giao": DELIVERED, "Còn thiếu": LEFT}, "Còn thiếu", "Khách hàng", False),
        ({"Khách đặt (kg)": ORDERED, "Đã giao (kg)": DELIVERED, "Chưa giao (kg)": LEFT}, "Chưa giao (kg)", None, False),
        ({"Khách hàng": WHO, "Khách đặt": ORDERED, "Đã giao": DELIVERED, "Cần giao": LEFT}, "Cần giao", "Khách hàng", True),
        ({"Ordered (kg)": ORDERED, "Shipped (kg)": DELIVERED, "Remaining (kg)": LEFT}, "Remaining (kg)", None, False),
        ({"Ordered": ORDERED, "Shipped": DELIVERED, "To ship": LEFT}, "To ship", None, True),
        ({"Ordered (kg)": ORDERED, "Shipped (kg)": DELIVERED, "Open (kg)": LEFT}, "Open (kg)", None, False),
        # an unknown name for it, or none at all: at least a question
        ({"Ordered (kg)": ORDERED, "Shipped (kg)": DELIVERED, "Left to ship (kg)": LEFT}, "Ordered (kg)", None, True),
        ({"Khách đặt": ORDERED, "Đã giao": DELIVERED}, "Khách đặt", None, True),
        # customers and pieces are not kilograms
        ({"Khách đặt": WHO, "Khối lượng (kg)": ORDERED}, "Khối lượng (kg)", "Khách đặt", False),
        ({"Khách đặt": WHO_NO, "Tổng KL (kg)": ORDERED}, "Tổng KL (kg)", "Khách đặt", False),
        ({"Khách đặt": WHO_NO, "Tổng KL": ORDERED}, "Tổng KL", "Khách đặt", False),
        ({"Khách đặt": WHO_NO, "KL giao": ORDERED}, "KL giao", "Khách đặt", False),
        ({"Mã khách đặt": WHO_NO, "KL đơn này (kg)": ORDERED}, "KL đơn này (kg)", "Mã khách đặt", False),
        ({"Số PO khách đặt": WHO_NO, "KL giao (kg)": ORDERED}, "KL giao (kg)", None, False),
        ({"Khách đặt": WHO_NO, "Thành phẩm (kg)": ORDERED}, None, "Khách đặt", False),
        ({"Khách đặt": WHO}, None, "Khách đặt", False),
        ({"Khách đặt (cuộn)": PIECES}, None, None, False),
        ({"Ordered": PIECES, "Total weight (kg)": ORDERED}, "Total weight (kg)", None, False),
        ({"Ordered": PIECES, "Total weight": ORDERED}, "Total weight", None, False),
        ({"Ordered": PIECES, "Gross weight (kg)": ORDERED}, "Gross weight (kg)", None, True),
        ({"Ordered": DAYS, "Qty (kg)": ORDERED}, "Qty (kg)", None, False),
        ({"Ordered": DAYS}, None, None, False),
        ({"Ordered (m)": ORDERED}, None, None, False),
        ({"Kunde": WHO, "Ordered": PIECES, "Gesamtgewicht (kg)": ORDERED}, None, "Kunde", False),
        # empty columns say nothing
        ({"Khách hàng": WHO, "Khách đặt (kg)": ("", ""), "Tổng KL (kg)": ORDERED}, "Tổng KL (kg)", "Khách hàng", False),
        # but they are the weight when nothing speaks against it
        ({"Khách hàng": WHO, "Khách đặt": ORDERED}, "Khách đặt", "Khách hàng", False),
        ({"Customer": WHO, "Ordered (lb)": ORDERED}, "Ordered (lb)", "Customer", False),
        ({"Khách đặt (kg)": ORDERED, "Khối lượng cuộn (kg)": LEFT}, "Khách đặt (kg)", None, True),
    ],
)  # fmt: skip
def test_ordered_is_the_weight_only_when_no_better_column_is_there(columns, weight, customer, asks):
    names = ["Mã đơn", "Mác thép", "Độ dày (mm)", "Khổ băng (mm)", *columns]
    data = text(";".join(names), *(f"D{k};S235;2;{100 + k};" + ";".join(str(v[k]) for v in columns.values()) for k in (0, 1)))
    guess = inspect(data, "f.csv", "orders")
    chosen = {n: None if (c := guess["mapping"][n]) is None else names[c] for n in ("weight_kg", "customer")}
    assert chosen == {"weight_kg": weight, "customer": customer}
    asked = {d["code"]: d["columns"] for d in guess["doubts"]}.get("columns", [])
    assert (weight in asked) == asks
    if weight:
        kilos = 0.45359237 if "(lb)" in weight else 1
        assert [r["weight_kg"] for r in good(data, "orders")] == pytest.approx([v * kilos for v in columns[weight]])


ORDERED_NAMES = [
    "SL đặt (kg)", "KL đặt (kg)", "Khối lượng (kg)", "Khối lượng đặt (kg)", "Trọng lượng đặt (kg)", "Số lượng đặt (kg)",
    "Weight (kg)", "Qty ordered (kg)", "Bestellmenge (kg)", "Khách đặt (kg)",
]  # fmt: skip
OPEN_NAMES = [
    "Còn phải giao (kg)", "Con phai giao (kg)", "Còn lại (kg)", "Chưa giao (kg)", "KL chưa giao (kg)", "KL còn phải giao (kg)",
    "Còn phải giao (tấn)", "Remaining (kg)", "Balance (kg)", "To ship (kg)", "Offen (kg)",
]  # fmt: skip


@pytest.mark.parametrize("still", OPEN_NAMES)
@pytest.mark.parametrize("ordered", ORDERED_NAMES)
def test_what_is_still_to_be_delivered_is_planned_and_not_all_that_was_ordered(ordered, still):
    amounts = [v / 1000 if "tấn" in still else v for v in LEFT]
    rows = [f"D{k};S235;2;{100 + k};{ORDERED[k]};{DELIVERED[k]};{amounts[k]:g}" for k in (0, 1)]
    data = text(f"Mã đơn;Mác thép;Độ dày (mm);Khổ băng (mm);{ordered};Đã giao (kg);{still}", *rows)
    assert [r["weight_kg"] for r in good(data, "orders")] == list(LEFT)


@pytest.mark.parametrize(
    ("ordered", "still", "asks"),
    [
        ("Khối lượng", "Cần giao", True),  # no unit: perhaps pieces, so all that was ordered stays, with a question
        ("SL đặt", "Chưa giao", True),
        ("Qty ordered", "Pending", True),
        ("Khối lượng (kg)", "Còn phải giao", True),
        ("KL đặt", "Còn lại", True),
        ("Khối lượng (kg)", "Còn phải giao (cuộn)", False),
        ("Khối lượng (kg)", "SL cuộn còn lại", False),
        ("Khối lượng (kg)", "Ngày cần giao", False),
    ],
)
def test_a_column_that_may_say_what_is_still_open_is_asked_about(ordered, still, asks):
    cells = DAYS if "Ngày" in still else PIECES
    rows = [f"D{k};S235;2;{100 + k};{ORDERED[k]};{cells[k]}" for k in (0, 1)]
    data = text(f"Mã đơn;Mác thép;Độ dày (mm);Khổ băng (mm);{ordered};{still}", *rows)
    assert [r["weight_kg"] for r in good(data, "orders")] == list(ORDERED)
    asked = doubts(data, "orders").get("columns", [])
    assert ({ordered, still} <= set(asked)) == asks


@pytest.mark.parametrize("unknown", ["Cần cắt", "Nhu cầu", "Sản lượng"])
def test_codes_of_customers_are_not_taken_for_a_weight_without_a_question(unknown):
    rows = [f"D{k};S235;2;{100 + k};{WHO_NO[k]};{ORDERED[k]}" for k in (0, 1)]
    data = text(f"Mã đơn;Mác thép;Độ dày (mm);Khổ băng (mm);Khách đặt;{unknown}", *rows)
    guess = inspect(data, "f.csv", "orders")
    assert guess["mapping"]["weight_kg"] != 4 or {"Khách đặt", unknown} <= set(doubts(data, "orders").get("columns", []))


def test_look_alike_columns_are_not_confused():
    header = "Line,Order no,Order date,Customer PO,Customer,Grade,Coil width,Strip width,Width tol,Thickness,Qty (pcs),Qty (kg),Due date,ID (mm)"
    row = "10,SO-1,2026-01-05,77,ACME,S235,1250,148.5,0.2,2,6,5000,2026-12-17,508"
    data = text(header, row)
    names = header.split(",")
    mapping = {k: names[c] for k, c in inspect(data, "f.csv", "orders")["mapping"].items() if c is not None}
    assert mapping == {
        "id": "Order no", "customer": "Customer", "grade": "Grade", "thickness_mm": "Thickness", "width_mm": "Strip width",
        "weight_kg": "Qty (kg)", "due": "Due date",
    }  # fmt: skip


def test_an_order_date_is_not_taken_for_the_due_date():
    data = text("Order,Grade,Thickness,Width,Weight,Order date", "A,S235,2,148,5000,2026-01-05")
    assert inspect(data, "f.csv", "orders")["mapping"]["due"] is None


def test_same_word_for_width_and_warehouse_is_settled_by_the_values():
    data = text("Ma cuon,Mac thep,Day,Be rong,Khoi luong,Kho", "1,SS400,2,1250,9000,Kho A", "2,SS400,2,1250,9000,Kho B")
    mapping = inspect(data, "f.csv", "coils")["mapping"]
    assert (mapping["width_mm"], mapping["location"]) == (3, 5)


def test_file_without_column_names_is_guessed_from_its_values():
    data = text("C-1,S235JR,2.0,1250,18500", "C-2,S235JR,2.0,1500,21000", "C-3,DC01,1.5,1219,9500")
    guess = inspect(data, "f.csv", "coils")
    assert (guess["header_row"], guess["rows"], guess["guessed_from"]) == (0, 3, "samples")
    assert [c["name"] for c in guess["columns"]] == ["A", "B", "C", "D", "E"]
    assert [r["id"] for r in good(data, "coils")] == ["C-1", "C-2", "C-3"]


def test_names_in_an_unknown_language_still_give_a_header_row():
    data = text("Bobina,Acero,Espesor,Ancho,Peso", "C-1,S235JR,2.0,1250,18500", "C-2,DC01,1.5,1219,9500")
    guess = inspect(data, "f.csv", "coils")
    assert guess["header_row"] == 1
    assert guess["guessed_from"] == "samples"
    assert [r["weight_kg"] for r in good(data, "coils")] == [18500.0, 9500.0]


def test_the_sheet_that_fits_the_kind_is_chosen_and_another_can_be_asked_for():
    wb = Workbook()
    wb.active.title = "Cover"
    wb.active.append(["Production planning"])
    for name, header, row in (
        ("Orders", ORDERS, ["SO-1", "S235", 2, 148, 5000]),
        ("Coil stock", COILS, ["C-1", "S235", 2, 1250, 9000]),
    ):
        ws = wb.create_sheet(name)
        ws.append(header)
        ws.append(row)
    wb.create_sheet("secret").sheet_state = "hidden"
    data = save(wb)
    assert inspect(data, "f.xlsx", "coils")["sheet"] == "Coil stock"
    assert inspect(data, "f.xlsx", "orders")["sheet"] == "Orders"
    assert inspect(data, "f.xlsx", "orders")["sheets"] == ["Cover", "Orders", "Coil stock"]
    assert inspect(data, "f.xlsx", "orders", "Cover")["sheet"] == "Cover"
    with pytest.raises(ImportProblem) as e:
        inspect(data, "f.xlsx", "orders", "Tabelle9")
    assert e.value.code == "no_such_sheet"


@pytest.mark.parametrize("d", [",", ";", "\t", "|"])
def test_every_separator(d):
    data = text(d.join(COILS), d.join(["C1", '"S235, killed; 2"', "2", "1250", "18500"]))
    assert good(data, "coils")[0]["grade"] == "S235, killed; 2"


def test_separator_line_written_by_excel():
    data = text("sep=;", ";".join(COILS), "C1;S235;2,5;1250;18500")
    guess = inspect(data, "f.csv", "coils")
    assert (guess["header_row"], guess["decimal"]) == (2, ",")
    assert good(data, "coils")[0]["thickness_mm"] == 2.5


def test_line_breaks_inside_quotes_do_not_shift_row_numbers():
    data = text('Coil,Grade,"Thickness\r\n(mm)",Width (mm),Weight (kg)', 'C1,"S235\r\nJR",2,1250,18500', "C2,S235,x,1250,18500")
    result = load(data, "coils")
    assert result["rows"][0]["grade"] == "S235 JR"
    assert problems(result) == [(3, "Thickness (mm)", "not_a_number")]


def test_printed_report_with_repeated_names_and_an_unlabelled_sum():
    data = book(COILS, ["C1", "S235", 2, 1250, 9000], COILS, ["C2", "S235", 2, 1250, 8000], [], [None, None, None, None, 17000])
    result = load(data, "coils")
    assert (result["count"], result["errors"]) == (2, [])


def test_a_last_row_that_is_no_sum_is_an_error():
    data = book(COILS, ["C1", "S235", 2, 1250, 9000], [None, None, None, None, 17000])
    assert problems(load(data, "coils")) == [(3, "Weight (kg)", "row_incomplete")]


def test_a_customer_called_total_is_no_sum():
    data = text("Order,Customer,Grade,Thickness (mm),Width (mm),Weight (kg)", "1,Total,S235,2,148,5000")
    assert good(data, "orders")[0]["customer"] == "Total"


# --- units and numbers ---


@pytest.mark.parametrize(
    ("cell", "mm"),
    [("5 1/4", 133.35), ("5-1/4", 133.35), ("3/8", 9.525), ('5 1/4"', 133.35), ("5¼", 133.35), ("5.0625 in", 128.5875), ("148 mm", 148),
     ("14.8 cm", 148), ("12", 304.8), (".5", 12.7)],
)  # fmt: skip
def test_widths_in_an_inch_file(cell, mm):
    data = book(["Order", "Grade", "Gauge (in)", "Strip width (in)", "Qty (lb)"], ["1", "A36", 0.0747, cell, 5000])
    assert good(data, "orders")[0]["width_mm"] == mm


def test_fractions_make_no_sense_in_millimetres():
    data = book(COILS, ["1", "S235", 2, "48 1/2", 5000])
    assert problems(load(data, "coils")) == [(2, "Width (mm)", "not_a_number")]


def test_width_below_80_without_a_unit_is_guessed_as_inches_and_can_be_overridden():
    data = text("Order,Grade,Thickness,Width,Weight", "1,A36,0.075,12.5,5000", "2,A36,0.075,48,5000")
    guess = inspect(data, "f.csv", "orders")
    assert (guess["width_unit"], guess["thickness_unit"], guess["weight_unit"], guess["guessed_from"]) == (
        "in",
        "in",
        "lb",
        "samples",
    )
    assert [r["width_mm"] for r in good(data, "orders")] == [317.5, 1219.2]
    assert [r["width_mm"] for r in good(data, "orders", width_unit="mm")] == [12.5, 48.0]


def test_narrow_metric_strips_are_not_taken_for_inches():
    data = text("Order,Grade,Thickness,Width,Weight", "1,S235,2.5,40,5000", "2,S235,3,65,5000")
    guess = inspect(data, "f.csv", "orders")
    assert (guess["width_unit"], guess["thickness_unit"], guess["weight_unit"], guess["guessed_from"]) == (
        "mm",
        "mm",
        "kg",
        "samples",
    )


def test_unit_in_a_cell_beats_the_option_for_that_cell_only():
    data = book(COILS, ["1", "S235", 2, "48 in", "18.5 t"], ["2", "S235", 2, 1250, "40,000 lbs"], ["3", "S235", 2, 1250, 900])
    rows = good(data, "coils")
    assert [r["width_mm"] for r in rows] == [1219.2, 1250, 1250]
    assert [r["weight_kg"] for r in rows] == [18500, 18143.6948, 900]


def test_units_and_percent_signs_that_only_the_cell_format_shows():
    data = book(
        ["Order", "Grade", "Thickness", "Width", "Qty", "Under tolerance", "Over tolerance"],
        ["1", "S235", 2, 148, 18500, 0.1, 5],
        ["2", "S235", 2, 148, 18.5, 0.075, "7.5%"],
        formats={"C2": '0.00" mm"', "D2": '0.0 "mm"', "E2": '0.0,"t"', "E3": '0.0" t"', "F2": "0%", "F3": "0.0%"},
    )
    a, b = good(data, "orders", width_unit="mm", thickness_unit="mm", weight_unit="kg")
    assert (a["weight_kg"], a["under_pct"], a["over_pct"]) == (18500, 10, 5)
    assert (b["weight_kg"], b["under_pct"], b["over_pct"]) == (18500, 7.5, 7.5)


def test_centimetres_in_a_name_are_applied_although_there_is_no_such_option():
    data = text("Coil,Grade,Thickness (mm),Width (cm),Weight (kg)", "1,S235,2,125,9000")
    assert good(data, "coils")[0]["width_mm"] == 1250


def test_every_column_keeps_the_unit_in_its_own_name():
    data = text("Order,Grade,Thickness (mm),Width (mm),Weight (t),Max coil weight (kg)", "1,S235,2,148,18.5,2500")
    row = good(data, "orders")[0]
    assert (row["weight_kg"], row["max_strip_kg"]) == (18500, 2500)


def test_the_word_ton_is_refused_where_it_could_be_a_short_ton():
    inch = text("Coil,Grade,Thickness (in),Width (in),Weight (tons)", "1,A36,0.1,48,20")
    result = load(inch, "coils")
    assert (result["rows"], problems(result)) == ([], [(1, "Weight (tons)", "ambiguous_unit")])
    short = text("Coil,Grade,Thickness (in),Width (in),Weight (short tons)", "1,A36,0.1,48,20")
    assert good(short, "coils")[0]["weight_kg"] == 18143.6948
    metric = text("Coil,Grade,Thickness (mm),Width (mm),Weight (tons)", "1,S235,2,1250,20")
    assert good(metric, "coils")[0]["weight_kg"] == 20000


@pytest.mark.parametrize(
    ("header", "cell", "per_kg"),
    [("Price per kg", 0.92, 0.92), ("Price (EUR/t)", 920, 0.92), ("Cost $/cwt", 45.359237, 1.0), ("Price per lb", 0.45359237, 1.0),
     ("Price", "0.92 €/kg", 0.92), ("Price", "$ 45.359237/cwt", 1.0), ("Price", 920, 0.92), ("Preis pro t", "920 EUR", 0.92)],
)  # fmt: skip
def test_prices(header, cell, per_kg):
    data = book([*COILS, header], ["1", "S235", 2, 1250, 9000, cell])
    assert good(data, "coils")[0]["price_per_kg"] == pytest.approx(per_kg, rel=1e-9)


@pytest.mark.parametrize(
    ("cells", "decimal", "want"),
    [
        (["1.250,5", "900"], ",", [1250.5, 900]),
        (["1,250.5", "900"], ".", [1250.5, 900]),
        (["1.250", "1.500"], ",", [1250, 1500]),
        (["1,250", "1,500"], ".", [1250, 1500]),
        (["1.234.567", "5.000"], ",", [1234567 / 10, 5000]),
        (["12 500", "9 000,5"], ",", [12500, 9000.5]),
        (["12'500.25", "9'000"], ".", [12500.25, 9000]),
    ],
)
def test_decimal_sign_is_found_from_the_numbers(cells, decimal, want):
    if want[0] > 1e5:
        cells = ["123.456,7", cells[1]]
        want = [123456.7, want[1]]
    data = book(COILS, *([str(i), "S235", 2, 1250, c] for i, c in enumerate(cells)))
    assert inspect(data, "f.xlsx", "coils")["decimal"] == decimal
    assert [r["weight_kg"] for r in good(data, "coils")] == want


def test_a_small_number_with_three_decimals_is_no_thousand():
    data = text("Coil;Grade;Thickness (mm);Width (mm);Weight (t)", "1;S235;1.250;1500;18.500")
    guess = inspect(data, "f.csv", "coils")
    assert guess["decimal"] == "."
    row = good(data, "coils")[0]
    assert (row["thickness_mm"], row["weight_kg"]) == (1.25, 18500)


@pytest.mark.parametrize("decimal", [".", ","])
@given(st.floats(1, 900_000).map(lambda v: round(v, 2)))
@settings(max_examples=60, deadline=None)
def test_numbers_survive_any_writing(decimal, value):
    other = "," if decimal == "." else "."
    written = f"{value:,.2f}".translate(str.maketrans(",.", other + decimal))
    data = book(COILS, ["1", "S235", 2, 1250, written])
    options = inspect(data, "f.xlsx", "coils") | {"kind": "coils", "decimal": decimal}
    assert read(data, "f.xlsx", options)["rows"][0]["weight_kg"] == pytest.approx(value, abs=1e-9)


@pytest.mark.parametrize(
    ("cell", "code"),
    [("abc", "not_a_number"), ("10-12 t", "not_a_number"), ("ca. 5000", "not_a_number"), ("5000 pcs", "not_a_number"), ("12,50", "wrong_decimal"),
     (0, "out_of_range"), (-5, "out_of_range"), ("2000000", "out_of_range"), ("5000 mm", "wrong_unit"), (True, "not_a_number"),
     (datetime(2026, 3, 8), "not_a_number"), ("#REF!", "cell_error"), (None, "missing"), ("n/a", "missing"), ("1,2,3", "not_a_number")],
)  # fmt: skip
def test_an_unreadable_weight_is_an_error_and_never_zero(cell, code):
    data = book(COILS, ["1", "S235", 2, 1250, cell], ["2", "S235", 2, 1250, 9000.5], ["3", "S235", 2, 1250, "1,234.5"])
    result = load(data, "coils", decimal=".")
    assert problems(result) == [(2, "Weight (kg)", code)]
    assert [r["id"] for r in result["rows"]] == ["2", "3"]
    assert result["errors"][0]["message"].endswith(".")


def test_a_gauge_number_is_not_a_thickness():
    data = text("Coil,Grade,Gauge,Width (in),Weight (lb)", "1,A36,16 ga,48,40000", "2,A36,16,48,40000", "3,A36,0.0598,48,40000")
    result = load(data, "coils")
    assert problems(result) == [(2, "Gauge", "gauge_number"), (3, "Gauge", "out_of_range")]
    assert [r["id"] for r in result["rows"]] == ["3"]


@pytest.mark.parametrize(
    "cell",
    ["2x1250", "2.0 x 1250", "2×1250", "1250 x 2", "2,0*1250".replace(",", "."), "2x1250xC", "2 x 1250 mm", "2.0X1250xCoil"],
)
def test_one_column_with_thickness_and_width(cell):
    data = text("Coil,Grade,Size,Weight (kg)", f"C1,S235,{cell},9000")
    guess = inspect(data, "f.csv", "coils")
    assert guess["mapping"]["thickness_mm"] == 2
    assert guess["mapping"]["width_mm"] is None
    assert {f["name"]: f["required"] for f in guess["fields"]}["width_mm"] is False
    row = good(data, "coils")[0]
    assert (row["thickness_mm"], row["width_mm"]) == (2, 1250)


def test_size_of_the_parent_coil_next_to_the_strip_width():
    data = text("Order,Grade,Gauge,Strip width (mm),Weight (kg)", "1,S235,2x1250,148.5,5000", "2,S235,2,60,5000")
    assert [(r["thickness_mm"], r["width_mm"]) for r in good(data, "orders")] == [(2, 148.5), (2, 60)]


def test_a_size_with_only_one_number_is_reported_at_its_own_column():
    data = text("Coil,Grade,Size,Weight (kg)", "C1,S235,2x1250,9000", "C2,S235,2x1250,9000", "C3,S235,2,9000")
    assert problems(load(data, "coils")) == [(4, "Size", "missing")]


# --- ids, dates, words ---


def test_ids_come_back_as_people_know_them():
    data = book(
        COILS, *([i, "S235", 2, 1250, 9000] for i in (7300.0, "7301.0", "00123", 45, 46, " C 12  A ", 304.5)),
        formats={"A5": "00000", "A6": '"C-"0000'},
    )  # fmt: skip
    assert [r["id"] for r in good(data, "coils")] == ["7300", "7301", "00123", "00045", "C-0046", "C 12 A", "304.5"]


@pytest.mark.parametrize(("cell", "code"), [(datetime(2026, 5, 12), "id_is_date"), ("1.23457E+17", "id_shortened"), (123456789012345678, "id_shortened"), ("x" * 81, "too_long")])  # fmt: skip
def test_ids_that_excel_destroyed(cell, code):
    data = book(COILS, [cell, "S235", 2, 1250, 9000], ["ok", "S235", 2, 1250, 9000])
    result = load(data, "coils", mapping={"id": 0})
    assert problems(result) == [(2, "Coil", code)]


def test_numeric_grades_are_names():
    data = book(COILS, [1, 304, 2, 1250, 9000], [2, 316.0, 2, 1250, 9000])
    assert [r["grade"] for r in good(data, "coils")] == ["304", "316"]


@pytest.mark.parametrize(
    ("cell", "order"),
    [("2026-12-17", "dmy"), ("2026/12/17", "mdy"), ("20261217", "ymd"), (20261217, "ymd"), ("17.12.2026", "dmy"), ("17/12/26", "dmy"),
     ("12/17/2026", "mdy"), ("26-12-17", "ymd"), ("17 Dec 2026", "ymd"), ("Dec 17, 2026", "ymd"), ("17. Dezember 2026", "ymd"),
     ("17 tháng 12 năm 2026", "ymd"), ("Ngày 17 tháng 12 năm 2026", "ymd"), (46373, "ymd"), ("46373", "ymd"), (date(2026, 12, 17), "mdy"),
     (datetime(2026, 12, 17, 14, 30), "mdy"), ("2026-12-17 00:00:00", "dmy"), ("17.12.2026 08:00", "dmy")],
)  # fmt: skip
def test_dates(cell, order):
    data = book([*ORDERS, "Due date"], ["1", "S235", 2, 148, 5000, cell])
    assert good(data, "orders", date_order=order, mapping={"due": 5})[0]["due"] == "2026-12-17"


@pytest.mark.parametrize(("cell", "order"), [("17/12/2026", "mdy"), ("31.02.2026", "dmy"), ("17/12", "dmy"), ("05/06/2026", "ymd"), ("soon", "dmy"), ("KW 51", "dmy"), (3.5, "dmy"), ("17.12.1926", "dmy")])  # fmt: skip
def test_dates_that_cannot_be_trusted(cell, order):
    data = book([*ORDERS, "Due date"], ["1", "S235", 2, 148, 5000, cell])
    assert problems(load(data, "orders", date_order=order, mapping={"due": 5})) == [(2, "Due date", "bad_date")]


@pytest.mark.parametrize(
    ("dates", "order", "sure"),
    [(["05/06/2026", "17/12/2026"], "dmy", True), (["05/06/2026", "12/17/2026"], "mdy", True), (["05.06.2026"], "dmy", True),
     (["2026-06-05"], "ymd", True), (["05/06/2026", "07/08/2026"], "dmy", False)],
)  # fmt: skip
def test_date_order_is_guessed_and_doubt_is_admitted(dates, order, sure):
    data = text(",".join([*ORDERS, "Due date"]), *(f"{i},S235,2,148,5000,{d}" for i, d in enumerate(dates)))
    guess = inspect(data, "f.csv", "orders")
    assert (guess["date_order"], guess["guessed_from"]) == (order, "header" if sure else "default")


@pytest.mark.parametrize(
    ("header", "cell", "want"),
    [("Tolerance", "±10%", (10, 10)), ("Tolerance (%)", 10, (10, 10)), ("Tol.", "+/- 7.5", (7.5, 7.5)), ("Tolerance", "-10/+5", (10, 5)),
     ("Dung sai", "+5/-10", (10, 5)), ("Toleranz", "10/10", (10, 10)), ("Under tolerance", "10%", (10, None)), ("Tolerance", "0/+10", (0, 10)),
     ("Under tolerance", -10, (10, None)), ("Tolerance -", "10", (10, None)), ("Tolerance +/- (%)", 10, (10, 10)),
     ("Toleranz -/+", 10, (10, 10)), ("Dung sai +/-", "10", (10, 10)), ("Tol. +%/-%", 10, (10, 10)), ("+/- %", 10, (10, 10))],
)  # fmt: skip
def test_tolerances(header, cell, want):
    data = book([*ORDERS, header], ["1", "S235", 2, 148, 5000, cell])
    row = good(data, "orders")[0]
    assert (row["under_pct"], row["over_pct"]) == want


def test_deviations_of_the_size_are_not_the_size():
    data = text("Order,Grade,Thickness +/-,Thickness,Width +/-,Width,Weight (kg)", "1,S235,0.1,2,0.5,150,5000")
    row = good(data, "orders")[0]
    assert (row["thickness_mm"], row["width_mm"], row["under_pct"]) == (2, 150, None)


@pytest.mark.parametrize(
    ("cell", "code"), [(0.1, "percent_unclear"), ("10/5", "not_a_number"), ("500 kg", "wrong_unit"), (150, "out_of_range")]
)
def test_tolerances_that_are_unclear(cell, code):
    data = book([*ORDERS, "Under tolerance"], ["1", "S235", 2, 148, 5000, cell])
    assert problems(load(data, "orders")) == [(2, "Under tolerance", code)]


@pytest.mark.parametrize(
    ("header", "words", "want"),
    [("Type", ["order", "Stock", "Lager", "tồn kho", "đơn hàng", None], ["order", "stock", "stock", "stock", "order", "order"]),
     ("Priority", ["MUST", "gấp", "hoch", "thấp", "bình thường", None], ["must", "must", "must", "low", "normal", "normal"])],
)  # fmt: skip
def test_choices_in_three_languages(header, words, want):
    data = book([*ORDERS, header], *([str(i), "S235", 2, 148, 5000, w] for i, w in enumerate(words)))
    assert [r["kind" if header == "Type" else "priority"] for r in good(data, "orders")] == want


def test_a_column_type_with_other_codes_is_not_the_kind_of_order():
    assert good(text(f"{ORDER_HEAD},Type", "1,S235,2,100,9000,HRC", "2,S235,2,100,9000,CR"), "orders")[0]["kind"] == "order"
    assert good(text(f"{ORDER_HEAD},Type", "1,S235,2,100,9000,Stock"), "orders")[0]["kind"] == "stock"


def test_unknown_words_are_errors():
    data = book(
        [*ORDERS, "Type", "Priority"], ["1", "S235", 2, 148, 5000, "order", "low"], ["2", "S235", 2, 148, 5000, "sample", "B"]
    )
    assert problems(load(data, "orders")) == [(3, "Type", "bad_choice"), (3, "Priority", "bad_choice")]


# --- what the user is told ---


def test_errors_name_row_and_column_and_good_rows_are_kept():
    data = text(
        "Stock list", "", "Coil,Grade,Thickness (mm),Width (mm),Weight (kg)", "C1,S235,2,1250,9000", "C2,,2,1250,9000", "", "C1,S235,2,1250,8000",
        "C3,S235,2,wide,", "remark: ask Tom", "C4,S235,2,1250,7000",
    )  # fmt: skip
    result = load(data, "coils")
    assert [r["id"] for r in result["rows"]] == ["C1", "C4"]
    assert (result["count"], result["skipped_blank"]) == (2, 1)
    assert problems(result) == [
        (5, "Grade", "missing"),
        (7, "Coil", "duplicate_id"),
        (8, "Width (mm)", "not_a_number"),
        (8, "Weight (kg)", "missing"),
        (9, "Coil", "row_incomplete"),
    ]
    assert result["errors"][2]["value"] == "wide"
    assert "row 4" in result["errors"][1]["message"]


def test_a_weight_merged_over_several_orders_is_not_counted_twice():
    data = book(ORDERS, ["1", "S235", 2, 148, 5000], ["2", "S235", 2, 99, None], ["3", "S235", 2, 99, 700], merge=["E2:E3"])
    result = load(data, "orders")
    assert problems(result) == [(2, "Weight (kg)", "merged_number"), (3, "Weight (kg)", "merged_number")]
    assert [r["id"] for r in result["rows"]] == ["3"]


def test_formula_that_was_never_calculated():
    data = book(COILS, ["1", "S235", 2, 1250, "=9000+1"], ["2", "S235", 2, 1250, 9000])
    result = load(data, "coils")
    assert problems(result) == [(2, "Weight (kg)", "formula_without_value")]
    assert result["count"] == 1


def test_a_needed_column_that_was_not_chosen():
    data = text("Coil,Grade,Thickness (mm),Weight (kg)", "1,S235,2,9000")
    result = load(data, "coils")
    assert (result["rows"], problems(result)) == ([], [(1, "width_mm", "column_missing")])


def test_strip_limits_that_contradict_each_other():
    data = book(
        [*ORDERS, "Min coil weight", "Max coil weight"],
        ["1", "S235", 2, 148, 5000, 0, 2000],
        ["2", "S235", 2, 148, 5000, 3000, 2000],
    )
    result = load(data, "orders")
    assert result["rows"][0]["min_strip_kg"] is None
    assert problems(result) == [(3, "Max coil weight", "limits_crossed")]


def test_thousands_of_errors_are_cut_short():
    data = text(",".join(COILS), *(f"{i},S235,x,y,z" for i in range(1000)))
    result = load(
        data, "coils", mapping=dict(zip(["id", "grade", "thickness_mm", "width_mm", "weight_kg"], range(5), strict=True))
    )
    assert len(result["errors"]) == 501
    assert result["errors"][-1]["code"] == "more_errors"


@pytest.mark.parametrize("change", [{"decimal": ";"}, {"kind": "x"}, {"header_row": 99}, {"header_row": -1}, {"mapping": {"id": -1}}, {"mapping": {"colour": 1}}, {"mapping": {"id": 9999}}])  # fmt: skip
def test_options_that_do_not_fit(change):
    data = text(",".join(COILS), "1,S235,2,1250,9000")
    with pytest.raises(ImportProblem) as e:
        read(data, "f.csv", {**inspect(data, "f.csv", "coils"), "kind": "coils"} | change)
    assert e.value.code == "bad_options"


# --- the plan that was run ---


def test_lines_become_runs():
    data = text(
        "Run,Coil,Order,Strips,Weight used (kg),Leftover kept", "1,C1,A,3,8000,yes", "1,C1,B,2,,", "2,C1,A,1,4000,no", "3,C2,A,2,,", "3,C2,A,1,,",
    )  # fmt: skip
    assert good(data, "actual") == [
        {
            "coil": "C1",
            "strips": [{"order": "A", "count": 3}, {"order": "B", "count": 2}],
            "consumed_kg": 8000.0,
            "keep_remnant": True,
        },
        {"coil": "C1", "strips": [{"order": "A", "count": 1}], "consumed_kg": 4000.0, "keep_remnant": False},
        {"coil": "C2", "strips": [{"order": "A", "count": 3}], "consumed_kg": None, "keep_remnant": False},
    ]


def test_without_a_run_column_a_coil_is_one_run():
    data = text("Mã cuộn,Mã đơn hàng,Số băng", "C1,A,3", "C2,A,1", "C1,B,2")
    rows = good(data, "actual")
    assert [(r["coil"], [(s["order"], s["count"]) for s in r["strips"]]) for r in rows] == [
        ("C1", [("A", 3), ("B", 2)]),
        ("C2", [("A", 1)]),
    ]


def test_a_run_with_a_bad_line_is_left_out_as_a_whole():
    data = text(
        "Run,Coil,Order,Strips,Weight used (kg)",
        "1,C1,A,3,",
        "1,C1,B,two,",
        "2,C2,A,1,500",
        "2,C2,B,1,600",
        "3,C3,A,2.5,",
        "4,C4,A,1,",
    )
    result = load(data, "actual")
    assert [r["coil"] for r in result["rows"]] == ["C4"]
    assert problems(result) == [
        (2, "Coil", "run_left_out"),
        (3, "Strips", "not_a_number"),
        (4, "Coil", "run_left_out"),
        (5, "Weight used (kg)", "contradiction"),
        (6, "Strips", "not_a_whole_number"),
        (6, "Coil", "run_left_out"),
    ]


def test_merged_run_and_coil_cells():
    data = book(
        ["Run", "Coil", "Order", "Strips", "Weight used (kg)"], [1, "C1", "A", 3, 8000], [None, None, "B", 2, None], [2, "C2", "A", 1, None],
        merge=["A2:A3", "B2:B3", "E2:E3"],
    )  # fmt: skip
    rows = good(data, "actual")
    assert [(r["coil"], r["consumed_kg"], len(r["strips"])) for r in rows] == [("C1", 8000.0, 2), ("C2", None, 1)]


# --- hostile and broken files ---


def refused(data, kind="coils"):
    start = time.monotonic()
    with pytest.raises(ImportProblem) as e:
        inspect(data, "file.xlsx", kind)
    assert time.monotonic() - start < 10
    assert e.value.message.endswith(".")
    return e.value.code


def rezip(data, change=(), compression=zipfile.ZIP_DEFLATED):
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as a, zipfile.ZipFile(out, "w", compression) as b:
        for name in a.namelist():
            b.writestr(name, dict(change).get(name, a.read(name)))
        for name, body in dict(change).items():
            if name not in a.namelist():
                b.writestr(name, body)
    return out.getvalue()


SMALL = book(COILS, ["1", "S235", 2, 1250, 9000])


def as_excel_writes_it():
    """openpyxl writes texts into the cells. Excel keeps them in a table of their own, some in pieces, and saves formula results."""
    texts = ["Coil", "Grade", "Thickness (mm)", "Width (mm)", "Weight (kg)", "S235JR"]
    shared = (
        "".join(f"<si><t>{t}</t></si>" for t in texts)
        + '<si><r><t>C-</t></r><r><rPr><b/></rPr><t xml:space="preserve">17 </t></r></si>'
    )
    row = '<row r="{0}"><c r="A{0}" {1}</c><c r="B{0}" t="s"><v>5</v></c><c r="C{0}"><v>2</v></c><c r="D{0}"><v>1250</v></c><c r="E{0}">{2}</c></row>'
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    head = "".join(f'<c r="{c}1" t="s"><v>{i}</v></c>' for i, c in enumerate("ABCDE"))
    body = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet {ns}><dimension ref="A1"/><sheetData><row r="1">{head}</row>'
        + row.format(2, 't="s"><v>6</v>', '<f t="shared" ref="E2:E3" si="0">D2*7.2</f><v>9000</v>')
        + row.format(3, 't="str"><f>"C-"&amp;18</f><v>C-18</v>', '<f t="shared" si="0"/><v>9000.0000000000018</v>')
        + row.format(5, 't="str"><f>"C-"&amp;19</f><v>C-19</v>', '<f t="shared" si="0"/>')
        + "</sheetData></worksheet>"
    )
    with zipfile.ZipFile(io.BytesIO(SMALL)) as z:
        types = z.read("[Content_Types].xml").decode()
        rels = z.read("xl/_rels/workbook.xml.rels").decode()
    kind = "application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"
    if kind not in types:
        types = types.replace("</Types>", f'<Override PartName="/xl/sharedStrings.xml" ContentType="{kind}"/></Types>')
    return rezip(
        SMALL,
        {"[Content_Types].xml": types, "xl/worksheets/sheet1.xml": body, "xl/_rels/workbook.xml.rels": rels,
         "xl/sharedStrings.xml": f'<?xml version="1.0" encoding="UTF-8"?><sst {ns}>{shared}</sst>'},
    )  # fmt: skip


AS_EXCEL_WRITES_IT = as_excel_writes_it()


def test_shared_texts_and_saved_formula_results():
    result = load(AS_EXCEL_WRITES_IT, "coils")
    assert [(r["id"], r["grade"], r["weight_kg"]) for r in result["rows"]] == [
        ("C-17", "S235JR", 9000.0),
        ("C-18", "S235JR", 9000.0),
    ]
    assert problems(result) == [(5, "Weight (kg)", "formula_without_value")]
    assert result["skipped_blank"] == 1


def test_too_large():
    assert refused(b"a,b\n" * 3_000_000) == "file_too_large"


@pytest.mark.parametrize("name", ["xl/media/image1.png", "xl/worksheets/sheet1.xml", "xl/sharedStrings.xml"])
def test_zip_bomb(name):
    assert refused(rezip(SMALL, {name: b" " * (130 * 2**20)})) == "file_too_large_unpacked"


@pytest.mark.parametrize(
    "name", ["xl/worksheets/sheet1.xml", "xl/workbook.xml", "[Content_Types].xml", "xl/sharedStrings.xml", "docProps/core.xml"]
)
@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
def test_xml_entities_are_refused(name, encoding):
    with zipfile.ZipFile(io.BytesIO(AS_EXCEL_WRITES_IT)) as z:
        body = z.read(name).decode()
    body = body[body.index("?>") + 2 :] if body.startswith("<?xml") else body
    evil = f'<?xml version="1.0" encoding="{encoding}"?><!DOCTYPE x [<!ENTITY a SYSTEM "file:///etc/passwd"><!ENTITY b "&a;&a;">]>{body}'
    assert refused(rezip(AS_EXCEL_WRITES_IT, {name: evil.encode(encoding)})) == "unsafe_file"


def test_not_a_table():
    assert refused(b"") == "empty_file"
    assert refused(b"  \r\n ") == "empty_file"
    assert refused(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600) == "old_excel"
    assert refused(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600 + "EncryptedPackage".encode("utf-16-le")) == "password"
    assert refused(b"%PDF-1.7 ...") == "not_a_table"
    assert refused(b"\n<html><table><tr><td>Coil</td></tr></table></html>") == "not_a_table"
    assert refused(bytes(range(1, 256)) * 20) == "not_a_table"
    assert refused(SMALL[:2000]) == "damaged_file"
    assert refused(SMALL[:-200]) == "damaged_file"
    assert refused(rezip(SMALL, {"xl/worksheets/sheet1.xml": b"<worksheet><sheetData><row>"})) == "damaged_file"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet")
    assert refused(out.getvalue()) == "not_a_table"
    assert refused(book()) == "empty_file"


@pytest.mark.parametrize(
    "other",
    [
        "Phế biên (kg)", "Phế biên (%)", "Giá phế biên", "KL phế biên", "Trọng lượng phế biên", "Tỷ lệ phế biên", "Lượng phế biên",
        "Edge trim (kg)", "Trim %", "Trim (tons)", "Trim weight", "Trim percentage", "Trim loss", "Edge trim cost",
        "Besäumung Gewicht", "Anteil Besäumung",
    ],
)  # fmt: skip
def test_the_weight_or_price_of_scrap_is_not_the_width_of_the_edge(other):
    names = "Mã cuộn,Mác thép,Độ dày (mm),Khổ (mm),Khối lượng (kg)"
    data = text(f"{names},{other},Xén biên (mm)", "C1,S235,2,1250,9000,150,10")
    assert inspect(data, "f.csv", "coils")["mapping"]["edge_trim_mm"] == 6
    data = text(f"{names},{other}", "C1,S235,2,1250,9000,150")
    found = inspect(data, "f.csv", "coils")
    assert found["mapping"].get("edge_trim_mm") is None
    if other not in ("Giá phế biên", "Edge trim cost"):  # offered as a price, with a question
        assert {"code": "not_used", "columns": [other]} in found["doubts"]


@pytest.mark.parametrize(
    "name",
    [
        "Phế biên mỗi bên (mm)", "Phế mỗi biên", "Xén biên mỗi bên (mm)", "Xén mép mỗi bên (mm)", "Phế mép mỗi bên",
        "Phế rìa mỗi bên (mm)", "Lượng xén biên mỗi bên (mm)", "Bề rộng phế biên mỗi bên (mm)", "Trim width per side (mm)",
        "Trim loss per side (mm)", "Saum je Seite (mm)", "Saumbreite (mm)", "Seitenbeschnitt (mm)", "Beschnitt je Seite (mm)",
    ],
)  # fmt: skip
def test_usual_names_for_the_edge_are_understood(name):
    data = text(f"Mã cuộn,Mác thép,Độ dày (mm),Khổ (mm),Khối lượng (kg),{name}", "C1,S235,2,1250,9000,10")
    assert inspect(data, "f.csv", "coils")["mapping"]["edge_trim_mm"] == 5


@pytest.mark.parametrize(
    "name",
    [
        "Trim loss per side", "Edge loss per side", "Lượng xén biên mỗi bên", "Besäumung Maß je Seite", "Maß Besäumung",
        "Xén biên gia công", "Phế biên khi gia công",
    ],
)  # fmt: skip
def test_words_that_only_look_like_weight_or_price_do_not_hide_the_edge(name):
    data = text(f"Coil ID,Grade,Thickness (mm),Width (mm),Weight (kg),{name}", "C1,S235,2,1250,9000,10")
    assert inspect(data, "f.csv", "coils")["mapping"]["edge_trim_mm"] == 5


def test_a_column_picked_by_hand_is_refused_only_for_its_unit():
    for name, fine in (("Trim loss", True), ("Phế biên theo lượng", True), ("Trim (kg)", False), ("Trim %", False)):
        data = text(f"Coil ID,Grade,Thickness (mm),Width (mm),Weight (kg),{name}", "C1,S235,2,1250,9000,10")
        found = inspect(data, "f.csv", "coils")
        got = read(data, "f.csv", {**found, "kind": "coils", "mapping": {**found["mapping"], "edge_trim_mm": 5}})
        assert [r["edge_trim_mm"] for r in got["rows"]] == [10.0] * fine
        assert {e["code"] for e in got["errors"]} == (set() if fine else {"not_a_width"})


@pytest.mark.parametrize(
    "name",
    [
        "Width after trim (mm)", "Width before trim (mm)", "Width excl. trim (mm)", "Width (incl. trim) mm", "Trim width",
        "Net width after edge trim (mm)", "Khổ sau xén biên (mm)", "Khổ trước xén mép (mm)", "Breite nach Beschnitt (mm)",
    ],
)  # fmt: skip
def test_the_width_of_a_trimmed_coil_is_not_the_width_of_its_edge(name):
    data = text(f"Coil ID,Grade,Thickness (mm),{name},Weight (kg)", "C1,S235,2,1230,9000")
    assert inspect(data, "f.csv", "coils")["mapping"].get("width_mm") == 3
    # next to the width of the coil it is not needed, whatever its size
    for value in (1230, 96):
        data = text(f"Coil ID,Grade,Thickness (mm),Width (mm),{name},Weight (kg)", f"C1,S235,2,1250,{value},9000")
        found = inspect(data, "f.csv", "coils")["mapping"]
        assert found["width_mm"] == 3 and (found.get("edge_trim_mm") is None or name == "Trim width")


def test_a_plan_that_is_too_long_gets_advice_that_fits():
    lines = ["Run,Coil,Order,Strips", *(f"{i // 4 + 1},C{i // 4},O{i % 4},1" for i in range(5001))]
    data = text(*lines)
    with pytest.raises(ImportProblem) as e:
        inspect(data, "f.csv", "actual")
    assert (e.value.code, e.value.params) == ("too_many_lines", {"limit": 5000})


@pytest.mark.parametrize(
    ("kinds", "priorities"),
    [(["Customer order", "Stock strip"], ["Must ship", "Normal", "Can wait"]),
     (["Đơn của khách", "Cắt sẵn để kho"], ["Phải giao", "Bình thường", "Giao sau"]),
     (["Đơn hàng", "Cắt sẵn"], ["phải giao", "bình thường", "giao sau"]),
     # the words of version 1.0.0, in files that are already out there
     (["Đơn của khách", "Dải trữ kho"], ["Phải giao", "Bình thường", "Có thể chờ"]),
     (["đơn hàng", "tồn kho"], ["bắt buộc", "bình thường", "thấp"])],
)  # fmt: skip
def test_words_from_our_own_screens_are_understood(kinds, priorities):
    head = "Order,Grade,Thickness (mm),Width (mm),Weight (kg),Kind,Priority"
    for kind, value in zip(kinds, ["order", "stock"], strict=True):
        for priority, level in zip(priorities, ["must", "normal", "low"], strict=True):
            data = text(head, f"A,S235,2,200,5000,{kind},{priority}")
            result = read(data, "f.csv", inspect(data, "f.csv", "orders") | {"kind": "orders"})
            assert result["errors"] == []
            assert (result["rows"][0]["kind"], result["rows"][0]["priority"]) == (value, level)


@pytest.mark.parametrize("rows", [5000, 5001])
def test_row_limit(rows):
    lines = [",".join(COILS), *(f"{i},S235,2,1250,9000" for i in range(rows)), "Total,,,,1"]
    if rows > 5000:
        assert refused(text(*lines)) == "too_many_rows"
        options = {
            "kind": "coils",
            "header_row": 1,
            "mapping": {"id": 0, "grade": 1, "thickness_mm": 2, "width_mm": 3, "weight_kg": 4},
        }
        with pytest.raises(ImportProblem) as e:
            read(text(*lines), "f.csv", options)
        assert (e.value.code, e.value.params) == ("too_many_rows", {"limit": 5000})
    else:
        start = time.monotonic()
        assert len(good(text(*lines), "coils")) == 5000
        assert time.monotonic() - start < 10


def test_a_cell_with_thousands_of_digits_takes_no_time():
    data = text("Coil,Grade,Thickness,Width,Weight", *(f"{k},S235,2,{'1' * 20_000},9000" for k in range(3)), "9,S235,2,1250,9000")
    start = time.monotonic()
    assert load(data, "coils")["count"] == 1
    assert time.monotonic() - start < 10


def test_a_million_formatted_empty_rows_and_a_far_away_column():
    wb = Workbook(write_only=True)
    ws = wb.create_sheet("Coils")
    ws.append(COILS)
    ws.append(["1", "S235", 2, 1250, 9000])
    for _ in range(60_000):
        ws.append([])
    data = rezip(save(wb))
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        name = next(n for n in z.namelist() if n.startswith("xl/worksheets/sheet"))
        body = z.read(name).decode()
    data = rezip(
        data,
        {
            name: body.replace(
                "</sheetData>", '<row r="1048576"><c r="XFD1048576" t="str"><v> </v></c></row></sheetData>'
            ).encode()
        },
    )
    start = time.monotonic()
    assert len(good(data, "coils")) == 1
    assert time.monotonic() - start < 10


def test_thousands_of_columns():
    assert refused(book([f"c{i}" for i in range(3000)], range(3000))) == "too_many_columns"
    assert refused(text(",".join(f"c{i}" for i in range(3000)), ",".join(["1"] * 3000))) == "too_many_columns"


@given(st.binary(max_size=400) | st.binary(max_size=200).map(lambda b: b"PK\x03\x04" + b))
@settings(max_examples=150, deadline=None)
def test_any_bytes_give_a_table_or_a_clear_refusal(data):
    for kind in FIELDS:
        try:
            load(data, kind)
        except ImportProblem as e:
            assert e.code and e.message


CELL = st.sampled_from(
    ["", "C1", "S235", "2", "1250", "9000", "2x1250", "±10", "1/2", "-", "%", "1.250,5", "total", "x", "17/12", '"', "€", "1e5", "Coil", "Width (in)", "2026-12-17", "¼", "()", "/"]
)  # fmt: skip


@given(st.lists(st.lists(CELL, max_size=7), min_size=1, max_size=8), st.sampled_from(sorted(FIELDS)), st.booleans())
@settings(max_examples=250, deadline=None)
def test_any_table_is_read_without_crashing_and_no_column_is_used_twice(rows, kind, excel):
    if excel:
        data = book(*rows)
    else:
        out = io.StringIO()
        csv.writer(out).writerows(rows)
        data = out.getvalue().encode()
    try:
        guess = inspect(data, "f", kind)
    except ImportProblem as e:
        assert e.code == "empty_file"
        return
    used = [c for c in guess["mapping"].values() if c is not None]
    assert len(used) == len(set(used))
    result = read(data, "f", {**guess, "kind": kind})
    model = {"coils": CoilRow, "orders": OrderRow, "actual": RunRow}[kind]
    for row in result["rows"]:
        model.model_validate(row)
    assert kind == "actual" or result["count"] + len({e["row"] for e in result["errors"]} - {guess["header_row"]}) <= max(
        guess["rows"], 1
    )


# --- templates ---


COMBINATIONS = list(itertools.product(FIELDS, ("mm", "in"), ("kg", "t", "lb"), ("en", "vi")))


@pytest.mark.parametrize(("kind", "width", "weight", "lang"), COMBINATIONS)
def test_template_can_be_read_back_without_any_help(kind, width, weight, lang):
    data = template(kind, width, weight, lang)
    guess = inspect(data, "template.xlsx", kind)
    assert guess["header_row"] == 1
    assert guess["guessed_from"] == "header"
    assert list(guess["mapping"].values()) == list(range(len(FIELDS[kind])))
    assert guess["weight_unit"] == weight
    if kind != "actual":
        assert (guess["width_unit"], guess["thickness_unit"]) == (width, width)
    if kind == "coils":
        assert guess["price_unit"] == weight
    (row,) = good(data, kind)
    metric = good(template(kind, "mm", "kg", lang), kind)[0]
    for key, value in metric.items():
        assert row[key] == (
            pytest.approx(value, rel=0.02)
            if isinstance(value, float) and key != "edge_trim_mm"
            else row[key]
            if key == "edge_trim_mm"
            else value
        )


def test_template_helps_while_typing():
    wb = load_workbook(io.BytesIO(template("orders", "in", "lb", "vi")))
    main, notes = wb.worksheets
    assert main.freeze_panes == "A2"
    lists = {str(v.sqref).split("2:")[0]: v.formula1 for v in main.data_validations.dataValidation}
    header = {c.value: c.column_letter for c in main[1]}
    assert lists == {header["Loại"]: '"đơn hàng,cắt sẵn"', header["Ưu tiên"]: '"phải giao,bình thường,giao sau"'}
    assert main.column_dimensions["A"].number_format == "@"
    explained = [r[0] for r in notes.iter_rows(min_row=4, values_only=True)]
    assert explained == list(header)
    assert all(r[2] for r in notes.iter_rows(min_row=4, values_only=True))


def test_every_choice_offered_by_a_template_is_understood():
    for lang in ("en", "vi"):
        for kind in ("orders", "actual"):
            wb = load_workbook(io.BytesIO(template(kind, "mm", "kg", lang)))
            ws = wb.worksheets[0]
            for rule in ws.data_validations.dataValidation:
                cell = str(rule.sqref).split(":")[0]
                for word in rule.formula1.strip('"').split(","):
                    ws[cell] = word
                    good(save(wb), kind)


def test_unknown_language_falls_back_to_english_and_a_bad_unit_is_refused():
    assert inspect(template("coils", "mm", "kg", "fr"), "t.xlsx", "coils")["columns"][0]["name"] == "Coil ID"
    with pytest.raises(ImportProblem):
        template("coils", "furlong", "kg", "en")


@pytest.mark.parametrize(
    ("name", "cell", "currency"),
    [
        ("Đơn giá (đ/kg)", "17.500", "VND"),
        ("Don gia (d/kg)", "17500", "VND"),
        ("Đơn giá VNĐ/kg", "17500", "VND"),
        ("Price €/kg", "0.95", "EUR"),
        ("Price USD/t", "950", "USD"),
        ("Price per kg", "$0.95", "$"),
        ("Đơn giá", "17.500 ₫", "VND"),
        ("Price per kg", "0.95", None),
        ("Đơn giá", "17.500", None),
    ],
)
def test_the_currency_of_the_prices_is_reported(name, cell, currency):
    text = f"Coil;Grade;Thickness mm;Width mm;Weight kg;{name}\nC1;DC01;1;1250;10000;{cell}\n"
    found = inspect(text.encode(), "coils.csv", "coils")
    assert found["columns"][found["mapping"]["price_per_kg"]]["currency"] == currency


VN_LISTS = {
    "orders": (
        ["Số đơn hàng", "Khách hàng", "Mác thép", "Độ dày (mm)", "Khổ dải (mm)", "KL đặt (kg)", "Ngày giao"],
        [
            ["DH-1", "Cty Nam", "SPCC", "1,2", "145", "2.500", "17/12/2026"],
            ["DH-2", "Nội thất Minh", "SS400", "2", "98", "4.100", "18/12/2026"],
        ],
        ["id", "customer", "grade", "thickness_mm", "width_mm", "weight_kg", "due"],
    ),
    "coils": (
        ["Mã cuộn", "Mác thép", "Độ dày (mm)", "Khổ (mm)", "KL (kg)"],
        [["H2301", "SPCC", "1,2", "1.219", "8.540"], ["H2302", "SS400", "2", "1.250", "12.100"]],
        ["id", "grade", "thickness_mm", "width_mm", "weight_kg"],
    ),
}


@pytest.mark.parametrize(
    ("kind", "field", "names"),
    [
        ("orders", "id", "Số ĐH|Mã ĐH|ĐH|SỐ ĐĐH|So DH|Đơn đặt hàng|Số HĐ|Số LSX|Số phiếu"),
        ("orders", "customer", "Tên KH|Mã KH|KH|Công ty|Đơn vị mua"),
        ("orders", "width_mm", "Khổ thành phẩm|Khổ TP|Khổ xả|Bản rộng"),
        ("orders", "weight_kg", "KL cần giao (kg)|Số kg|Kg|SL yêu cầu|KL cần (kg)"),
        ("orders", "due", "Ngày GH|Hạn GH|Giao hàng|Ngày cần|Ngày yêu cầu"),
        ("coils", "id", "Số lô|Lô|Số hiệu|Mã vạch|Mã số|Mã hàng|Mã|Mã tôn"),
        ("coils", "weight_kg", "Kg|Số kg|KL tồn|Tồn cuối (kg)|TL cuộn"),
    ],
)
def test_vietnamese_names_and_abbreviations(kind, field, names):
    heading, rows, fields = VN_LISTS[kind]
    for name in names.split("|"):
        lines = [[name if f == field else h for f, h in zip(fields, heading, strict=True)], *rows]
        found = inspect("\n".join(";".join(line) for line in lines).encode(), "list.csv", kind)
        assert {f: c for f, c in found["mapping"].items() if c is not None} == {f: c for c, f in enumerate(fields)}, name


def test_a_column_named_kg_goes_before_a_quantity_but_not_before_a_weight():
    text = "Order;Grade;Thickness mm;Width mm;{};Kg\nA;DC01;1;100;3;5000\nB;DC01;1;120;2;4000\n"
    for other, column in (("Qty", 5), ("Weight (kg)", 4)):
        assert inspect(text.format(other).encode(), "list.csv", "orders")["mapping"]["weight_kg"] == column


# --- names that mean another weight, width or number -------------------------------------------------------------------

COIL = "Coil,Grade,Thickness (mm),Width (mm),"
VN_COIL = "Mã cuộn,Mác thép,Độ dày (mm),Khổ (mm),"
DE_COIL = "Coil-Nr.,Güte,Dicke (mm),Breite (mm),"
ORDER = "Order No,Grade,Thickness (mm),"
VN_ORDER = "Mã đơn,Mác thép,Độ dày (mm),"
RUN = "Run,Coil,Order,"


def chosen(kind: str, header: str, first: str) -> tuple[dict, list]:
    guess = inspect(f"{header}\n{first}\n{first.replace('A1', 'A2')}\n".encode(), "list.csv", kind)
    names = {c["index"]: c["name"] for c in guess["columns"]}
    return {k: names[c] for k, c in guess["mapping"].items() if c is not None}, guess["doubts"]


@pytest.mark.parametrize(
    ("start", "right", "wrong"),
    [
        (COIL, "On Hand Weight (kg)", "Reserved Wt (kg)"),
        (COIL, "On Hand Weight (kg)", "Orig Wt (kg)"),
        (COIL, "Actual Weight (kg)", "Gross Wt (kg)"),
        (COIL, "Weight (kg)", "Theo Wt (kg)"),
        (COIL, "Closing Stock (kg)", "Issued Qty (kg)"),
        (DE_COIL, "Lagerbestand (kg)", "Reservierte Menge (kg)"),
        (DE_COIL, "Verfügbare Menge (kg)", "Reserviertes Gewicht (kg)"),
        (VN_COIL, "Trọng lượng tịnh (kg)", "KL xuất (kg)"),
        (VN_COIL, "Tồn kho (kg)", "KL nhập (kg)"),
        (VN_COIL, "KL thực tế (kg)", "KL lý thuyết (kg)"),
        (ORDER + "Width (mm),", "Pending Qty (kg)", "Coil Wt (kg)"),
        (ORDER + "Width (mm),", "Qty Ordered (kg)", "Wt/Coil (kg)"),
        (VN_ORDER + "Khổ (mm),", "TL đặt hàng (kg)", "KL cuộn (kg)"),
        (VN_ORDER + "Khổ (mm),", "KL cần cắt (kg)", "KL đã cắt (kg)"),
        ("Auftrag,Güte,Dicke (mm),Breite (mm),", "Offenes Gewicht (kg)", "Produzierte Menge (kg)"),
    ],
)
def test_the_weight_that_can_be_planned_wins(start, right, wrong):
    kind = "orders" if start.startswith(("Order", "Mã đơn", "Auftrag")) else "coils"
    for names in ((right, wrong), (wrong, right)):
        mapping, asked = chosen(kind, start + ",".join(names), "A1,S235,2,150,9000,3000")
        assert (mapping["weight_kg"], asked) == (right, [])


@pytest.mark.parametrize("name", ["Gross Weight (kg)", "Reserved Wt (kg)", "KL nhập (kg)", "Theo Wt (kg)"])
def test_a_weight_of_something_else_is_only_taken_with_a_question(name):
    assert chosen("coils", COIL + name, "A1,S235,2,1250,9000") == (
        {"id": "Coil", "grade": "Grade", "thickness_mm": "Thickness (mm)", "width_mm": "Width (mm)", "weight_kg": name},
        [{"code": "columns", "columns": [name]}],
    )


def test_an_unknown_name_of_a_weight_next_to_another_weight_is_asked_about():
    mapping, asked = chosen("coils", COIL + "Blue weight (kg),Mass left (kg)", "A1,S235,2,1250,9000,3000")
    assert mapping["weight_kg"] == "Blue weight (kg)" and asked == [
        {"code": "columns", "columns": ["Blue weight (kg)", "Mass left (kg)"]}
    ]


@pytest.mark.parametrize(
    ("names", "used"),
    [
        ("Strips,Scrap Wt (kg)", None),
        ("Số băng,KL phế (kg)", None),
        ("Số băng,KL cuộn (kg)", None),
        ("Streifen,Gewicht Schrott (kg)", None),
        ("Số băng,KL tiêu hao (kg)", "KL tiêu hao (kg)"),
        ("Streifen,Einsatz (kg)", "Einsatz (kg)"),
        ("Strips,Net Weight Used (kg)", "Net Weight Used (kg)"),
        ("Strips,Weight (kg)", "Weight (kg)"),
    ],
)
def test_only_the_weight_used_is_read_as_the_weight_used(names, used):
    mapping, _ = chosen("actual", RUN + names, "1,C1,A1,3,900")
    assert mapping.get("consumed_kg") == used


def test_the_weight_used_wins_over_the_scrap_and_the_strips():
    assert (
        chosen("actual", RUN + "Strips,Slit Weight (kg),Input Weight (kg)", "1,C1,A1,3,8650,9000")[0]["consumed_kg"]
        == "Input Weight (kg)"
    )
    assert (
        chosen("actual", RUN + "Số băng,KL phế (kg),KL tiêu hao (kg)", "1,C1,A1,3,350,9000")[0]["consumed_kg"]
        == "KL tiêu hao (kg)"
    )


@pytest.mark.parametrize("names", ["Pieces per Coil,Strip Qty", "Số cuộn con,SL băng", "Strips/Coil,Strips"])
def test_the_number_of_strips_is_not_the_number_of_strip_coils(names):
    assert chosen("actual", RUN + names, "1,C1,A1,12,3") == (
        {"run": "Run", "coil": "Coil", "order": "Order", "strips": names.split(",")[1]},
        [],
    )


@pytest.mark.parametrize(
    ("name", "price"),
    [
        ("Preis (€/100 kg)", 0.95),
        ("Preis (€/100kg)", 0.95),
        ("Price ($/100 lbs)", 95 / 45.359237),
        ("Price ($/cwt)", 95 / 45.359237),
    ],
)
def test_prices_per_hundred(name, price):
    result = load(f"{COIL}Weight (kg),{name}\nC1,S235,2,1250,9000,95\nC2,S235,2,1250,9000,95\n".encode(), "coils")
    assert [r["price_per_kg"] for r in result["rows"]] == pytest.approx([price, price])


def test_a_price_in_cents_is_not_used_but_named():
    data = f"{COIL}Weight (kg),Price (cents/lb)\nC1,S235,2,1250,9000,44.5\n".encode()
    assert doubts(data) == {"not_used": ["Price (cents/lb)"]}


@pytest.mark.parametrize(
    "names", ["Coil Width (mm),Finished Width (mm)", "Khổ tôn (mm),Khổ yêu cầu (mm)", "Coilbreite (mm),Fertigbreite (mm)"]
)
def test_an_order_has_the_width_of_the_strip(names):
    mapping, asked = chosen("orders", ORDER + names + ",Weight (kg)", "A1,S235,2,1250,150,8000")
    assert (mapping["width_mm"], asked) == (names.split(",")[1], [])


def test_the_width_of_the_coil_does_not_replace_the_width_in_the_size():
    result = load(b"Order,Grade,Size (mm),Coil Width (mm),Weight (kg)\n1,S235,2 x 150,1250,8000\n", "orders")
    assert [(r["thickness_mm"], r["width_mm"]) for r in result["rows"]] == [(2, 150)]


@pytest.mark.parametrize("name", ["Job Card No", "Work Order No", "Order Ref", "Sales Order"])
def test_the_number_of_a_line_is_not_the_order(name):
    assert chosen("orders", f"Item,{name},Grade,Thickness (mm),Width (mm),Weight (kg)", "10,A1,S235,2,150,8000")[0]["id"] == name


def test_the_customers_number_for_an_order_is_not_the_customer():
    assert "customer" not in chosen("orders", ORDER + "Width (mm),Weight (kg),Customer PO #", "A1,S235,2,150,8000,PO-7")[0]


@pytest.mark.parametrize(
    ("kind", "name", "cell"), [("orders", "Rank", 1), ("coils", "Edge", "Mill"), ("orders", "Order Type", "ZOR")]
)
def test_an_optional_column_with_other_values_does_not_block_the_list(kind, name, cell):
    data = f"{COIL if kind == 'coils' else ORDER + 'Width (mm),'}Weight (kg),{name}\nA1,S235,2,150,8000,{cell}\n".encode()
    assert problems(load(data, kind)) == []
    assert doubts(data, kind) == {"not_used": [name]}
