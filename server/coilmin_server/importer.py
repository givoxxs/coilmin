"""Reads the coil, order and plan lists people really have: Excel and CSV files with title rows, odd units and numbers as text.

`inspect` guesses which column is what and in which units. `read` then uses exactly the options it is given. Whatever cannot be
read for certain becomes an error with its row and column; nothing is replaced by a default.
"""

from __future__ import annotations

import csv
import io
import re
import unicodedata
import zipfile
import zlib
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from itertools import islice
from typing import Any, Literal, NamedTuple
from xml.parsers import expat

from coilmin.domain import CoilRow, OrderRow, RunRow
from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter, range_boundaries
from openpyxl.utils.datetime import WINDOWS_EPOCH, from_excel
from openpyxl.worksheet.datavalidation import DataValidation
from pydantic import BaseModel, ValidationError

from .config import MAX_ROWS, UPLOAD_MB

MAX_COLUMNS = 512
MAX_SHEETS = 50
MAX_PARTS = 5000  # files inside an .xlsx
MAX_UNZIPPED = 120 * 2**20
MAX_SHARED_STRINGS = 25 * 2**20  # openpyxl turns every one of them into an object before the first row is read
MAX_ERRORS = 500
PASSWORD = "The file is protected with a password. Open it in Excel and save it without one."
TITLE_ROWS = 40  # how far down the column names are looked for
END_GAP = 5000  # this many empty rows in a row are the end of the sheet; Excel likes to keep a million formatted ones
SAMPLE_ROWS = 200
SAMPLES = 5

LENGTH = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "mil": 0.0254}
WEIGHT = {"kg": 1.0, "g": 0.001, "t": 1000.0, "lb": 0.45359237, "cwt": 45.359237, "klb": 453.59237, "short ton": 907.18474,
          "100 kg": 100.0}  # fmt: skip


class ImportProblem(Exception):
    """The file as a whole cannot be used."""

    def __init__(self, code: str, message: str, **params: Any):
        super().__init__(message)
        self.code, self.message, self.params = code, message, params


class CellProblem(Exception):
    """One cell cannot be read. The message says what to write instead, `params` what a translation of it needs."""

    def __init__(self, code: str, message: str, **params: str | float):
        super().__init__(message)
        self.code, self.message, self.params = code, message, params


class ReadOptions(BaseModel):
    """What the user confirmed. Units that are left out are the ones used inside the program."""

    kind: Literal["coils", "orders", "actual"]
    sheet: str | None = None
    header_row: int  # 0: the file has no column names
    mapping: dict[str, int | None]
    width_unit: Literal["mm", "in"] = "mm"
    thickness_unit: Literal["mm", "in"] = "mm"
    weight_unit: Literal["kg", "t", "lb"] = "kg"
    price_unit: Literal["kg", "t", "lb", "cwt"] = "kg"
    decimal: Literal[".", ","] = "."
    date_order: Literal["ymd", "dmy", "mdy"] = "ymd"


# --- what the columns may be called -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Field:
    name: str
    reader: str  # method of `Reader` that understands the cells
    en: str  # column name in the template
    vi: str
    words: str  # names seen in real files: lower case, no accents, separated by "|", best first
    required: bool = False
    label: str = ""  # for messages

    @property
    def phrases(self) -> tuple[tuple[str, ...], ...]:
        return _phrases(self.words)


@lru_cache
def _phrases(words: str) -> tuple[tuple[str, ...], ...]:
    return tuple(tuple(w.split()) for w in words.split("|"))


COIL_ID = (
    "coil id|coil no|coil number|coil nr|coil|coil tag|tag|tag no|tag number|mother coil|master coil|parent coil|coil code|"
    "ma cuon|so cuon|ma so cuon|so hieu cuon|cuon so|cuon|ma cuon thep|ma cuon me|cuon me|ma coil|so coil|"
    "so hieu|so lo|ma lo|lo so|lo|ma vach|"
    "coilnr|coilnummer|coil nummer|ringnummer|ringnr|ring nr|ring|bundnummer|bund nr|mutterring|muttercoil|"
    "lot no|lot|lot number|batch|batch no|charge|chargennummer|serial|serial no|inventory id|stock no|id|no|nr|"
    "ma so|ma hang|ma"
)
ORDER_ID = (
    "order id|order no|order number|order nr|order|sales order|sales order no|so no|so number|so|work order|job|job no|"
    "order ref|order reference|work order no|work order number|job card|job card no|job card number|"
    "ma don hang|so don hang|ma don|so don|don hang|lenh cat|so lenh|ma lenh|lenh san xuat|lenh|hop dong|so hop dong|so po|"
    "so dh|ma dh|dh|don dat hang|so don dat hang|so ddh|ma ddh|ddh|ma hop dong|so hd|ma hd|so lsx|lsx|so phieu|ma phieu|"
    "auftragsnummer|auftragsnr|auftrags nr|auftrag nr|auftrag|bestellnummer|bestellnr|bestell nr|bestellung|"
    "po|po no|po number|purchase order|line item|item|item no|id|no|nr"
)
GRADE = (
    "grade|steel grade|material grade|alloy|quality|spec|mac thep|mac|ma thep|mac vat lieu|loai thep|chung loai|chung loai thep|"
    "gute|guete|stahlgute|stahlsorte|sorte|werkstoff|qualitat|qualitaet|legierung|material|vat lieu|tieu chuan|loai"
)
THICKNESS = (
    "thickness|thk|thick|gauge|ga|gage|do day|chieu day|be day|day|dicke|starke|staerke|banddicke|blechdicke|materialstarke|"
    "coil thickness|nominal thickness|nominal gauge|nom thickness|nom gauge|t"
)
SIZE = (
    "size|dimension|dimensions|dim|quy cach|kich thuoc|kich co|abmessung|abmessungen|gauge x width|thickness x width|"
    "do day x kho|dicke x breite"
)
WIDTH_STRIP = (
    "strip width|slit width|cut width|order width|width|finished width|kho bang|kho dai|kho cat|kho xa|kho thanh pham|kho tp|"
    "kho|be rong bang|be rong|"
    "chieu rong|do rong|rong|kho rong|kho yeu cau|spaltbreite|streifenbreite|fertigbreite|bandbreite|breite|w|b"
)
WIDTH_COIL = (
    "width|coil width|master width|mother width|kho cuon|kho|kho rong|be rong cuon|be rong|chieu rong|do rong|rong|"
    "kho sau xen|kho truoc xen|"
    "coilbreite|bandbreite|breite|w|b"
)
FINISH = (
    "finish|surface|surface finish|coating|coating weight|coat|gsm|be mat|lop ma|hoan thien|xu ly be mat|"
    "oberflache|oberflaeche|ausfuhrung|beschichtung|uberzug"
)

COIL_FIELDS = (
    Field("id", "identity", "Coil ID", "Mã cuộn", COIL_ID, True, "the coil id"),
    Field("grade", "name", "Grade", "Mác thép", GRADE, True, "the grade"),
    Field("thickness_mm", "thickness", "Thickness", "Độ dày", THICKNESS, True, "the thickness"),
    Field("width_mm", "width", "Width", "Khổ cuộn", WIDTH_COIL, True, "the width"),
    Field(
        "weight_kg", "weight", "Weight", "Khối lượng",
        "net weight|weight|coil weight|mass|qty|quantity|balance|stock weight|actual weight|scale weight|"
        "on hand|qty on hand|closing stock|stock|stock qty|"
        "khoi luong tinh|trong luong tinh|khoi luong|trong luong|khoi luong cuon|trong luong cuon|can nang|so luong|so kg|"
        "khoi luong thuc te|trong luong thuc te|khoi luong thuc can|ton|ton kho|ton cuoi|ton cuoi ky|ton hien tai|"
        "nettogewicht|gewicht netto|gewicht|coilgewicht|ringgewicht|istgewicht|masse|menge|bestand|lagerbestand|bestandsmenge|"
        "restgewicht|restmenge|conlai|open",
        True, "the weight",
    ),
    Field(
        "price_per_kg", "price", "Price per", "Đơn giá theo",
        "price|unit price|cost|unit cost|metal price|material price|purchase price|don gia|gia|gia mua|gia nhap|gia von|gia thep|"
        "preis|einkaufspreis|einstandspreis|materialpreis|kosten",
        label="the price",
    ),
    Field(
        "edge_trim_mm", "trim", "Edge trim per side", "Xén biên mỗi bên",
        "edge trim side|edge trim|trim side|trim|side trim|edge|edge scrap|phe bien moi ben|phe moi bien|"
        "xen bien moi ben|xen bien|cat bien|cat mep|xen mep|phe mep|phe ria|bien|besaumung|besaeumung|saumstreifen|randstreifen|"
        "randbeschnitt|saumung|saum|saumbreite|beschnitt|seitenbeschnitt|trim width side",
        label="the edge trim",
    ),
    Field("finish", "name", "Finish", "Bề mặt", FINISH, label="the finish"),
    Field(
        "location", "name", "Location", "Vị trí kho",
        "location|warehouse location|bin|bay|storage|warehouse|rack|yard|vi tri|vi tri kho|kho|kho hang|ke|bai|"
        "lagerort|lagerplatz|stellplatz|platz|lager",
        label="the location",
    ),
)  # fmt: skip

ORDER_FIELDS = (
    Field("id", "identity", "Order", "Mã đơn hàng", ORDER_ID, True, "the order id"),
    Field(
        "customer", "name", "Customer", "Khách hàng",
        "customer|customer name|client|buyer|sold to|ship to|account|khach hang|ten khach hang|khach|ten khach|kh|"
        "ten kh|ma kh|ma khach|ma khach hang|"
        "cong ty|ten cong ty|don vi mua|nguoi mua|"
        "kunde|kundenname|abnehmer",
        label="the customer",
    ),
    Field("grade", "name", "Grade", "Mác thép", GRADE, True, "the grade"),
    Field("thickness_mm", "thickness", "Thickness", "Độ dày", THICKNESS, True, "the thickness"),
    Field("width_mm", "width", "Strip width", "Khổ băng", WIDTH_STRIP, True, "the strip width"),
    Field(
        "weight_kg", "weight", "Weight", "Khối lượng",
        "order weight|ordered weight|weight|qty|quantity|order qty|order quantity|open qty|required weight|net weight|"
        "required qty|pending qty|qty ordered|weight ordered|balance to ship|"
        "khoi luong dat|trong luong dat|khoi luong dat hang|trong luong dat hang|khoi luong can cat|khoi luong yeu cau|"
        "khoi luong don hang|khoi luong chua giao|con phai giao|khoi luong|trong luong|so luong|so luong dat|so kg|can nang|"
        "khoi luong can giao|so luong can giao|"
        "auftragsmenge|bestellmenge|sollmenge|menge|gewicht|auftragsgewicht|balance|outstanding|restmenge|offen|conlai|open|"
        "remaining|pending|to ship|chua giao|can giao|phai giao|khach dat|ordered|"
        "conlai phai giao|conlai chua giao|conlai can giao",
        True, "the weight",
    ),
    Field(
        "under_pct", "under", "Under tolerance", "Dung sai thiếu",
        "under tolerance|under|tolerance under|tol under|under tol|tol -|tolerance -|minus tolerance|tolerance minus|- %|% -|"
        "dung sai thieu|dung sai am|dung sai duoi|dung sai -|untertoleranz|toleranz -|toleranz minus|minus toleranz|"
        "tolerance|tol|weight tolerance|qty tolerance|dung sai|toleranz|mengentoleranz|gewichtstoleranz|plusminus",
        label="the under tolerance",
    ),
    Field(
        "over_pct", "over", "Over tolerance", "Dung sai thừa",
        "over tolerance|over|tolerance over|tol over|over tol|tol +|tolerance +|plus tolerance|tolerance plus|+ %|% +|"
        "dung sai thua|dung sai duong|dung sai tren|dung sai +|ubertoleranz|uebertoleranz|toleranz +|toleranz plus|plus toleranz",
        label="the over tolerance",
    ),
    Field(
        "min_strip_kg", "strip_weight", "Min strip coil", "Cuộn băng nhẹ nhất",
        "min strip coil|min strip coil weight|min coil weight|min strip weight|min coil|minimum coil weight|minimum strip weight|"
        "lightest strip coil|cuon dai nhe nhat|cuon bang nhe nhat|khoi luong cuon toi thieu|cuon toi thieu|cuon nho nhat|"
        "min ringgewicht|ringgewicht min|minimales ringgewicht|mindestringgewicht",
        label="the lightest strip coil",
    ),
    Field(
        "max_strip_kg", "strip_weight", "Max strip coil", "Cuộn băng nặng nhất",
        "max strip coil|max strip coil weight|max coil weight|max strip weight|max coil|maximum coil weight|maximum strip weight|"
        "heaviest strip coil|cuon dai nang nhat|cuon bang nang nhat|khoi luong cuon toi da|cuon toi da|cuon lon nhat|"
        "max ringgewicht|ringgewicht max|maximales ringgewicht|hochstringgewicht",
        label="the heaviest strip coil",
    ),
    Field("finish", "name", "Finish", "Bề mặt", FINISH, label="the finish"),
    Field(
        "due", "day", "Due date", "Hạn giao",
        "due date|due|delivery date|delivery|ship date|required date|need by|promise date|date due|ngay giao|ngay giao hang|"
        "han giao|han giao hang|thoi han|han|ngay can hang|ngay can|"
        "ngay yeu cau|ngay gh|han gh|thoi gian giao|thoi gian giao hang|giao hang|"
        "liefertermin|lieferdatum|termin|lieferung|fallig|faellig|"
        "date|ngay|datum",
        label="the due date",
    ),
    Field(
        "kind", "order_kind", "Type", "Loại",
        "type|order type|kind|order or stock|loai|loai don|loai don hang|art|auftragsart|typ",
        label="the type",
    ),
    Field(
        "priority", "priority", "Priority", "Ưu tiên",
        "priority|prio|urgency|rank|uu tien|muc uu tien|do uu tien|prioritat|prioritaet|dringlichkeit",
        label="the priority",
    ),
)  # fmt: skip

ACTUAL_FIELDS = (
    Field(
        "run", "identity", "Run", "Lần xả",
        "run|run no|run number|pass|pass no|slitting run|program|lan xa|lan cat|luot cat|luot|lan chay|lan|bai cat|me cat|"
        "lauf|lauf nr|durchgang|schnittplan|sequence|seq",
        label="the run",
    ),
    Field("coil", "identity", "Coil ID", "Mã cuộn", COIL_ID, True, "the coil id"),
    Field("order", "identity", "Order", "Mã đơn hàng", ORDER_ID, True, "the order id"),
    Field(
        "strips", "count", "Strips", "Số băng",
        "strips|number of strips|no of strips|strip count|strip qty|cuts|slits|pcs|pieces|qty strips|qty|quantity|count|"
        "so bang|so luong bang|so dai|so luong dai|so soi|so tep|so duong|so luong|bang|dai|"
        "streifen|anzahl streifen|anzahl|ringe|stuck|stueck|so cuon con",
        True, "the number of strips",
    ),
    Field(
        "consumed_kg", "weight", "Weight used", "Khối lượng đã dùng",
        "weight used|used weight|consumed weight|weight consumed|consumed|used|weight slit|processed weight|input weight|weight|"
        "khoi luong da dung|khoi luong dung|khoi luong su dung|da dung|su dung|trong luong da dung|khoi luong tieu hao|"
        "khoi luong cat|khoi luong da cat|khoi luong dua vao|khoi luong|trong luong|"
        "verbrauch|verbrauchtes gewicht|verbrauchte menge|eingesetztes gewicht|eingesetzte menge|einsatzgewicht|einsatz|gewicht",
        label="the weight used",
    ),
    Field(
        "keep_remnant", "flag", "Leftover kept", "Giữ băng dư",
        "leftover kept|keep leftover|remnant kept|keep remnant|remnant|leftover|giu bang du|giu phan du|giu phan thua|giu lai|"
        "bang du nhap kho|phan du nhap kho|nhap kho|bang du|giu dai du|dai du nhap kho|dai du|"
        "rest behalten|restband|rest ins lager|rest",
        label="leftover kept",
    ),
)  # fmt: skip

PRICE = next(f for f in COIL_FIELDS if f.reader == "price")
FIELDS: dict[str, tuple[Field, ...]] = {"coils": COIL_FIELDS, "orders": ORDER_FIELDS, "actual": ACTUAL_FIELDS}
SHEET_WORDS = {
    "coils": {"coil", "coils", "stock", "inventory", "cuon", "ton", "ringe", "bestand", "lager"},
    "orders": {"order", "orders", "don", "hang", "auftrag", "auftrage", "auftraege", "bestellungen"},
    "actual": {"plan", "run", "runs", "actual", "slitting", "luot", "cat", "xa", "schnittplan"},
}

UNIT_WORDS = {
    "mm": "mm", "millimeter": "mm", "millimeters": "mm", "millimetre": "mm", "millimetres": "mm",
    "cm": "cm", "m": "m", "met": "m",
    "in": "in", "inch": "in", "inches": "in", "zoll": "in", "mil": "mil", "mils": "mil",
    "kg": "kg", "kgs": "kg", "kilo": "kg", "kilos": "kg", "kilogram": "kg", "kilograms": "kg", "kilogramm": "kg", "g": "g",
    "t": "t", "to": "t", "mt": "t", "tonne": "t", "tonnes": "t", "tonnen": "t", "tan": "t", "metric ton": "t", "metric tons": "t",
    "1000 kg": "t", "000 kg": "t", "100 kg": "100 kg", "100 lb": "cwt", "100 lbs": "cwt",
    "lb": "lb", "lbs": "lb", "pound": "lb", "pounds": "lb", "pfund": "lb", "cwt": "cwt",
    "klb": "klb", "klbs": "klb", "1000 lb": "klb", "1000 lbs": "klb", "000 lb": "klb", "000 lbs": "klb",
    "short ton": "short ton", "short tons": "short ton", "net ton": "short ton", "net tons": "short ton",
    "ton": "ton", "tons": "ton",  # 1000 kg or 2000 lb, see `Reader._ton`
}  # fmt: skip
SHORT_UNITS = {"m", "in", "g", "t", "to", "tan", "ton", "mil"}  # also ordinary words: a unit only in brackets or at the end
PARTIES = {"sold", "ship", "shipped", "bill", "deliver", "delivered"}  # "Sold to" is a customer, "Menge TO" are tonnes
SHORT_WORDS = {"kl": ("khoi", "luong"), "tl": ("trong", "luong"), "sl": ("so", "luong"), "wt": ("weight",)}
LINK_WORDS = {"in", "per", "je", "pro", "moi", "theo", "the", "of", "a", "x", "and"}
CURRENCIES = {
    "usd", "eur", "vnd", "gbp", "cad", "aud", "mxn", "chf", "pln", "czk", "huf", "ron", "inr", "jpy", "cny", "rmb", "krw", "thb",
    "myr", "sgd", "idr", "php", "twd", "try", "brl", "zar", "sek", "nok", "dkk", "aed", "sar", "egp", "dong", "d",
}  # fmt: skip
CURRENCY_SIGNS = {"$": "$", "€": "EUR", "£": "GBP", "₫": "VND", "d": "VND", "dong": "VND", "euro": "EUR", "rmb": "CNY"}
# too general to mean anything inside a longer name: "Order date" is not the due date
GENERAL = {"date", "ngay", "datum", "day", "type", "typ", "loai", "art", "material", "lot", "id", "rest", "stock", "lager", "kho",
           "open", "plusminus"}  # fmt: skip
# Words that stand over a weight in many tables of orders, ours included, but over a customer, a day or a number of pieces in
# others: only as the whole name, only over numbers, and only when no better column is there. What is still to be delivered
# comes before what was ordered.
LAST_RESORT = {
    ("remaining",), ("pending",), ("to", "ship"), ("chua", "giao"), ("can", "giao"), ("phai", "giao"),
    ("khach", "dat"), ("ordered",),
}  # fmt: skip
# words that turn a name into something else: "Width tolerance", "Qty (pcs)"
OFF_TOPIC = {
    "tol", "tolerance", "tolerances", "toleranz", "sai", "min", "max", "minimum", "maximum", "outer", "inner", "od", "pcs",
    "pieces", "stk", "coils", "width", "breite", "thickness", "thk", "dicke",
    "giao",
}  # fmt: skip
# what is still there, or still to be delivered, is what can be planned; "conlai" is "còn lại"
OPEN = {
    "open",
    "remaining",
    "outstanding",
    "balance",
    "pending",
    "offen",
    "offene",
    "offenes",
    "restmenge",
    "restgewicht",
    "conlai",
}
IN_STOCK = {
    "available",
    "current",
    "hand",
    "verfugbare",
    "verfugbares",
    "aktuelles",
    "ton",
}  # says the same about a coil, but nothing about an order; "ton" is "tồn", never a unit
ORIGINAL = {
    "original", "initial", "ursprunglich", "ursprungliches", "ursprungliche", "dau",
    "shipped", "delivered", "geliefert", "gelieferte", "geliefertes",
}  # fmt: skip
# weights of something else than what is there or was ordered; taken only when there is no better one, and with a question
OTHER_WEIGHT = ORIGINAL | {
    "gross", "theoretical", "theo", "reserved", "allocated", "committed", "used", "consumed", "issued", "processed", "scrap",
    "tare", "skid", "core", "pallet", "received", "receipt", "starting", "opening", "orig", "produced", "planned", "coating",
    "dispatched", "dispatch", "invoiced", "ordered",
    "brutto", "theoretisches", "reserviertes", "reservierte", "verbrauchte", "entnommene", "gesperrte", "produzierte",
    "gefertigte", "versandte", "ausgelieferte", "berechnete", "eingang", "bestellte",
    "xuat", "nhap", "giu", "phe", "goc", "loi", "bi", "thuyet", "hut", "truoc", "dung", "cat", "hoa",
}  # fmt: skip
NOT_ORDERED = {"coil", "coils", "strip", "stock", "hand", "available", "slit", "ring", "cuon", "ton", "verfugbare", "verfugbares"}
STILL_TO_DO = {"can", "chua", "phai"}  # "KL cần cắt" is still to be cut, "KL đã cắt" is not
PARENT = {
    "coil",
    "master",
    "parent",
    "mother",
    "input",
    "stock",
    "cuon",
    "me",
    "goc",
    "nguyen",
    "ton",
}  # not the width of a strip
USED_UP = {"used", "consumed", "processed", "input", "dung", "tieu", "verbrauch", "verbrauchtes", "verbrauchte", "eingesetztes",
           "eingesetzte", "einsatz", "einsatzgewicht"}  # fmt: skip
WEAK_IDS = {("item",), ("item", "no"), ("line", "item"), ("id",), ("no",), ("nr",)}  # often only the number of the line
CENTS = {"cent", "cents", "ct", "cts"}
TOTAL_WORDS = {"total", "totals", "sum", "summe", "gesamt", "gesamtsumme", "zwischensumme", "subtotal", "tong", "cong"}
# a column beside "Ordered" that may be the weight, or say how much of it is still to be delivered
RIVALS = OPEN | ORIGINAL | TOTAL_WORDS | {"giao", "ship", "ton"}
COST = {"cost", "costs", "kosten"}  # per kg in some lists, for the whole coil in others
# how much of the coil is scrap, by weight, share or money: not the width of its edge
SCRAPPED = {
    "weight", "percent", "percentage", "pct", "ratio", "rate", "share", "price", *COST,
    "gewicht", "prozent", "anteil", "preis",
    "ty", "ti", "tien", "gia",
}  # fmt: skip
MAYBE_SCRAPPED = {"loss", "value", "verlust", "wert", "luong"}  # but "Trim loss per side" is a width
PER_SIDE = {"side", "seite", "ben"}
# "Width after trim" is the width of the coil
AROUND_TRIM = {
    "after", "before", "net", "incl", "excl", "including", "excluding", "with", "without",
    "nach", "vor", "netto", "inkl", "exkl", "mit", "ohne",
    "sau", "truoc",
}  # fmt: skip
BOTH_SIDES = {"total", "both", "2", "gesamt", "beide", "beidseitig", "tong", "hai"}
GAUGE = {"gauge", "gage", "ga"}
UNIT_COLUMN = {"uom", "um", "me", "unit", "units", "einheit", "mengeneinheit", "dvt", "vi"}  # "đơn vị"
FACTOR = re.compile(r"x?1?000(?:d|vnd)?|nghin|ngan|trieu|thousands?|tausend|tsd")
ONE_SIDED = {"under", "minus", "-", "am", "thieu", "duoi", "lower", "untertoleranz", "unter"}
EMPTY_MARKS = {"-", "--", "n/a", "null", "nan"}

YES = {"yes", "y", "true", "1", "x", "ja", "j", "wahr", "co", "dung", "ok"}
NO = {"no", "n", "false", "0", "nein", "falsch", "khong", "k", "ko", "sai"}
KINDS = {
    "order": {"order", "orders", "customer", "customer order", "sales order", "don hang", "don", "khach hang", "auftrag",
              "kundenauftrag", "make to order", "mto", "don cua khach"},
    "stock": {"stock", "stock strip", "inventory", "filler", "make to stock", "mts", "ton kho", "hang ton", "nhap kho", "kho",
              "lager", "lagerauftrag", "auf lager", "cat san", "cat san de kho", "bang cat san", "dai tru kho", "tru kho"},
}  # fmt: skip
PRIORITIES = {
    "must": {"must", "must ship", "high", "urgent", "critical", "top", "rush", "bat buoc", "gap", "khan", "khan cap", "cao",
             "phai giao", "hoch", "dringend", "eilig", "muss"},
    "normal": {"normal", "medium", "standard", "regular", "binh thuong", "thuong", "trung binh", "mittel"},
    "low": {"low", "later", "can wait", "giao sau", "co the cho", "thap", "khong gap", "niedrig", "gering"},
}  # fmt: skip
MONTHS = {
    "jan": 1, "january": 1, "januar": 1, "feb": 2, "february": 2, "februar": 2, "mar": 3, "march": 3, "marz": 3, "maerz": 3,
    "mrz": 3, "apr": 4, "april": 4, "may": 5, "mai": 5, "jun": 6, "june": 6, "juni": 6, "jul": 7, "july": 7, "juli": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9, "oct": 10, "october": 10, "okt": 10, "oktober": 10, "nov": 11, "november": 11,
    "dec": 12, "december": 12, "dez": 12, "dezember": 12,
}  # fmt: skip


# --- cells and tables ---------------------------------------------------------------------------------------------------


class Shown(NamedTuple):
    """A number whose cell format prints a unit behind it, e.g. 18.5 shown as "18.5 t"."""

    value: float
    unit: str


class Broken(NamedTuple):
    """A cell that has no value to read."""

    code: str
    text: str


class Padded(int):
    """A whole number that its cell format shows with zeros or letters in front, e.g. 123 as "C-00123". Ids need that text."""

    text: str


class Fixed(float):
    """A number whose cell format prints more decimals than it needs, e.g. 1.431 as "1.4310". Names of grades need that text."""

    text: str


type Cell = str | int | float | bool | date | Shown | Broken | None

ERROR_TEXT = re.compile(r"#(?:N/A|REF!|VALUE!|DIV/0!|NAME\?|NUM!|NULL!|SPILL!|CALC!|#+)", re.I)


@dataclass
class Table:
    rows: list[list[Cell]]  # rows[0] is row 1 of the file; empty cells at the end of a row are left out
    sheets: list[str] = field(default_factory=list)
    sheet: str | None = None
    epoch: datetime = WINDOWS_EPOCH
    merged: set[tuple[int, int]] = field(default_factory=set)  # (row index, column) of cells merged over several rows
    comma_likely: bool = False  # a semicolon file comes from a country with decimal commas
    hidden: set[int] = field(default_factory=set)  # index of rows that a filter or the user has hidden


def _clean(text: str) -> str:
    """One line of normal text: accents in one form, no control characters, no doubled or special spaces."""
    text = unicodedata.normalize("NFC", text)
    if not text.isprintable():
        text = "".join(c if c.isprintable() else " " if c.isspace() else "" for c in text)
    return " ".join(text.split())


def _show(cell: Cell) -> str:
    """The cell as its owner sees it in the file."""
    match cell:
        case None:
            return ""
        case Broken(_, text):
            return text
        case Shown(value, unit):
            return f"{_plain_number(value)}{'' if unit == '%' else ' '}{unit}"
        case bool():
            return "TRUE" if cell else "FALSE"
        case Padded() | Fixed():
            return cell.text
        case int() | float():
            return _plain_number(cell)
        case datetime() if cell.time() == time():
            return cell.date().isoformat()
        case date():
            return cell.isoformat(" ") if isinstance(cell, datetime) else cell.isoformat()
    return cell


def _plain_number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() and abs(value) < 1e15 else f"{value:.15g}"


def _in_words(value: float) -> str:
    """For messages: 12,100,500 and 0.75."""
    return f"{value:,.3f}".rstrip("0").rstrip(".")


def _load(data: bytes, kind: str, sheet: str | None) -> Table:
    if len(data) > UPLOAD_MB * 2**20:
        raise ImportProblem("file_too_large", f"The file is larger than {UPLOAD_MB} MB.", limit_mb=UPLOAD_MB)
    if not data.strip():
        raise ImportProblem("empty_file", "The file is empty.")
    if data.startswith(b"PK"):
        return _load_xlsx(data, kind, sheet)
    if data.startswith(b"\xd0\xcf\x11\xe0"):  # old .xls files, and the shell around encrypted .xlsx files
        if "EncryptedPackage".encode("utf-16-le") in data:
            raise ImportProblem("password", PASSWORD)
        raise ImportProblem("old_excel", "This is an old Excel file (.xls). Open it in Excel and save it as .xlsx.")
    start = data[:2000].lstrip(b"\xef\xbb\xbf \r\n\t").lower()
    if start.startswith((b"<!doctype", b"<html", b"<table", b"<?xml", b"%pdf", b"{\\rtf")):
        raise ImportProblem(
            "not_a_table",
            "This is a web page or document, not a table. Open it in Excel and save it as .xlsx, or export a CSV file.",
        )
    return _load_csv(data, kind)


# --- CSV ---


def _load_csv(data: bytes, kind: str) -> Table:
    text = _decode(data)
    if sum(c < " " and c not in "\t\r\n\f\v" for c in text[:20_000]) > 3:
        raise ImportProblem("not_a_table", "This file is neither an Excel file (.xlsx) nor a text table (.csv).")
    declared = re.match(r'"?sep=(.)"?\r?\n', text, re.I)  # a line Excel writes and understands
    delimiter = declared[1] if declared else _delimiter(text, kind)
    records = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    try:
        rows = _take([_csv_cell(v) for v in record] for record in records)
    except csv.Error as e:
        raise ImportProblem("not_a_table", f"The text table is damaged near line {records.line_num}: {e}.") from e
    if declared:
        rows[0] = []
    return Table(rows, comma_likely=delimiter == ";")


def _csv_cell(text: str) -> Cell:
    text = _clean(text)
    if ERROR_TEXT.fullmatch(text):
        return Broken("cell_error", text)
    if m := re.fullmatch(r'="([^"]*)"', text):  # ="00123" keeps the zeros when Excel opens the file
        text = m[1]
    elif re.match(r"'[=+\-@'\d]", text):  # the apostrophe that keeps spreadsheets from changing a text
        text = text[1:]
    return text or None


def _decode(data: bytes) -> str:
    try:
        if data.startswith((b"\xff\xfe", b"\xfe\xff")):
            return data.decode("utf-16")
        zeros = data[:2000].count(0)
        if zeros > len(data[:2000]) // 5:  # UTF-16 without its mark: every second byte of plain letters is zero
            return data.decode("utf-16-le" if data[1:2000:2].count(0) > data[0:2000:2].count(0) else "utf-16-be")
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    # Old Windows files. Vietnamese (1258) writes tone marks behind their vowel, Western text (1252) has letters such as ì there.
    vietnamese = data.decode("cp1258", errors="replace")
    marks = len(re.findall("[\u0300\u0301\u0303\u0309\u0323]", vietnamese))
    placed = len(re.findall("[aăâeêioôơuưyAĂÂEÊIOÔƠUƯY][\u0300\u0301\u0303\u0309\u0323]", vietnamese))
    turkish = not marks and re.search("[a-z][ư₫][a-z]", vietnamese)  # kalınlık, genişlik; real Vietnamese has tone marks
    if marks == placed and (marks or re.search("[đĐ]", vietnamese)) and not turkish:
        return unicodedata.normalize("NFC", vietnamese)
    western = data.decode("cp1252", errors="replace")
    # the Turkish page (1254) differs from it in six letters, which only Icelandic uses
    return data.decode("cp1254", errors="replace") if re.search("[ÐÝÞðýþ]", western) else western


def _delimiter(text: str, kind: str) -> str:
    """The separator that gives the best column names; without names, the one that gives the most even table."""
    lines = text[:100_000].splitlines(keepends=True)[: 2 * TITLE_ROWS]

    def quality(delimiter: str) -> tuple[float, int, int]:
        try:
            rows = [r for r in csv.reader(lines, delimiter=delimiter) if any(r)]
        except csv.Error:
            return 0, 0, 0
        cells: list[list[Cell]] = [[_clean(v) or None for v in r[:MAX_COLUMNS]] for r in rows]
        width, count = Counter(map(len, rows)).most_common(1)[0] if rows else (0, 0)
        return _find_header(cells, kind)[0], count if width > 1 else 0, width

    return max(";\t,|", key=quality)


# --- Excel ---


def _load_xlsx(data: bytes, kind: str, sheet: str | None) -> Table:
    _check_archive(data)
    try:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
    except Exception as e:  # openpyxl has no common error: a damaged file ends in KeyError, ValueError, ParseError and others
        raise ImportProblem(
            "damaged_file", "Excel content is damaged or not supported. Open the file in Excel and save it again as .xlsx."
        ) from e
    try:
        sheets = [ws for ws in book.worksheets if ws.sheet_state == "visible"] or book.worksheets
        if not sheets:
            raise ImportProblem("no_sheet", "The workbook has no sheet with cells.")
        names = [ws.title for ws in sheets]
        if sheet is None:
            chosen = max(sheets[:MAX_SHEETS], key=lambda ws: _sheet_quality(book, ws, kind)) if len(sheets) > 1 else sheets[0]
        elif sheet in names:
            chosen = sheets[names.index(sheet)]
        else:
            raise ImportProblem("no_such_sheet", f"The workbook has no sheet {sheet!r}.", sheet=sheet, sheets=names)
        rows, merged, hidden = _sheet_rows(book, chosen)
        return Table(rows, names, chosen.title, book.epoch, merged, hidden=hidden)
    except ImportProblem:
        raise
    except Exception as e:  # see above; rows are only parsed now
        raise ImportProblem("damaged_file", "A sheet is damaged. Open the file in Excel and save it again as .xlsx.") from e
    finally:
        book.close()


def _check_archive(data: bytes) -> None:
    """Refuses archives that unpack to something huge, and XML with its own entity definitions (Excel never writes any)."""
    too_big = ImportProblem(
        "file_too_large_unpacked",
        "The workbook is too large when unpacked. Delete the sheets and pictures you do not need, or save the one sheet as CSV.",
    )
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            parts = z.infolist()
            # zipfile never unpacks more than the size announced here, so a false size cannot get around the limit
            if len(parts) > MAX_PARTS or sum(p.file_size for p in parts) > MAX_UNZIPPED:
                raise too_big
            if any(p.filename.lower().endswith("sharedstrings.xml") and p.file_size > MAX_SHARED_STRINGS for p in parts):
                raise too_big
            if any(p.flag_bits & 1 for p in parts):
                raise ImportProblem("password", PASSWORD)
            names = {p.filename for p in parts}
            if "[Content_Types].xml" not in names or "xl/workbook.bin" in names:
                raise ImportProblem(
                    "not_a_table", "This is not an .xlsx file. Open it in your spreadsheet program and save it as .xlsx."
                )
            for p in parts:
                _refuse_entities(z, p)
    except (zipfile.BadZipFile, EOFError, NotImplementedError, OSError, ValueError, zlib.error) as e:
        raise ImportProblem("damaged_file", "The Excel file is damaged or incomplete. Download or save it again.") from e


def _refuse_entities(archive: zipfile.ZipFile, part: zipfile.ZipInfo) -> None:
    class RootReached(Exception):
        pass

    def on_doctype(*_: object) -> None:
        raise ImportProblem("unsafe_file", "The file contains XML definitions that Excel never writes. It was not opened.")

    def on_element(*_: object) -> None:
        raise RootReached

    parser = expat.ParserCreate()
    parser.StartDoctypeDeclHandler = on_doctype
    parser.StartElementHandler = on_element
    with archive.open(part) as f:
        try:
            while chunk := f.read(65536):
                parser.Parse(chunk)
        except (RootReached, expat.ExpatError):  # a DOCTYPE can only stand before the first element; pictures are no XML at all
            return


def _sheet_quality(book: Workbook, ws: Any, kind: str) -> tuple[float, bool]:
    rows, _, _ = _sheet_rows(book, ws, most=TITLE_ROWS)
    score, _ = _find_header(rows, kind)
    if set(_words(ws.title).tokens) & SHEET_WORDS[kind]:
        score *= 1.25
    return score, bool(rows)


def _sheet_rows(book: Workbook, ws: Any, most: int | None = None) -> tuple[list[list[Cell]], set[tuple[int, int]], set[int]]:
    """(rows, merged cells, hidden rows), see `Table`."""
    ws.reset_dimensions()  # the size written in the file is often wrong, in both directions
    # The path is private in openpyxl, but its read-only mode offers no merged cells, hidden rows or formulas without a value.
    merges, unsaved, hidden = _scan_sheet(book._archive, ws._worksheet_path)

    def cells_of(r: int, row: Sequence[Any]) -> list[Cell]:
        cells = [_excel_cell(c) if c.value is not None else None for c in row]
        for col in unsaved.get(r, ()):
            if col < len(cells) and cells[col] is None:
                cells[col] = Broken("formula_without_value", "=…")
        return cells

    rows = _take(cells_of(r, row) for r, row in enumerate(islice(ws.iter_rows(max_col=MAX_COLUMNS + 1), most)))
    merged: set[tuple[int, int]] = set()
    for left, top, _, bottom in merges:
        value = rows[top][left] if top < len(rows) and left < len(rows[top]) else None
        if value is None or bottom == top:
            continue
        for r in range(top, min(bottom + 1, len(rows))):  # a cell merged downwards means the same value in every row
            rows[r] += [None] * (left + 1 - len(rows[r]))
            rows[r][left] = value
            merged.add((r, left))
    return rows, merged, hidden


def _take(source: Iterable[list[Cell]]) -> list[list[Cell]]:
    """The rows without empty cells at their end. Stops when more rows cannot matter: too many, or a long gap behind the last."""
    rows = []
    filled = gap = 0
    for cells in source:
        while cells and cells[-1] is None:
            cells.pop()
        if len(cells) > MAX_COLUMNS:
            text = f"The table has more than {MAX_COLUMNS} columns. Keep only the ones you need."
            raise ImportProblem("too_many_columns", text, limit=MAX_COLUMNS)
        rows.append(cells)
        filled, gap = (filled + 1, 0) if cells else (filled, gap + 1)
        if filled > MAX_ROWS + 2 * TITLE_ROWS or gap >= END_GAP:
            break
    return rows


MERGE = re.compile(rb'<(?:\w+:)?mergeCell\s[^<>]*?ref="([A-Z]+\d+:[A-Z]+\d+)"')
UNSAVED = re.compile(  # a cell with a formula and no value, or an empty one
    rb"<(?:\w+:)?c\s([^<>]*)>\s*<(?:\w+:)?f(?:\s[^<>]*)?(?:/>|>[^<]*</(?:\w+:)?f>)\s*"
    rb"(?:<(?:\w+:)?v\s*/>|<(?:\w+:)?v>\s*</(?:\w+:)?v>)?\s*</(?:\w+:)?c>"
)
CELL_REF = re.compile(rb'(?:^|\s)r="([A-Z]{1,3})(\d{1,7})"')
HIDDEN_ROW = re.compile(rb'<(?:\w+:)?row(?=[^<>]*?\shidden="(?:1|true)")[^<>]*?\sr="(\d{1,7})"')


def _scan_sheet(archive: zipfile.ZipFile, path: str) -> tuple[list[tuple[int, int, int, int]], dict[int, set[int]], set[int]]:
    """Merged ranges as 0-based (left, top, right, bottom), columns of formulas that were never calculated, by row, and the
    hidden rows."""
    merges: dict[bytes, None] = {}
    unsaved: dict[int, set[int]] = {}
    hidden: set[int] = set()
    tail = b""
    with archive.open(path) as f:
        while chunk := f.read(2**20):
            block = tail + chunk
            merges |= dict.fromkeys(MERGE.findall(block))
            hidden.update(int(r) - 1 for r in HIDDEN_ROW.findall(block))
            for attributes in UNSAVED.findall(block):
                ref = CELL_REF.search(attributes)
                if ref and b't="str"' not in attributes:  # a saved empty text looks the same but is a real value
                    column = range_boundaries(ref[1].decode() + "1")[0] - 1
                    unsaved.setdefault(int(ref[2]) - 1, set()).add(column)
            tail = block[-20_000:]  # longer than the longest formula
    boxes = [range_boundaries(m.decode()) for m in merges]
    return [(a - 1, b - 1, c - 1, d - 1) for a, b, c, d in boxes], unsaved, hidden


def _excel_cell(cell: Any) -> Cell:
    value = cell.value
    if cell.data_type == "e":
        return Broken("cell_error", str(value))
    match value:
        case bool() | datetime() | date():
            return value
        case int() | float():
            scale, unit = _format_unit(cell.number_format or "")
            if unit:
                return Shown(value * scale, unit)
            return (_padded if isinstance(value, int) else _fixed)(value, cell.number_format or "")
        case time() | timedelta():
            return str(value)
    return _clean(str(value)) or None


@lru_cache(maxsize=1000)
def _format_unit(number_format: str) -> tuple[float, str]:
    """What a number format prints behind the number: `0.0,"t"` shows 18500 as "18.5t"."""
    first = number_format.split(";")[0]
    literals = "".join(re.findall(r'"([^"]*)"', first))
    bare = re.sub(r'"[^"]*"|\\.|\[[^\]]*\]', "", first)
    if "%" in bare:
        return 100.0, "%"
    commas = re.search(r"[0#?](,+)(?![0#?,])", bare)
    scale = 1000.0 ** -len(commas[1]) if commas else 1.0
    return scale, literals.strip() if _words(literals).units else ""


def _padded(value: int, number_format: str) -> int:
    m = re.fullmatch(r'((?:"[^"]*"|\\.|[-/ ])*)(0+)', number_format)
    if not m or value < 0 or (not m[1] and len(m[2]) == 1):
        return value
    out = Padded(value)
    out.text = re.sub(r'"([^"]*)"|\\(.)', r"\1\2", m[1]) + str(value).zfill(len(m[2]))
    return out


def _fixed(value: float, number_format: str) -> float:
    m = re.fullmatch(r"0\.(0+)", number_format)
    text = f"{value:.{len(m[1])}f}" if m else ""
    if not m or float(text) != value:  # the cell shows less than it holds
        return value
    out = Fixed(value)
    out.text = text
    return out


# --- names of columns ---------------------------------------------------------------------------------------------------


class Words(NamedTuple):
    tokens: tuple[str, ...]  # without units, currencies and small words
    units: tuple[str, ...]  # keys of LENGTH and WEIGHT, or "ton"


def _fold(text: str) -> str:
    """Lower case without accents: "Khổ" -> "kho", "Stärke" -> "starke"."""
    text = unicodedata.normalize("NFKD", text.replace("đ", "d").replace("Đ", "D"))
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


@lru_cache(maxsize=20_000)
def _words(text: str) -> Words:
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text[:200])  # CoilID, WidthMM
    ascii_only = text.isascii()
    # stock, sheet steel and "still": three words that look like others once their accents are gone
    for word, instead in ((r"\btồn\b", "ton~"), (r"\btôn\b", " "), (r"\bcòn\b( lại\b)?", "conlai")):
        text = re.sub(word, instead, text, flags=re.I)
    text = _fold(text).replace("″", '"').replace("”", '"').replace("''", '"').replace("con lai", "conlai")
    text = re.sub(r"±|\+ ?%? ?/? ?-|- ?%? ?/? ?\+", " plusminus ", text)  # both sides, not one of them
    text = re.sub(r"^theo\b\.?(?= ?(?:wt|weight|lbs?|kgs?)\b)", "theoretical", text)  # elsewhere "theo" is Vietnamese for "per"
    text = re.sub(r"\b(10*)(kg|lbs?)\b", r"\1 \2", text)  # 100kg
    text = re.sub(r"\bg ?/ ?(m ?2|qm|sqm)\b", "gsm", text)  # a coating, not the weight of a coil in g
    found = [
        (m[0], bracket)
        for part, bracket in _brackets(text)
        for m in re.finditer(r'ton~|[a-z0-9]+|[%+"]|(?<![a-z0-9])-(?![a-z0-9])', part)
    ]
    tokens: list[str] = []
    units: list[str] = []
    k = 0
    while k < len(found):
        word, bracket = found[k]
        pair = f"{word} {found[k + 1][0]}" if k + 1 < len(found) else ""
        last = k == len(found) - 1 or found[k + 1][1] != bracket
        if pair in UNIT_WORDS:
            units.append(UNIT_WORDS[pair])
            k += 2
            continue
        k += 1
        if word == '"':
            units.append("in")
        elif word == "ton~" or (word == "ton" and ascii_only and not bracket and tokens[-1:] == ["luong"]):
            tokens.append("ton")  # without accents "KL TON" is the stock (tồn), because Vietnamese tonnes are "tan"
        elif word == "to" and PARTIES & set(tokens[-1:]):
            tokens.append(word)
        elif word in UNIT_WORDS and (word not in SHORT_UNITS or bracket or (last and (tokens or len(found) == 1))):
            units.append(UNIT_WORDS[word])
        elif word not in LINK_WORDS and word not in CURRENCIES:
            tokens += SHORT_WORDS.get(word, (word,))
    if any(t.isalnum() for t in tokens):
        tokens = [t for t in tokens if t != "%"]
    return Words(tuple(tokens), tuple(units))


def _currency(name: str, cells: Sequence[Cell]) -> str | None:
    """The code of the currency that the name of a price column or its first cells mention, "$" for any dollar."""
    for text in (name, *(c for c in cells if isinstance(c, str))):
        for m in re.finditer(r"[$€£₫]|[^\W\d_]+", text[:200]):
            word = _fold(m[0])
            if word in CURRENCY_SIGNS:
                return CURRENCY_SIGNS[word]
            if word in CURRENCIES and word not in LINK_WORDS:
                return word.upper()
    return None


def _brackets(text: str) -> Iterator[tuple[str, bool]]:
    for k, part in enumerate(re.split(r"[(\[{<]([^)\]}>]*)[)\]}>]", text)):
        # "Price €/kg" and "Weight, t" name the unit as clearly as brackets do
        head, *rest = re.split(r"[/,]", part)
        yield head, k % 2 == 1
        for r in rest:
            yield r, True


@lru_cache(maxsize=50_000)
def _score(phrases: tuple[tuple[str, ...], ...], tokens: tuple[str, ...]) -> float:
    """0 to 100: how well a column name fits one of the phrases."""
    best = 0.0
    have = set(tokens)
    for rank, phrase in enumerate(phrases):
        if phrase == tokens:
            points = 100.0
        elif (
            not have.issuperset(phrase)
            or phrase in LAST_RESORT
            or (len(phrase) == 1 and (len(phrase[0]) <= 2 or phrase[0] in GENERAL))
        ):
            continue
        else:
            n = len(phrase)
            together = any(tokens[i : i + n] == phrase for i in range(len(tokens) - n + 1))
            points = (50 if together else 45) + 10 * n - 5 * (len(tokens) - n) - 30 * bool((have - set(phrase)) & OFF_TOPIC)
        best = max(best, points - 0.1 * rank)
    return best


def _name_score(f: Field, name: str) -> float:
    tokens, units = _words(name)
    if f.name == "weight_kg" and tokens in ((), ("so",)) and WEIGHT.keys() & set(units):
        return 99.75  # "kg" or "Số kg": rather that than a quantity without a unit, but not rather than a weight
    return max(_score(f.phrases, tokens), _score(_phrases(SIZE), tokens) if f.name == "thickness_mm" else 0)


def _match_names(
    kind: str, names: Sequence[str], fit: Callable[[Field, int], float] = lambda f, col: 0.0
) -> tuple[float, dict[str, int]]:
    """Best column for each field, every column at most once. `fit` adds or takes points for what is in the column."""
    found = []
    late = set[int]()  # columns given out after all the others
    for k, f in enumerate(FIELDS[kind]):
        for col, name in enumerate(names):
            score = _name_score(f, name)
            if score:
                score += fit(f, col)
            if score >= 30:
                found.append((-score, k, col))
        if f.name == "weight_kg":
            late = _last_resorts(f, {col: names[col] for _, field_no, col in found if field_no == k})
    mapping: dict[str, int] = {}
    total = 0.0
    for minus, k, col in sorted(found, key=lambda entry: (entry[2] in late, entry)):
        name = FIELDS[kind][k].name
        if name not in mapping and col not in mapping.values():
            mapping[name] = col
            total -= minus
    return total, mapping


def _last_resorts(f: Field, weights: dict[int, str]) -> set[int]:
    """Those of the possible weights that are taken only when no other one is left."""
    words = {col: _words(name) for col, name in weights.items()}
    weak = {col for col, w in words.items() if w.tokens in LAST_RESORT and not (w.units and _to_deliver(w.tokens))}
    better = any(not _something_else(f, name) for col, name in weights.items() if col not in weak)
    return {col for col in weak if better or not _words(weights[col]).units}


def _find_header(rows: Sequence[Sequence[Cell]], kind: str) -> tuple[float, int]:
    """(score, row number from 1) of the row with the column names; row 0 when the table starts with data."""
    best = (0.0, 0)
    seen = 0
    for r, cells in enumerate(rows):
        if not cells:
            continue
        seen += 1
        if seen > TITLE_ROWS:
            break
        score, mapping = _match_names(kind, [c if isinstance(c, str) else "" for c in cells])
        if len(mapping) >= 2 and score > best[0]:
            best = (score, r + 1)
    if best[1]:
        return best
    for r, cells in enumerate(rows[: 2 * TITLE_ROWS]):  # names in another language: a row of texts right above a row with numbers
        filled = [c for c in cells if c is not None]
        below = rows[r + 1] if r + 1 < len(rows) else []
        if len(filled) >= 3:
            texts = all(isinstance(c, str) and _number_like(c) is None for c in filled)
            numbers = any(_as_number(c) is not None for c in below)
            return 0.0, r + 1 if texts and numbers and len(set(map(str, filled))) == len(filled) else 0
    return 0.0, 0


def _heading(table: Table, header_row: int) -> tuple[list[str], int]:
    """Column names, and the index of the first row below them. A row that only holds units belongs to the names."""
    if header_row == 0:
        return [], 0
    names = [_show(c) for c in table.rows[header_row - 1]]
    below = table.rows[header_row] if header_row < len(table.rows) else []
    units = [_words(f"({c})") if isinstance(c, str) else None for c in below if c is not None]
    if len(units) < 2 or any(u is None or not u.units or u.tokens for u in units):
        return names, header_row
    names += [""] * (len(below) - len(names))
    for col, unit in enumerate(below):
        if unit is not None:
            names[col] = f"{names[col]} ({str(unit).strip('()[] ')})"
    return names, header_row + 1


# --- numbers and dates in texts -------------------------------------------------------------------------------------------


NUMBER = re.compile(r"([^\d.,+-]*)([+-]?[.,]?\d(?:.*\d)?)(\D*)")
FRACTION = re.compile(r"(?<!\d)(?:(\d+)[ -]+)?(\d+)/(\d+)")  # starts at a first digit only, or long numbers take minutes
SIZE_PAIR = re.compile(r"(.*\d.*?)\s*[x×*]\s*(.*?\d.*?)(?:\s*[x×*]\s*(?:c|coil|coils|cuon|cuộn|ring))?", re.I)


def _tidy_number(text: str) -> str:
    text = text.replace("\N{MINUS SIGN}", "-").replace("\N{EN DASH}", "-").replace("\N{RIGHT SINGLE QUOTATION MARK}", "'")
    # 5¼ -> 5 1/4
    return re.sub(
        "[¼-¾⅐-⅞]", lambda m: " " + unicodedata.normalize("NFKD", m[0]).replace("\N{FRACTION SLASH}", "/"), text
    ).strip()


def _split_number(text: str) -> tuple[str, str, str] | None:
    """(before, number, after), or None when there is not exactly one number."""
    m = NUMBER.fullmatch(_tidy_number(text)) if len(text) <= 60 else None
    if not m:
        return None
    before, number, after = m[1].strip(), m[2], re.sub(r"^[.,] ?-+", "", m[3].strip()).strip()  # a price such as 12,- EUR
    if "-" in (after[:1], after[-1:]) and number[0] not in "+-":  # SAP and others print the minus behind the number: 3.000,00-
        number, after = f"-{number}", after.strip("- ")
    return before, number, after


def _only_unit(before: str, after: str) -> bool:
    # "A1", "D1" and "T1" are places in the warehouse, although "d" is a currency and "t" a unit
    return _words(f"({before.strip('±')} {after})").tokens in ((), ("%",)) and not re.fullmatch("[A-Za-z]", before)


def _parse_core(core: str, decimal: str) -> float | None:
    """A number without unit, or None when it does not fit the decimal sign."""
    sign = -1.0 if core.startswith("-") else 1.0
    core = core.lstrip("+-")
    if m := FRACTION.fullmatch(core):
        whole, top, bottom = int(m[1] or 0), int(m[2]), int(m[3])
        return sign * (whole + top / bottom) if bottom else None
    d, group = re.escape(decimal), re.escape("," if decimal == "." else ".")
    if re.fullmatch(rf"\d*{d}?\d+|[1-9]\d{{0,2}}(?:(?:{group}\d{{3}})+|(?:[ ']\d{{3}})+)(?:{d}\d+)?", core):
        return sign * float(re.sub(rf"[ ']|{group}", "", core).replace(decimal, "."))
    return None


def _number_like(text: str) -> float | None:
    """The number in a text under whichever decimal sign fits, for guessing only."""
    parts = _split_number(text)
    if not parts or not _only_unit(parts[0], parts[2]):
        return None
    values = [_parse_core(parts[1], d) for d in ".,"]
    return next((v for v in values if v is not None), None)


def _value(cell: Cell, decimal: str) -> float | None:
    """The number in a cell, for guessing only."""
    if not isinstance(cell, str):
        return _as_number(cell)
    parts = _split_number(cell)
    return _parse_core(parts[1], decimal) if parts and _only_unit(parts[0], parts[2]) else None


# "1.250" is one and a quarter or 1250. Up to which size the thousands are usual, and from which they are impossible; mm, kg, %
# and money per kg: 1.250 euros per tonne are never one and a quarter
THOUSANDS = {
    "thickness": (0, 100), "trim": (0, 200), "width": (2600, 5000), "under": (0, 100), "over": (0, 100),
    "weight": (100_000, 1_000_000), "strip_weight": (100_000, 1_000_000), "price": (100, float("inf")),
}  # fmt: skip


def _guess_decimal(columns: Iterable[tuple[str, str, str, Sequence[Cell]]], comma_likely: bool) -> tuple[str, list[str]]:
    """The decimal sign of a file, and the columns whose numbers leave doubt about it. A column is (name, reader, unit, cells)."""
    sure: Counter[str] = Counter()
    likely: Counter[str] = Counter()
    open_columns: dict[str, Counter[str]] = {}  # votes of the columns in which every number looks like 1.250
    weak: set[str] = set()
    for name, reader, unit, cells in columns:
        if reader not in THOUSANDS:
            continue
        table = LENGTH if reader in ("thickness", "width", "trim") else WEIGHT | {"ton": 1000.0}
        usual, impossible = THOUSANDS[reader]
        votes: Counter[str] = Counter()
        settled = False
        for cell in cells:
            before, core, after = (_split_number(cell) if isinstance(cell, str) else None) or ("", "", "")
            signs = re.findall(r"[.,]", core)
            if not signs or not _only_unit(before, after):
                continue
            last = signs[-1]
            other = "," if last == "." else "."
            whole, _, rest = core.lstrip("+-").rpartition(last)
            digits = re.sub(r"\D", "", whole)
            size = table.get(_cell_unit(cell, table) or unit, 1.0)
            if reader == "price":
                size = 1 / size
            size *= float(digits + rest) if len(rest) == 3 and rest.isdigit() else 0
            if len(set(signs)) == 1 and len(signs) > 1:
                sure[other] += 1
                settled = True
            elif len(signs) > 1 or not size or len(digits) > 3 or whole.startswith("0") or not digits or size >= impossible:
                sure[last] += 1
                settled = True
            elif reader == "price" and size >= 10_000:  # 15.500 dong, or a special alloy for 15.500 dollars
                votes[other] += 1
                weak.add(name)
            else:
                votes[other if size < usual else last] += 1
                likely[other if size < usual else last] += 1
                if size >= usual > 0 and reader != "price":  # 500.000 kg is rather half a tonne than 500 t
                    weak.add(name)
        if votes and not settled:
            open_columns[name] = votes
    known = sure["."] != sure[","]
    counts = sure if known else likely
    decimal = max(".,", key=lambda d: counts[d]) if counts["."] != counts[","] else "," if comma_likely else "."
    doubtful = [
        name for name, votes in open_columns.items() if not votes[decimal] or (not known and (name in weak or len(votes) > 1))
    ]
    return decimal, doubtful


def _date_parts(text: str) -> tuple[int, int, int] | None:
    m = re.fullmatch(r"(\d{1,4})\s*[-/. ]\s*(\d{1,2})\s*[-/. ]\s*(\d{1,4})\.?(?:[ T]+\d{1,2}:\d{2}.*)?", text)
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def _guess_date_order(cells: Iterable[Cell], inch: bool) -> tuple[str, bool]:
    """(order, certain). Only texts matter, real Excel dates have no order."""
    texts = [c for c in cells if isinstance(c, str)]
    parts = [p for t in texts if (p := _date_parts(t))]
    open_ones = [p for p in parts if p[0] < 32]
    if not open_ones:
        return "ymd", True
    dmy = sum(p[0] > 12 for p in open_ones)
    mdy = sum(p[1] > 12 for p in open_ones)
    if dmy != mdy:
        return ("dmy" if dmy > mdy else "mdy"), True
    if all("." in t for t in texts if _date_parts(t)):
        return "dmy", True
    return ("mdy" if inch else "dmy"), False


# --- guessing -------------------------------------------------------------------------------------------------------------


def inspect(data: bytes, filename: str, kind: str, sheet: str | None = None) -> dict[str, Any]:
    """What the file holds and how it is probably meant. `header_row` is 0 when the table has no column names."""
    if kind not in FIELDS:
        raise ImportProblem("bad_options", f"Unknown kind of table {kind!r}.")
    table = _load(data, kind, sheet)
    if not any(table.rows):
        raise ImportProblem("empty_file", "There is nothing in this file." if table.sheet is None else "This sheet is empty.")
    _, header_row = _find_header(table.rows, kind)
    names, start = _heading(table, header_row)
    first = [r for r in table.rows[start:] if r][:SAMPLE_ROWS]
    width = max(map(len, [names, *first]), default=0)
    names += [""] * (width - len(names))
    columns = [_column(first, c) for c in range(width)]

    weighed = any(WEIGHT.keys() & set(_words(name).units) and "/" not in name for name in names)

    def fit(f: Field, col: int) -> float:
        return _fit(f, names[col], columns[col], weighed)

    _, mapping = _match_names(kind, names, fit)
    unsure = _rivals(kind, names, columns, mapping, fit)
    by_values = sum(f.name in mapping for f in FIELDS[kind] if f.required) < 2
    if by_values:
        found = _guess_columns(kind, names, columns, mapping, table.comma_likely)
        unsure += found.values()
        mapping |= found
    sizes = "thickness_mm" in mapping and _holds_sizes(columns[mapping["thickness_mm"]])
    if sizes and kind == "orders" and "width_mm" in mapping and PARENT & set(_words(names[mapping["width_mm"]]).tokens):
        unsure = [c for c in unsure if c != mapping["width_mm"]]
        del mapping["width_mm"]  # the size already has the width of the strip
    body, _, _ = _data_rows(table, start, names, kind, mapping)
    _check_count(len(body), kind)
    rows = [cells for _, cells in body]
    _join_units(names, mapping, rows)
    guess, doubts = _guess_units(kind, names, {k: _column(rows, c) for k, c in mapping.items()}, mapping, table.comma_likely)
    if by_values and guess["guessed_from"] == "header":
        guess["guessed_from"] = "samples" if mapping else "default"
    doubts = {"columns": unsure, **doubts, "not_used": _not_used(kind, names, columns, mapping, fit)}
    if any(doubts.values()) and guess["guessed_from"] == "header":
        guess["guessed_from"] = "samples"
    return {
        "sheets": table.sheets,
        "sheet": table.sheet,
        "header_row": header_row,
        "columns": [
            {
                "index": c,
                "name": names[c] or get_column_letter(c + 1),
                "samples": [_show(v) for v in columns[c][:SAMPLES]],
                "currency": _currency(names[c], columns[c]),
            }
            for c in range(width)
            if names[c] or columns[c]
        ],
        "rows": len(body),
        "mapping": {f.name: mapping.get(f.name) for f in FIELDS[kind]},
        **guess,
        # "2x1250" in the thickness column also gives the width
        "fields": [
            {"name": f.name, "required": f.required and not (f.name == "width_mm" and sizes and "width_mm" not in mapping)}
            for f in FIELDS[kind]
        ],
        "doubts": [
            {"code": code, "columns": [names[c] or get_column_letter(c + 1) for c in sorted(set(cols))]}
            for code, cols in doubts.items()
            if cols
        ],
    }


def _column(rows: Iterable[list[Cell]], col: int) -> list[Cell]:
    return [r[col] for r in rows if col < len(r) and r[col] is not None]


def _check_count(rows: int, kind: str) -> None:
    if rows > MAX_ROWS and kind == "actual":
        text = f"The plan has more than {MAX_ROWS} lines, one for each order in each run. Import fewer days at once."
        raise ImportProblem("too_many_lines", text, limit=MAX_ROWS)
    if rows > MAX_ROWS:
        raise ImportProblem(
            "too_many_rows", f"The table has more than {MAX_ROWS} rows. Split the file or delete closed orders and empty coils.",
            limit=MAX_ROWS,
        )  # fmt: skip


def _holds_sizes(cells: Sequence[Cell]) -> bool:
    texts = [isinstance(c, str) and _split_size(c) is not None for c in cells]
    return bool(texts) and sum(texts) * 2 >= len(texts)


def _split_size(text: str) -> tuple[str, str] | None:
    m = SIZE_PAIR.fullmatch(text) if len(text) <= 60 else None
    return (m[1], m[2]) if m and all(_number_like(p) is not None for p in (m[1], m[2])) else None


def _fit(f: Field, name: str, cells: Sequence[Cell], weighed: bool) -> float:
    """Points for what is in the column: a "Width" full of names is probably not the width. `weighed` means that some column
    names a unit of weight."""
    tokens, units = _words(name)
    sizes = _holds_sizes(cells)
    if f.name == "thickness_mm" and {"coating", "paint", "zinc"} & set(tokens):
        return -100
    if f.name == "thickness_mm" and not sizes and _score(_phrases(SIZE), tokens) > _score(f.phrases, tokens):
        return -100
    if not f.required and _unusable(f, name):
        return -100
    if f.reader == "trim":
        amounts = sorted(v for c in cells if (v := _as_number(c)) is not None)
        unit = LENGTH[_last_unit(name, LENGTH) or "mm"]
        # no edge is that wide: it is the width of the coil, or the weight of the scrap
        too_wide = bool(amounts) and amounts[len(amounts) // 2] * unit >= 100
        if too_wide or _scrapped(name) or AROUND_TRIM & set(tokens):
            return -100
    if f.reader == "flag" and (units or any(_as_number(c) not in (None, 0, 1) for c in cells)):
        return -100  # how much is left over, not whether it was kept
    if f.name == "weight_kg" and tokens in LAST_RESORT:
        if sum(_plausible(f.reader, c) for c in cells) * 2 <= len(cells):
            return -100  # names or days
        if not {*WEIGHT, "ton"} & set(units) and (units or weighed):
            return -100  # where only another column says kg, these are more likely pieces, or a customer
        return 60 if _to_deliver(tokens) else 0
    if not cells:
        return -10
    if f.name == "customer" and {"po", "order", "ref", "part", "item"} & set(tokens):
        return -100  # the customer's number for something else
    if f.reader in ("identity", "name"):
        # only ids and grades such as 304 are numbers, and none of them has a unit: "ID (mm)" is the inner diameter
        numbers = all(_as_number(c) is not None for c in cells) and f.name in ("location", "finish", "customer")
        return -60 if units or all(isinstance(c, date) for c in cells) else -20 if numbers else 0
    ok = sum(_plausible(f.reader, c) for c in cells) / len(cells)
    if sizes and f.name in ("thickness_mm", "width_mm"):
        ok = 1
    if ok < 0.5 or (f.reader == "weight" and "gsm" in tokens):
        # "Type" may be the type of anything, "Rank" a number, and "Edge" say "Mill"
        return -100 if f.reader in ("order_kind", "priority", "trim", "flag") else -60
    if f.name == "price_per_kg" and COST & set(tokens) and not units and "unit" not in tokens:
        amounts = sorted(v for c in cells if (v := _as_number(c)) is not None)
        return -100 if amounts and amounts[len(amounts) // 2] >= 5000 else 0  # the cost of the whole coil
    still = OPEN if f in ORDER_FIELDS else OPEN | IN_STOCK
    if f.name == "consumed_kg" and tokens not in f.phrases and not USED_UP & set(tokens):
        return -100  # the weight of the scrap, of the strips or of the whole coil
    if _something_else(f, name):
        return -20
    if f.name == "weight_kg" and (still & set(tokens) or (f in ORDER_FIELDS and _to_deliver(tokens))):
        if WEIGHT.keys() & set(units) or {"weight", "gewicht", "restgewicht", "khoi", "trong"} & set(tokens):
            return 60
        # "Balance due" may be money, and "Open qty" next to "Weight (kg)" a number of coils
        rest = tuple(t for t in tokens if t not in still)
        return 60 if not weighed and (rest in f.phrases or "restmenge" in tokens) else 0
    return 5 if f.reader in ("day", "order_kind", "priority", "flag") else 0


def _to_deliver(tokens: Iterable[str]) -> bool:
    """The name says how much of an order is still open: that is to be cut, not all that was ordered."""
    words = set(tokens)
    return bool(OPEN & words) or ("giao" in words and bool(STILL_TO_DO & words)) or {"to", "ship"} <= words


def _something_else(f: Field, name: str) -> bool:
    """The name fits, but it probably means another weight, width or number than the one that is needed."""
    words = set(_words(name).tokens)
    if f.name == "weight_kg":
        others = (OTHER_WEIGHT | NOT_ORDERED) - {"ordered", "bestellte"} if f in ORDER_FIELDS else OTHER_WEIGHT
        return (bool(others & words) and not STILL_TO_DO & words) or {"toi", "da"} <= words
    if f.name == "strips":
        return (
            re.search(r"\b(per|je|pro|moi)\b|/", _fold(name)) is not None
            or {"cuon", "con"} <= words
            or bool({"kho", "ordered"} & words)
        )
    return f.name == "width_mm" and f in ORDER_FIELDS and (bool(PARENT & words) or "tôn" in name.lower())


def _scrapped(name: str) -> bool:
    """The name of a trim column says how much is scrapped, not how wide the edge is."""
    tokens, units = _words(name)
    words = set(tokens)
    if LENGTH.keys() & set(units):
        return False
    if "luong" in words and words & {"khoi", "trong"}:
        return True
    if "cong" in words:  # "gia công" is processing, "giá" the price
        words -= {"gia"}
    return bool(SCRAPPED & words) or (bool(MAYBE_SCRAPPED & words) and not PER_SIDE & words)


def _unusable(f: Field, name: str) -> CellProblem | None:
    """Why a column cannot be taken as it is, although its name fits the field."""
    tokens, units = _words(name)
    words = set(tokens)
    if f.reader in ("under", "over") and units:
        return CellProblem(
            "not_percent", "The tolerance must be in percent of the ordered weight. Convert the column, or do not choose it."
        )
    if f.reader == "trim" and ({*WEIGHT, "ton"} & set(units) or "%" in name):
        return CellProblem(
            "not_a_width", "This is how much is scrapped, not how wide the edge is. Choose the trim of one side, or nothing."
        )
    if f.reader == "trim" and BOTH_SIDES & words:
        return CellProblem(
            "both_sides", "This is the trim of both sides together. Write the trim of one side, or do not choose it."
        )
    if f.reader == "price" and not units and (TOTAL_WORDS | {"tri", "value", "wert"}) & words:
        return CellProblem(
            "whole_price", "This is the price of a whole coil. Write the price per kg, t or lb, or do not choose it."
        )
    if f.reader in ("weight", "strip_weight", "price") and any(FACTOR.fullmatch(t) for t in tokens):
        return CellProblem(
            "unclear_factor",
            "It is not clear what is counted in thousands here. Write the full numbers, or a unit such as kg, t or lb.",
        )
    if f.reader == "price" and CENTS & words:
        return CellProblem("in_cents", "This price is in cents. Write 0.45 instead of 45, or do not choose it.")
    return None


def _not_used(
    kind: str,
    names: Sequence[str],
    columns: Sequence[Sequence[Cell]],
    mapping: dict[str, int],
    fit: Callable[[Field, int], float],
) -> list[int]:
    """Columns with something the plan could use, but not in this form. A tolerance of the width is of no use anyway."""
    return [
        c
        for f in FIELDS[kind]
        if not f.required and f.name not in mapping
        for c, name in enumerate(names)
        if c not in mapping.values() and _name_score(f, name) >= 30
        and (
            _unusable(f, name)
            or (f.reader == "price" and COST & set(_words(name).tokens))
            or (f.reader == "trim" and _scrapped(name))
            or (_words(name).tokens in f.phrases and not set(_words(name).tokens) <= GENERAL and columns[c] and fit(f, c) == -100)
        )
        and not (f.reader in ("under", "over") and LENGTH.keys() & set(_words(name).units))
    ]  # fmt: skip


def _rivals(
    kind: str,
    names: Sequence[str],
    columns: Sequence[Sequence[Cell]],
    mapping: dict[str, int],
    fit: Callable[[Field, int], float],
) -> list[int]:
    """Columns that were chosen although another one fits as well, together with that other one."""
    out = []
    for f in FIELDS[kind]:
        if not f.required or f.name not in mapping:
            continue
        col = mapping[f.name]
        tokens, units = _words(names[col])
        points = _name_score(f, names[col]) + fit(f, col)
        for c, name in enumerate(names):
            words, score = _words(name), _name_score(f, name)
            if c in mapping.values() or not score or (words.tokens == tokens and words.units != units):
                continue  # the same name with another unit holds the same thing: "Weight (kg)" and "Weight (lb)"
            if abs(score + fit(f, c) - points) < 0.05:
                out += [col, c]
        free = {c: _words(name) for c, name in enumerate(names) if c not in mapping.values()}
        if f.name == "weight_kg" and f in ORDER_FIELDS and not _to_deliver(tokens):
            # all that was ordered, although another column may say how much of it is still open
            # ("Balance due" may be money and "Open qty" a number of coils, so they are not asked about)
            still = [
                c for c, w in free.items() if set(w.tokens) <= OPEN or w.tokens in LAST_RESORT or {"giao", "ship"} & set(w.tokens)
            ]
            still = [c for c in still if _to_deliver(free[c].tokens) and _amounts(free[c], columns[c])]
            out += [col, *still] if still else []
        if _something_else(f, names[col]):
            out.append(col)
        elif (
            f.name == "weight_kg"
            and tokens
            and (tokens not in f.phrases or tokens in LAST_RESORT)
            and (points < 100 or (tokens in LAST_RESORT and not units))
        ):
            # a name that is not known, or that says little
            others = [
                c
                for c, words in free.items()
                if WEIGHT.keys() & set(words.units)
                or (tokens in LAST_RESORT and RIVALS & set(words.tokens))
                # the codes of customers and a weight under a name that is not known are numbers without a unit as well
                or (tokens == ("khach", "dat") and not units and not words.units and fit(f, c) == 0)
            ]
            others = [c for c in others if fit(f, c) > -60 and free[c].tokens != tokens]
            out += [col, *others] if others else []
        elif f.name == "id" and tokens in WEAK_IDS:
            others = [c for c, name in enumerate(names) if c not in mapping.values() and _name_score(f, name) >= 50]
            others = [c for c in others if fit(f, c) >= 0]
            out += [col, *others] if others else []
    return out


def _amounts(name: Words, cells: Sequence[Cell]) -> bool:
    """Weights, as far as one can see: no days, no lengths and no pieces."""
    if set(name.units) - {*WEIGHT, "ton"} or {"pcs", "pieces", "stk", "coils", "cuon"} & set(name.tokens):
        return False
    return sum(_plausible("weight", c) for c in cells) * 2 > len(cells)


def _plausible(reader: str, cell: Cell) -> bool:
    folded = " ".join(re.findall(r"\w+", _fold(cell))) if isinstance(cell, str) else ""  # as `_choice` reads it
    match reader:
        case "day":
            if isinstance(cell, str):
                return bool(_date_parts(cell) or MONTHS.keys() & set(re.findall("[a-z]+", _fold(cell))) or "tháng" in cell)
            return isinstance(cell, date) or (isinstance(cell, int | float) and 20_000 < cell < 80_000)
        case "order_kind":
            return any(folded in words for words in KINDS.values())
        case "priority":
            return any(folded in words for words in PRIORITIES.values())
        case "flag":
            return isinstance(cell, bool) or _fold(_show(cell)) in YES | NO
        case "under" | "over" if isinstance(cell, str):
            return re.fullmatch(r"[±+/|;%\d., -]+", cell) is not None
    return isinstance(cell, int | float | Shown | Broken) or (isinstance(cell, str) and _number_like(cell) is not None)


def _guess_columns(
    kind: str, names: Sequence[str], columns: Sequence[Sequence[Cell]], mapping: dict[str, int], comma_likely: bool
) -> dict[str, int]:
    """Needed columns from their values alone, for files without names or with names in a language we do not know."""
    free = [c for c, cells in enumerate(columns) if cells and c not in mapping.values()]
    out: dict[str, int] = {}

    def take(name: str, candidates: Iterable[int]) -> None:
        if name not in mapping and (col := next((c for c in candidates if c not in out.values()), None)) is not None:
            out[name] = col

    units = {c: _last_unit(names[c], LENGTH) or _last_unit(names[c], WEIGHT) for c in free}
    readers = {c: "width" if units[c] in LENGTH else "weight" for c in free}
    decimal, _ = _guess_decimal(((names[c], readers[c], units[c] or "", columns[c]) for c in free), comma_likely)
    numbers: dict[int, list[float]] = {}
    for c in free:
        found = [_value(v, decimal) for v in columns[c]]
        if all(v is not None and v > 0 for v in found):
            numbers[c] = sorted(found)
    texts = [c for c in free if c not in numbers and not units[c] and not all(map(_is_date, columns[c]))]
    different = {c: len({_show(v) for v in columns[c]}) / len(columns[c]) for c in free}
    if kind == "actual":
        rest = sorted(texts, key=lambda c: different[c])
        take("coil", rest)
        take("order", rest[::-1])
        take("strips", (c for c in numbers if numbers[c][-1] <= 100 and all(v.is_integer() for v in numbers[c])))
        return out
    middle = {c: v[len(v) // 2] for c, v in numbers.items()}
    take("thickness_mm", (c for c in free if _holds_sizes(columns[c])))
    # an order number is a number too: in front of the others, and too large to count the rows
    numbered = [c for c in free[:1] if c in numbers and len(numbers) > 3 and not units[c] and numbers[c][0] >= 1000]
    take("id", (c for c in [*numbered, *texts] if different[c] == 1 and all(v.is_integer() for v in numbers.get(c, []))))
    # nearly every grade has a digit, names of customers have none
    take("grade", sorted(texts, key=lambda c: sum(bool(re.search(r"\d", _show(v))) for v in columns[c]) * 2 < len(columns[c])))
    # a column that names its unit goes first and is never used for anything else
    lengths = sorted((c for c in middle if units[c] is None or units[c] in LENGTH), key=lambda c: (units[c] is None, middle[c]))
    weights = sorted(
        (c for c in middle if units[c] not in LENGTH and "/" not in names[c]), key=lambda c: (units[c] is None, -middle[c])
    )
    take("thickness_mm", (c for c in lengths if middle[c] <= 26))
    take("weight_kg", (c for c in weights if units[c] or middle[c] >= 80))
    take("width_mm", (c for c in lengths if 10 <= middle[c] <= 2600))
    return out


def _is_date(cell: Cell) -> bool:
    return isinstance(cell, date) or (isinstance(cell, str) and _date_parts(cell) is not None)


def _as_number(cell: Cell) -> float | None:
    match cell:
        case bool():
            return None
        case int() | float():
            return float(cell)
        case Shown(value, _):
            return value
        case str():
            return _number_like(cell)
    return None


def _join_units(names: Sequence[str], mapping: dict[str, int], rows: Sequence[list[Cell]]) -> None:
    """Writes the units that stand in a column of their own, such as "ME" with KG and TO, behind the weights."""
    weight = mapping.get("weight_kg", mapping.get("consumed_kg"))
    if weight is None or (weight < len(names) and _words(names[weight]).units):
        return

    def is_unit(cell: Cell) -> bool:
        words = _words(f"({cell})") if isinstance(cell, str) else Words((), ())
        return not words.tokens and len(words.units) == 1 and (words.units[0] in WEIGHT or words.units[0] == "ton")

    def is_price(c: int) -> bool:
        return 0 <= c < len(names) and _name_score(PRICE, names[c]) >= 30 and not _words(names[c]).units

    found = []
    for c in range(max(map(len, rows), default=0)):
        tokens = _words(names[c]).tokens if c < len(names) else ()
        if c in mapping.values() or not (UNIT_COLUMN & set(tokens) or (c == weight + 1 and not tokens)):
            continue
        cells = [] if is_price(c) or is_price(c - 1) else _column(rows, c)  # "Price unit", or the unit behind "Price"
        if cells and sum(map(is_unit, cells)) * 2 >= len(cells):
            found.append(c)
    if not found:
        return
    col = min(found, key=lambda c: (c < weight, abs(c - weight)))  # the next one to the right
    for cells in rows:
        if max(col, weight) < len(cells) and isinstance(unit := cells[col], str):
            value = cells[weight]
            if isinstance(value, str) and _cell_unit(value, WEIGHT) is None:
                cells[weight] = f"{value} {unit}"
            elif isinstance(value, int | float) and not isinstance(value, bool):
                cells[weight] = Shown(float(value), unit)


def _guess_units(
    kind: str, names: Sequence[str], columns: dict[str, list[Cell]], mapping: dict[str, int], comma_likely: bool
) -> tuple[dict[str, Any], dict[str, list[int]]]:
    """Units, decimal sign and date order, and the columns that leave doubt about them. `guessed_from` names the weakest reason
    behind any of them."""
    sources = {"header"}
    doubts: dict[str, list[int]] = {"units": [], "decimal": [], "dates": [], "short_ton": []}

    def cells(name: str) -> list[Cell]:
        return columns.get(name, [])

    def guessed(name: str, values: list[float]) -> None:
        if name in mapping:
            sources.add("samples" if values else "default")
            doubts["units"].append(mapping[name])

    def named(name: str, table: dict[str, float]) -> str | None:
        """The unit in the column's name, else the one most cells carry."""
        if name not in mapping:
            return None
        if unit := _last_unit(names[mapping[name]], table):
            return unit
        carried = Counter(_cell_unit(c, table) for c in cells(name))
        unit, count = carried.most_common(1)[0] if carried else (None, 0)
        return unit if count * 2 > sum(carried.values()) else None

    weight_name = "consumed_kg" if kind == "actual" else "weight_kg"
    own = {n: named(n, LENGTH) for n in ("thickness_mm", "width_mm")} | {
        n: named(n, WEIGHT) for n in (weight_name, "price_per_kg")
    }
    option = {"cm": "mm", "m": "mm", "mil": "in"}  # `Reader` applies these itself
    thickness, width = (option.get(u, u) if (u := own[n]) else None for n in ("thickness_mm", "width_mm"))
    weight = {"cwt": "lb", "klb": "lb", "short ton": "lb", "ton": "t", "g": "kg", "100 kg": "kg"}.get(
        w := own[weight_name] or "", w
    ) or None

    pairs = [p for c in cells("thickness_mm") if isinstance(c, str) and (p := _split_size(c))]
    single = {n: [c for c in v if not (isinstance(c, str) and _split_size(c))] for n, v in columns.items()}
    units = {"width_mm": own["width_mm"] or thickness, "min_strip_kg": own[weight_name], "max_strip_kg": own[weight_name]} | {
        n: u for n, u in own.items() if n != "width_mm"
    }
    decimal, unsettled = _guess_decimal(
        [
            *((f.name, f.reader, units.get(f.name) or "", single[f.name]) for f in FIELDS[kind] if f.name in mapping),
            ("thickness_mm", "width", thickness or "", [part for p in pairs for part in p]),
        ],
        comma_likely,
    )
    if unsettled:
        sources.add("default")
        doubts["decimal"] = [mapping[n] for n in unsettled]

    def numbers(found: Iterable[Cell]) -> list[float]:
        return [v for c in found if (v := _value(c, decimal)) is not None]

    thick, wide, heavy, price = (numbers(single.get(n, ())) for n in ("thickness_mm", "width_mm", weight_name, "price_per_kg"))
    both = [sorted(v) for p in pairs if len(v := numbers(p)) == 2]
    thick += [v[0] for v in both]
    if "width_mm" not in mapping:
        wide = [v[1] for v in both]
    # Kilograms, decimal commas and accents go together with inches only for a thickness that no strip has in mm.
    foreign = decimal == "," or any(c.isalpha() and not c.isascii() for n in names for c in n)
    metric = (foreign or own[weight_name] in ("kg", "t", "g")) and (not thick or max(thick) >= 0.2)
    gauge = "thickness_mm" in mapping and _gauge_numbers(names[mapping["thickness_mm"]], cells("thickness_mm"))
    # steel over half an inch does not come in coils, so such a thickness must be millimetres
    inches = bool(wide) and max(wide) < 80 and (not thick or max(thick) <= 0.65 or gauge) and not metric
    fractions = any(
        isinstance(c, str) and FRACTION.search(_tidy_number(c)) for c in cells("width_mm") or [part for p in pairs for part in p]
    )
    if "width_mm" in mapping and width is None:
        guessed("width_mm", wide)
        width = "in" if fractions or thickness == "in" or (thickness is None and inches) else "mm"
    if "thickness_mm" in mapping and thickness is None:
        guessed("thickness_mm", thick)
        if width is None:  # one column holds both, or there is no width
            thickness = "in" if fractions or inches or (not wide and thick and max(thick) < 0.2 and not metric) else "mm"
        else:
            named_gauge = GAUGE & set(_words(names[mapping["thickness_mm"]]).tokens)
            thickness = "in" if width == "in" and (not thick or max(thick) <= 1 or named_gauge) else "mm"
    inch = width == "in" or (width is None and thickness == "in")
    if weight is None:
        guessed(weight_name, heavy)
        weight = "t" if heavy and max(heavy) < 80 else "lb" if inch else "kg"
        if weight == "t" and inch:
            doubts["short_ton"].append(mapping[weight_name])
    price_unit = {"klb": "lb", "short ton": "lb", "ton": "t", "g": "kg", "100 kg": "kg"}.get(
        p := own["price_per_kg"] or "", p
    ) or None
    if price_unit is None:
        guessed("price_per_kg", price)
        middle = sorted(price)[len(price) // 2] if price else 0
        if not price:
            price_unit = weight
        elif inch:
            price_unit = "lb" if middle < 5 else "cwt" if middle < 300 else "t"
        else:
            price_unit = "t" if 200 <= middle < 5000 else "kg"
    date_order, certain = _guess_date_order(cells("due"), inch)
    texts = sum(isinstance(c, str) and _date_parts(c) is not None for c in cells("due"))
    if texts and any(isinstance(c, date) for c in cells("due")):
        certain = False  # Excel turned some texts into dates, perhaps with day and month the wrong way round
    if not certain:
        sources.add("default")
        doubts["dates"].append(mapping["due"])
    guess = {
        "width_unit": width or thickness or ("in" if weight == "lb" else "mm"),
        "thickness_unit": thickness or width or ("in" if weight == "lb" else "mm"),
        "weight_unit": weight,
        "price_unit": price_unit,
        "decimal": decimal,
        "date_order": date_order,
        "guessed_from": next(s for s in ("default", "samples", "header") if s in sources),
    }
    return guess, doubts


def _gauge_numbers(name: str, cells: Sequence[Cell]) -> bool:
    """A column "Gauge" with nothing but whole numbers from 7 to 30 holds gauge numbers, not a thickness."""
    tokens, units = _words(name)
    values = [_as_number(re.sub(r" ?(ga|gauge|gage)\.?$", "", c, flags=re.I) if isinstance(c, str) else c) for c in cells]
    return bool(GAUGE & set(tokens)) and not units and bool(values) and all(v in range(7, 31) for v in values)


def _last_unit(name: str, table: dict[str, float]) -> str | None:
    """ "Width in mm" -> mm. "ton" is kept apart because it has two meanings."""
    return next((u for u in reversed(_words(name).units) if u in table or (u == "ton" and table is WEIGHT)), None)


def _cell_unit(cell: Cell, table: dict[str, float]) -> str | None:
    match cell:
        case Shown(_, unit):
            return _last_unit(f"({unit})", table)
        case str() if parts := _split_number(cell):
            return _last_unit(f"({parts[2]})", table)
    return None


# --- reading --------------------------------------------------------------------------------------------------------------


def read(data: bytes, filename: str, options: dict[str, Any]) -> dict[str, Any]:
    """Rows as `CoilRow`, `OrderRow` or `RunRow` dictionaries. Rows with errors are left out and listed."""
    try:
        opt = ReadOptions.model_validate(options)
    except ValidationError as e:
        where = [".".join(map(str, x["loc"])) for x in e.errors()]
        raise ImportProblem("bad_options", f"These import options are not valid: {', '.join(where)}.", fields=where) from e
    table = _load(data, opt.kind, opt.sheet)
    known = {f.name for f in FIELDS[opt.kind]}
    mapping = {k: c for k, c in opt.mapping.items() if c is not None}
    if (
        opt.mapping.keys() - known
        or not 0 <= opt.header_row <= len(table.rows)
        or any(not 0 <= c < MAX_COLUMNS for c in mapping.values())
    ):
        raise ImportProblem("bad_options", "The chosen columns or the row with the column names do not fit this file.")
    names, start = _heading(table, opt.header_row)
    body, blank, totals = _data_rows(table, start, names, opt.kind, mapping)
    _check_count(len(body), opt.kind)
    cells = [cells for _, cells in body]
    _join_units(names, mapping, cells)
    reader = Reader(opt, names, mapping, table.epoch, cells)
    errors = [*_missing_columns(opt, reader, cells), *reader.unclear_columns()]
    collect = _collect_runs if opt.kind == "actual" else _collect_rows
    rows = [] if errors else collect(opt.kind, body, reader, table, errors)
    hidden = {r for r, _ in body if r - 1 in table.hidden} - {e["row"] for e in errors} if rows else ()
    if (more := len(errors) - MAX_ERRORS) > 0:
        text = f"There are {more} more errors. Correct these first."
        errors[MAX_ERRORS:] = [_error(errors[MAX_ERRORS]["row"], "", "more_errors", text, "", count=more)]
    return {
        "rows": rows,
        "count": len(rows),
        "skipped_blank": blank,
        "skipped_totals": totals,
        "hidden_rows": len(hidden),
        "errors": errors,
    }


def _error(row: int, column: str, code: str, message: str, value: str, **params: str | float) -> dict[str, Any]:
    return {"row": row, "column": column, "code": code, "message": message, "value": value, "params": params}


def _missing_columns(opt: ReadOptions, reader: Reader, rows: list[list[Cell]]) -> Iterator[dict[str, Any]]:
    size = ("thickness_mm", "width_mm")
    one_for_both = any(name in reader.mapping and _holds_sizes(_column(rows, reader.mapping[name])) for name in size)
    for f in FIELDS[opt.kind]:
        if f.required and f.name not in reader.mapping and not (one_for_both and f.name in size):
            text = f"No column was chosen for {f.label}. Choose one, or add it to the file."
            yield _error(opt.header_row, f.name, "column_missing", text, "")


def _data_rows(
    table: Table, start: int, names: Sequence[str], kind: str, mapping: dict[str, int]
) -> tuple[list[tuple[int, list[Cell]]], int, list[dict[str, Any]]]:
    """(row number, cells) of the rows below the names, how many rows were skipped because the chosen columns are empty, and the
    lines with totals that were skipped. Repeated column names are not data either."""
    needed = [f.name for f in FIELDS[kind] if f.required and f.name in mapping]
    ids = [name for name in ("id", "coil", "order") if name in mapping]
    last = max((r for r, cells in enumerate(table.rows) if cells), default=-1)
    out = []
    totals = []
    blank = 0
    above = dict.fromkeys(".,", 0.0)  # weight of all rows so far, for each decimal sign that the file may have
    group = above.copy()  # the same since the last total
    for r in range(start, last + 1):
        cells = table.rows[r]
        have = {name: cells[c] for name, c in mapping.items() if c < len(cells) and cells[c] is not None}
        if not have:
            blank += 1
            continue
        weights = {d: _value(have.get("weight_kg"), d) or 0 for d in above}
        is_sum = any(w > 0 and min(abs(w - above[d]), abs(w - group[d])) <= 1e-4 * w for d, w in weights.items())
        label = next((c for c in cells if _is_total(c)), None)
        if any(name not in have for name in needed):
            # Without an id, or with the word in its place. If a number of coils stands there, the sum must be right and the rest
            # empty. Any other row has a gap and becomes an error.
            free = {name for name in needed if _is_total(have.get(name, label))}
            if label and (
                (free.issuperset(ids) and not {"thickness_mm", "width_mm"} <= have.keys())
                or (is_sum and free.issuperset(set(needed) - {*ids, "weight_kg"}))
            ):
                totals.append({"row": r + 1, "text": _show(label)})
                group = dict.fromkeys(group, 0.0)
                continue
            if r == last and is_sum and have.keys() == {"weight_kg"}:  # a sum without a word in front of it
                totals.append({"row": r + 1, "text": _show(have["weight_kg"])})
                continue
        elif names and [_show(c) for c in cells] == list(names[: len(cells)]):
            continue  # printed reports repeat the names on every page
        elif is_sum and _is_total(have.get("id")) and not re.search(r"\W\d+$", _show(have["id"])):
            # "Total S235" with every cell filled in, but not a coil "Sum 2" that weighs as much as "Sum 1"
            totals.append({"row": r + 1, "text": _show(have["id"])})
            group = dict.fromkeys(group, 0.0)
            continue
        for d, w in weights.items():
            above[d] += w
            group[d] += w
        out.append((r + 1, cells))
    return out, blank, totals


def _is_total(cell: Cell) -> bool:
    """ "Total", "Sub total", "Tổng cộng", "Summe S235", but not the companies "Công ty A" and "Tổng công ty B"."""
    if not isinstance(cell, str) or re.match(r"\w+[-_/.#]\d", cell):  # an id such as "SUM-001"
        return False
    tokens = _words(cell).tokens
    tokens = tokens[1:] if tokens[:1] in (("grand",), ("sub",)) else tokens
    return bool(tokens) and tokens[0] in TOTAL_WORDS and not {"ty", "cty"} & set(tokens[1:3])


# these can share a column: "2x1250", or a tolerance of ±10 %
PARTNER = {"thickness_mm": "width_mm", "width_mm": "thickness_mm", "over_pct": "under_pct"}


class Reader:
    """Turns single cells into values, with the options the user confirmed."""

    def __init__(
        self, opt: ReadOptions, names: Sequence[str], mapping: dict[str, int], epoch: datetime, rows: Sequence[list[Cell]]
    ):
        self.opt, self.names, self.mapping, self.epoch = opt, names, mapping, epoch
        main = "consumed_kg" if opt.kind == "actual" else "weight_kg"
        self.width_unit = self._column_unit("width_mm", opt.width_unit, LENGTH)
        self.thickness_unit = self._column_unit("thickness_mm", opt.thickness_unit, LENGTH)
        self.weight_unit = self._column_unit(main, opt.weight_unit, WEIGHT)
        self.price_unit = self._column_unit("price_per_kg", opt.price_unit, WEIGHT)
        self.side_units = {
            "edge_trim_mm": self._side_unit("edge_trim_mm", "width_mm", self.width_unit, LENGTH),
            "min_strip_kg": self._side_unit("min_strip_kg", main, self.weight_unit, WEIGHT),
            "max_strip_kg": self._side_unit("max_strip_kg", main, self.weight_unit, WEIGHT),
        }
        # nothing says that a 16 is really 16 mm: the column is called "Gauge", or the widths are in inches
        thick = mapping.get("thickness_mm")
        self.gauge = (
            thick is not None
            and self._named_unit("thickness_mm", LENGTH) is None
            and (
                _gauge_numbers(self._name("thickness_mm"), _column(rows, thick))
                or (self.thickness_unit, self.width_unit) == ("mm", "in")
            )
        )

    def column(self, name: str) -> str:
        """The column as the user knows it, for error messages."""
        col = self.mapping.get(name, self.mapping.get(PARTNER.get(name, "")))
        if col is None:
            return name
        return (self.names[col] if col < len(self.names) else "") or get_column_letter(col + 1)

    def _name(self, name: str) -> str:
        col = self.mapping.get(name)
        return self.names[col] if col is not None and col < len(self.names) else ""

    def _named_unit(self, name: str, table: dict[str, float]) -> str | None:
        return _last_unit(self._name(name), table)

    def _column_unit(self, name: str, option: str, table: dict[str, float]) -> str:
        """The option, unless the column's name has a unit that the options cannot express, such as cm."""
        unit = self._named_unit(name, table)
        choices = ("mm", "in") if table is LENGTH else ("kg", "t", "lb", "cwt") if name == "price_per_kg" else ("kg", "t", "lb")
        return unit if unit and unit != "ton" and unit not in choices else option

    def _side_unit(self, name: str, main: str, unit: str, table: dict[str, float]) -> str:
        """There is one option for all weights. A column named "Max coil (kg)" next to "Weight (t)" keeps its own unit."""
        own = self._named_unit(name, table)
        return own if own and own != self._named_unit(main, table) else unit

    def unclear_columns(self) -> Iterator[dict[str, Any]]:
        for f in FIELDS[self.opt.kind]:
            if e := _unusable(f, self._name(f.name)):
                yield _error(self.opt.header_row, self.column(f.name), e.code, e.message, self.column(f.name))
        for name, unit in (
            ("weight_kg", self.opt.weight_unit),
            ("consumed_kg", self.opt.weight_unit),
            ("price_per_kg", self.opt.price_unit),
        ):
            if unit == "t" and self._named_unit(name, WEIGHT) == "ton":
                try:
                    self._ton()
                except CellProblem as e:
                    yield _error(self.opt.header_row, self.column(name), e.code, e.message, self.column(name))

    def _ton(self) -> str:
        if self.opt.width_unit == "in":
            raise CellProblem(
                "ambiguous_unit",
                "'ton' can mean 2000 lb or 1000 kg. Write 'short ton' or 't' in the file, or give the weight in lb.",
            )
        return "t"

    # one method per kind of value; `Field.reader` names them

    def name(self, f: Field, cell: Cell) -> str:
        if isinstance(cell, date):
            raise CellProblem("id_is_date", "Excel turned this into a date. Format the column as text and type it again.")
        return _show(cell)

    def identity(self, f: Field, cell: Cell) -> str:
        if isinstance(cell, date):
            raise CellProblem("id_is_date", "Excel turned this id into a date. Format the column as text and type the id again.")
        text = _show(cell).removeprefix("'")  # marks a text in spreadsheets
        if (isinstance(cell, int | float) and abs(cell) >= 1e15) or re.fullmatch(r"\d([.,]\d+)?E\+?\d+", text, re.I):
            raise CellProblem(
                "id_shortened",
                "Excel shortened this long number, so digits are lost. Format the column as text and enter the id again.",
            )
        return re.sub(r"^(\d+)\.0+$", r"\1", text)  # 7300.0

    def width(self, f: Field, cell: Cell) -> float:
        return self._length(cell, self.width_unit)

    def thickness(self, f: Field, cell: Cell) -> float:
        if self.gauge and _as_number(cell) in range(7, 31) and _cell_unit(cell, LENGTH) is None:
            raise CellProblem(
                "gauge_number",
                "This looks like a gauge number, which means a different thickness for each metal. Write the thickness itself. "
                "If it is one, add its unit to the column name.",
            )
        return self._length(cell, self.thickness_unit)

    def trim(self, f: Field, cell: Cell) -> float:
        return self._length(cell, self.side_units[f.name])

    def _length(self, cell: Cell, unit: str) -> float:
        value, own = self._quantity(cell, LENGTH, "1250 or 1250 mm")
        unit = own or unit
        if unit != "in" and isinstance(cell, str) and "/" in _tidy_number(cell):
            raise CellProblem(
                "not_a_number", "Fractions are only read as inches. Write the number with decimals, or choose inches."
            )
        return _exact(value * LENGTH[unit])

    def weight(self, f: Field, cell: Cell) -> float:
        value, unit = self._quantity(cell, WEIGHT, "18500 or 18.5 t")
        return _exact(value * WEIGHT[unit or self.weight_unit])

    def strip_weight(self, f: Field, cell: Cell) -> float | None:
        value, unit = self._quantity(cell, WEIGHT, "3000 or 3 t")
        if value == 0 and f.name == "min_strip_kg":
            return None  # "at least 0" is no limit
        return _exact(value * WEIGHT[unit or self.side_units[f.name]])

    def price(self, f: Field, cell: Cell) -> float:
        value, unit = self._quantity(cell, WEIGHT, "0.92 or 920 EUR/t", money=True)
        return _exact(value / WEIGHT[unit or self.price_unit])

    def count(self, f: Field, cell: Cell) -> int:
        value, _ = self._quantity(
            re.sub(r"\s*(x|pcs|strips?|stk|băng|dải)\.?$", "", cell, flags=re.I) if isinstance(cell, str) else cell, {}, "3"
        )
        if not value.is_integer():
            raise CellProblem("not_a_whole_number", "This must be a whole number of strips, for example 3.")
        return int(value)

    def under(self, f: Field, cell: Cell) -> float:
        return self.tolerance(cell)[0]

    def over(self, f: Field, cell: Cell) -> float:
        return self.tolerance(cell)[1]

    def tolerance(self, cell: Cell) -> tuple[float, float]:
        """(under, over) in percent from "10", "10 %", "±10", "-10/+5"."""
        if not isinstance(cell, str):
            value = self._percent(cell)
            return abs(value), value
        text = _tidy_number(cell).replace(" ", "")
        if m := re.fullmatch(r"(?:±|\+/?-|-/?\+)([\d.,]+%?)", text):
            value = self._percent(m[1])
            return value, value
        if m := re.fullmatch(r"([+-]?)([\d.,]+)%?[/|;]([+-]?)([\d.,]+)(%?)", text):
            first, second = self._percent(m[2] + "%"), self._percent(m[4] + "%")
            signs = {m[1], m[3]} - {""}
            if (len(signs) == 0 and first != second) or (len(signs) == 1 and m[1] == m[3]):
                raise CellProblem("not_a_number", "It is not clear which number is under and which is over. Write -10/+5.")
            return (second, first) if m[1] == "+" or m[3] == "-" else (first, second)
        value = self._percent(text)
        return abs(value), value

    def _percent(self, cell: Cell) -> float:
        value, unit = self._quantity(cell, {"%": 1.0}, "10 or 10%")
        if unit is None and 0 < abs(value) < 1:
            raise CellProblem("percent_unclear", f"Write 10 for ten percent. If you mean {_show(value)} percent, add the % sign.")
        return value

    def day(self, f: Field, cell: Cell) -> date:
        example = "Write the date as 2026-12-31."
        number = (
            cell
            if isinstance(cell, int | float)
            else int(cell)
            if isinstance(cell, str) and re.fullmatch(r"\d{5}|\d{8}", cell)
            else None
        )
        found: date | None = None
        try:
            if isinstance(cell, datetime):
                found = cell.date()
            elif isinstance(cell, date):
                found = cell
            elif number is not None and not isinstance(cell, bool):
                if 19_000_000 < number < 22_000_000:  # 20261231
                    found = date(int(number) // 10_000, int(number) // 100 % 100, int(number) % 100)
                elif 20_000 < number < 80_000:  # days since 1900, what Excel stores for a date
                    found = from_excel(int(number), self.epoch).date()
            elif isinstance(cell, str) and (parts := _date_parts(cell)):
                found = self._ordered_date(parts)
            elif isinstance(cell, str):
                found = _spelled_date(cell)
        except ValueError:
            raise CellProblem(
                "bad_date", f"This date does not exist, or day and month are the other way round. {example}"
            ) from None
        if found is None:
            raise CellProblem("bad_date", f"This is not a date. {example}")
        if not 2000 <= found.year <= 2100:
            raise CellProblem("bad_date", f"The year {found.year} cannot be right. {example}")
        return found

    def _ordered_date(self, parts: tuple[int, int, int]) -> date:
        order = "ymd" if parts[0] > 31 else self.opt.date_order
        named = dict(zip(order, parts, strict=True))
        year = named["y"]
        return date(year + 2000 if year < 100 else year, named["m"], named["d"])

    def flag(self, f: Field, cell: Cell) -> bool:
        if isinstance(cell, bool):
            return cell
        word = " ".join(_words(_show(cell)).tokens) or _fold(_show(cell))
        if word in YES or word in ("✓", "✔"):
            return True
        if word in NO:
            return False
        raise CellProblem("bad_choice", "Write yes or no.", field=f.name)

    def order_kind(self, f: Field, cell: Cell) -> str:
        return self._choice(f, cell, KINDS, "Write order, or stock for a common width that may be cut from leftovers.")

    def priority(self, f: Field, cell: Cell) -> str:
        return self._choice(f, cell, PRIORITIES, "Write must, normal or low.")

    def _choice(self, f: Field, cell: Cell, choices: dict[str, set[str]], help_text: str) -> str:
        word = " ".join(re.findall(r"\w+", _fold(_show(cell))))
        for value, words in choices.items():
            if word in words:
                return value
        raise CellProblem("bad_choice", help_text, field=f.name)

    def _quantity(self, cell: Cell, units: dict[str, float], example: str, money: bool = False) -> tuple[float, str | None]:
        """(number, unit written in the cell or None)."""
        if isinstance(cell, bool | date):
            what = "a date" if isinstance(cell, date) else "yes or no"
            raise CellProblem(
                "not_a_number", f"Excel has {what} here. Format the column as a number and write for example {example}."
            )
        if isinstance(cell, int | float):
            return float(cell), None
        if isinstance(cell, Shown):
            return cell.value, self._own_unit(cell.unit, units, example, money)
        parts = _split_number(cell)
        if not parts or (parts[0] and not money):
            raise CellProblem("not_a_number", f"This is not a number. Write for example {example}.")
        before, core, after = parts
        value = _parse_core(core, self.opt.decimal)
        if value is None:
            other = "," if self.opt.decimal == "." else "."
            if _parse_core(core, other) is not None:
                sign = "comma" if self.opt.decimal == "," else "point"
                raise CellProblem(
                    "wrong_decimal", f"This does not fit a file with decimal {sign}. Correct the cell or change the decimal sign."
                )
            raise CellProblem("not_a_number", f"This is not a number. Write for example {example}.")
        return value, self._own_unit(f"{before} {after}", units, example, money)

    def _own_unit(self, text: str, units: dict[str, float], example: str, money: bool) -> str | None:
        text = text.strip(" .")
        if not text:
            return None
        if "%" in units and text == "%":
            return "%"
        words = _words(f"({text.replace('/', ' ')})")
        if {"ga", "gauge", "gage"} & set(words.tokens):
            raise CellProblem(
                "gauge_number", "A gauge number means a different thickness for each metal. Write the thickness itself."
            )
        if words.tokens or len(words.units) > 1 or not (words.units or money):
            raise CellProblem("not_a_number", f"'{text}' is not understood here. Write for example {example}.")
        if not words.units:
            return None
        unit = self._ton() if words.units[0] == "ton" and units is WEIGHT else words.units[0]
        if unit not in units:
            raise CellProblem("wrong_unit", f"The unit '{text}' does not fit here. Write for example {example}.", unit=text)
        return unit


def _exact(value: float) -> float:
    """Takes the binary dust off a conversion: 5.0625 in is 128.5875 mm, not 128.58749999999998."""
    return float(f"{value:.12g}")


def _spelled_date(text: str) -> date | None:
    """17 Dec 2026, Dec 17, 2026, 17. Dezember 2026, 17 tháng 12 năm 2026."""
    words = re.findall(r"[a-z]+|\d+", _fold(text))
    if "thang" in words and (n := [int(w) for w in words if w.isdigit()]) and len(n) == 3:
        return date(n[2], n[1], n[0])
    months = [MONTHS[w] for w in words if w in MONTHS]
    numbers = [int(w) for w in words if w.isdigit()][:2]
    if len(months) != 1 or len(numbers) != 2:
        return None
    day, year = numbers if numbers[0] < 32 else numbers[::-1]
    return date(year + 2000 if year < 100 else year, months[0], day)


class Line:
    """The values of one row, and the errors met on the way."""

    def __init__(self, row: int, cells: list[Cell], reader: Reader, table: Table, kind: str):
        self.row, self.cells, self.reader, self.kind = row, cells, reader, kind
        self.values: dict[str, Any] = {}
        self.errors: list[dict[str, Any]] = []
        for f in FIELDS[kind]:
            try:
                cell = self._cell(f, table)
                if cell is None:
                    if f.required:
                        raise CellProblem("missing", f"{f.label[0].upper()}{f.label[1:]} is missing.")
                    continue
                value = getattr(reader, f.reader)(f, cell)
                if value is not None:
                    self.values[f.name] = value
            except CellProblem as e:
                self.fail(f.name, e.code, e.message, **e.params)
        filled = [f.name for f in FIELDS[kind] if self.raw(f.name) is not None]
        if len(filled) == 1:
            self.errors = []
            self.fail(
                filled[0], "row_incomplete", "Only this cell is filled in. Complete the row, or delete it if it is a remark."
            )

    def raw(self, name: str) -> Cell:
        col = self.reader.mapping.get(name)
        cell = self.cells[col] if col is not None and col < len(self.cells) else None
        return None if isinstance(cell, str) and cell.casefold() in EMPTY_MARKS else cell

    def fail(self, name: str, code: str, message: str, **params: str | float) -> None:
        cell = self.raw(name if name in self.reader.mapping else PARTNER.get(name, name))
        self.errors.append(_error(self.row, self.reader.column(name), code, message, _show(cell), **params))

    def _cell(self, f: Field, table: Table) -> Cell:
        cell = self.raw(f.name)
        if f.name in ("thickness_mm", "width_mm"):
            cell = self._size_part(f.name, cell)
        elif f.name == "over_pct" and "over_pct" not in self.reader.mapping:
            cell = self._shared_tolerance()
        if isinstance(cell, Broken):
            if cell.code == "cell_error":
                raise CellProblem(cell.code, f"Excel shows the error {cell.text} here. Correct the formula, or type the value.")
            raise CellProblem(
                cell.code, "This formula was never calculated. Open the file in Excel, save it, and import it again."
            )
        if f.name in ("weight_kg", "strips") and cell is not None and (self.row - 1, self.reader.mapping[f.name]) in table.merged:
            raise CellProblem(
                "merged_number", "This cell is merged over several rows. Unmerge it and give every row its own number."
            )
        return cell

    def _size_part(self, name: str, cell: Cell) -> Cell:
        """Thickness or width out of a cell such as "2x1250", which may stand in either column."""
        other = self.raw("width_mm" if name == "thickness_mm" else "thickness_mm")
        own_column = name in self.reader.mapping
        source = cell if own_column else other
        parts = _split_size(source) if isinstance(source, str) else None
        if parts is None:
            if not own_column and source is not None:
                raise CellProblem("missing", "This cell gives only one number. Write thickness and width, for example 2x1250.")
            return cell
        units = [_words(f"({re.sub(r'[\d.,/ ]', ' ', p)})").units for p in parts]
        shared = next((u[0] for u in units if u), None)  # "2x1250 mm" means both
        numbers = [
            self.reader._quantity(p, LENGTH, "2x1250")[0] * LENGTH[u[0] if u else shared or "mm"]
            for p, u in zip(parts, units, strict=True)
        ]
        pick = (min if name == "thickness_mm" else max)((0, 1), key=lambda k: numbers[k])
        return parts[pick] if units[pick] or not shared else f"{parts[pick]} {shared}"

    def _shared_tolerance(self) -> Cell:
        """A column "Tolerance" with 10 or ±10 means both directions, "Under tolerance" with 10 only one."""
        cell = self.raw("under_pct")
        if "under_pct" not in self.values:  # empty, or reported already
            return None
        both = isinstance(cell, str) and re.search(r"[±/|;]", cell)
        one_sided = ONE_SIDED & set(_words(self.reader.column("under_pct")).tokens)
        return cell if both or not one_sided else None


def _collect_rows(
    kind: str, body: list[tuple[int, list[Cell]]], reader: Reader, table: Table, errors: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    model = CoilRow if kind == "coils" else OrderRow
    seen: dict[str, int] = {}
    rows = []
    for number, cells in body:
        line = Line(number, cells, reader, table, kind)
        key = line.values.get("id")
        if key in seen:
            what = "coil" if kind == "coils" else "order"
            hint = "" if kind == "coils" else " If it is another item of the same order, add its number, for example -2."
            text = f"This {what} id is already in row {seen[key]}. Every row needs its own id.{hint}"
            line.fail("id", "duplicate_id", text, other_row=seen[key])
        elif key:
            seen[key] = number
        row = None
        try:
            row = model.model_validate(line.values)
        except ValidationError as e:
            for problem in e.errors():
                name = str(problem["loc"][0]) if problem["loc"] else "max_strip_kg"
                if problem["type"] != "missing":  # those are reported already
                    code, text, params = _explain(problem, name, line.values.get(name))
                    line.fail(name, code, text, **params)
        if row and not line.errors:
            rows.append(row.model_dump(mode="json"))
        errors += line.errors
    return rows


def _explain(problem: Any, name: str, value: Any) -> tuple[str, str, dict[str, str | float]]:
    """A pydantic error in the words of somebody who fills in spreadsheets, as (code, message, params)."""
    kind, limits = problem["type"], problem.get("ctx", {})
    if kind == "string_too_long":
        most = limits["max_length"]
        return "too_long", f"This text is longer than the {most} characters allowed. Shorten it.", {"most": most}
    if kind in ("greater_than", "greater_than_equal"):
        hint = {
            "price_per_kg": " Leave the cell empty to use the price from the line settings.",
            "max_strip_kg": " Leave the cell empty if there is no limit.",
        }.get(name, "")
        if kind == "greater_than":
            return "out_of_range", f"This must be more than {limits['gt']:g}.{hint}", {"limit": "above", "above": limits["gt"]}
        return "out_of_range", f"This must be at least {limits['ge']:g}.{hint}", {"limit": "least", "least": limits["ge"]}
    if kind == "less_than_equal":
        most = limits["le"]
        units = {"_mm": " mm", "_kg": " kg", "_pct": " %"}
        ending = "_price" if name == "price_per_kg" else next((e for e in units if name.endswith(e)), "")
        unit = units.get(ending, " per kg" if ending else "")
        hint = " A gauge number must be written as a thickness." if name == "thickness_mm" else ""
        return (
            "out_of_range",
            f"This is read as {_in_words(value)}{unit}, but at most {_in_words(most)}{unit} is possible. "
            f"Check the number and its unit.{hint}",
            {"limit": "most", f"value{ending}": value, f"most{ending}": most},
        )
    if kind == "value_error":
        return "limits_crossed", "The lightest strip coil allowed is heavier than the heaviest. Correct one of the two.", {}
    return "not_valid", f"This value is not valid: {problem['msg']}.", {}


@dataclass
class _Run:
    """Lines of one pass of one coil."""

    first_row: int
    strips: dict[str, int] = field(default_factory=dict)
    said: dict[str, tuple[Any, int]] = field(default_factory=dict)  # what a line said about the whole run, and in which row
    broken: int | None = None  # row of the first line with an error


def _collect_runs(
    kind: str, body: list[tuple[int, list[Cell]]], reader: Reader, table: Table, errors: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Lines with the same run and coil make one run. Some shops count the passes of each coil from 1, so the run number alone is
    not enough."""
    numbered = "run" in reader.mapping and any(
        reader.mapping["run"] < len(c) and c[reader.mapping["run"]] is not None for _, c in body
    )
    runs: dict[tuple[str, str], _Run] = {}
    for number, cells in body:
        line = Line(number, cells, reader, table, kind)
        v = line.values
        if numbered and "run" not in v and not line.errors:
            line.fail("run", "missing", "The run number is missing. Write it in every line.")
        run = runs.setdefault((v.get("run", ""), v["coil"]), _Run(number)) if "coil" in v else None
        if run:
            for name in ("consumed_kg", "keep_remnant"):
                if name in v:
                    said, row = run.said.setdefault(name, (v[name], number))
                    if said != v[name]:
                        text = f"Row {row} says something else about the same run. Write the same in all lines of a run."
                        line.fail(name, "contradiction", text, other_row=row)
            if "order" in v and "strips" in v:
                run.strips[v["order"]] = run.strips.get(v["order"], 0) + v["strips"]
            if line.errors and run.broken is None:
                run.broken = number
        errors += line.errors
    rows = []
    for (name, coil), run in runs.items():
        values = {"coil": coil, "strips": [{"order": o, "count": n} for o, n in run.strips.items()]}
        values |= {k: said for k, (said, _) in run.said.items()}
        label = f"Run {name} of coil {coil}" if name else f"The run of coil {coil}"
        if run.broken is not None:
            text = f"{label} is left out because of the error in row {run.broken}."
            errors.append(_error(run.first_row, reader.column("coil"), "run_left_out", text, coil, other_row=run.broken))
            continue
        try:
            rows.append(RunRow.model_validate(values).model_dump(mode="json"))
        except ValidationError as e:
            for problem in e.errors():
                where = str(problem["loc"][0])
                shown = {"strips": max(run.strips.values(), default=0)}.get(where, values.get(where))
                code, text, params = _explain(problem, "" if where == "strips" else where, shown)
                errors.append(_error(run.first_row, reader.column(where), code, f"{label}: {text}", _show(shown), **params))
    errors.sort(key=lambda e: e["row"])
    return rows


# --- template -------------------------------------------------------------------------------------------------------------


EXAMPLES: dict[str, dict[str, Any]] = {
    "coils": {
        "id": ("EXAMPLE-1", "VÍ DỤ-1"), "grade": "S235JR", "thickness_mm": {"mm": 2, "in": 0.0787},
        "width_mm": {"mm": 1250, "in": 49.25},
        "weight_kg": {"kg": 18500, "t": 18.5, "lb": 40800}, "price_per_kg": {"kg": 0.95, "t": 950, "lb": 0.43},
        "edge_trim_mm": {"mm": 6.5, "in": 0.25}, "finish": ("pickled", "tẩy gỉ"), "location": "A12",
    },
    "orders": {
        "id": ("EXAMPLE-1", "VÍ DỤ-1"), "customer": ("Example customer", "Công ty Ví Dụ"), "grade": "S235JR",
        "thickness_mm": {"mm": 2, "in": 0.0787}, "width_mm": {"mm": 148.5, "in": 5.875},
        "weight_kg": {"kg": 5000, "t": 5, "lb": 11000},
        "under_pct": 10, "over_pct": 10, "min_strip_kg": {"kg": 500, "t": 0.5, "lb": 1100},
        "max_strip_kg": {"kg": 2500, "t": 2.5, "lb": 5500}, "finish": ("pickled", "tẩy gỉ"), "due": date(2026, 12, 31),
        "kind": ("order", "đơn hàng"), "priority": ("normal", "bình thường"),
    },
    "actual": {
        "run": 1, "coil": ("EXAMPLE-1", "VÍ DỤ-1"), "order": ("EXAMPLE-1", "VÍ DỤ-1"), "strips": 8,
        "consumed_kg": {"kg": 18500, "t": 18.5, "lb": 40800}, "keep_remnant": ("no", "không"),
    },
}  # fmt: skip
LISTS = {
    "kind": (("order", "stock"), ("đơn hàng", "cắt sẵn")),
    "priority": (("must", "normal", "low"), ("phải giao", "bình thường", "giao sau")),
    "keep_remnant": (("yes", "no"), ("có", "không")),
}
NOTES: dict[str, tuple[str, str]] = {
    "coils.id": ("Your number for the coil. Every coil has its own; it is printed as a barcode on the slit ticket.",
                 "Mã cuộn trong kho. Mỗi cuộn phải có một mã riêng. Mã này được in thành mã vạch trên phiếu xả băng."),
    "grade": ("Orders are only cut from coils of the same grade, unless a substitution is allowed in the rules.",
              "Đơn hàng chỉ được cắt từ cuộn cùng mác thép, trừ khi mục Ràng buộc sản xuất cho phép dùng mác khác."),
    "thickness_mm": ("Nominal thickness, not a gauge number.", "Độ dày danh nghĩa. Không ghi số hiệu độ dày kiểu Mỹ (gauge)."),
    "coils.width_mm": ("Full width of the coil, before the edges are trimmed.", "Khổ của cả cuộn, khi chưa xén biên."),
    "coils.weight_kg": ("Weight of the coil as it stands in the warehouse.", "Khối lượng hiện tại của cuộn trong kho."),
    "price_per_kg": ("What the metal costs, in the currency of the line. Empty: the price from the line settings.",
                     "Giá mua thép của cuộn này, theo loại tiền của lô. Để trống thì lấy giá trong mục Ràng buộc sản xuất."),
    "edge_trim_mm": ("Scrap edge needed on each side of this coil. Empty: the value from the line rules.",
                     "Bề rộng phải xén bỏ ở mỗi bên của cuộn này. Để trống thì lấy theo mục Ràng buộc sản xuất của lô."),
    "coils.finish": ("Pickled, oiled, galvanised and so on. Empty: any finish will do.",
                     "Ví dụ tẩy gỉ, phủ dầu, mạ kẽm. Để trống thì cuộn này được dùng cho mọi đơn, dù đơn đòi bề mặt nào."),
    "orders.finish": ("Pickled, oiled, galvanised and so on. Empty: any finish will do.",
                      "Ví dụ tẩy gỉ, phủ dầu, mạ kẽm. Để trống thì bề mặt nào cũng được."),
    "location": ("Where the coil stands; printed on the slit ticket.", "Chỗ để cuộn trong kho, được in trên phiếu xả băng."),
    "orders.id": ("Your order number. Every row needs its own, so add the item number if an order has several widths.",
                  "Mã đơn hàng. Mỗi dòng phải có một mã riêng. Nếu một đơn có nhiều khổ, hãy thêm số thứ tự vào sau mã."),
    "customer": ("Printed on the slit ticket.", "Được in trên phiếu xả băng."),
    "orders.width_mm": ("Width of one finished strip.", "Khổ của một băng sau khi cắt."),
    "orders.weight_kg": (
        "Total weight ordered, all strip coils together.",
        "Tổng khối lượng khách đặt, gồm tất cả các cuộn băng.",
    ),
    "under_pct": ("How much less the customer accepts, in percent. Empty: the value from the line rules.",
                  "Khách chấp nhận giao thiếu bao nhiêu phần trăm. Để trống thì lấy theo mục Ràng buộc sản xuất của lô."),
    "over_pct": ("How much more the customer accepts, in percent. Empty: the value from the line rules.",
                 "Khách chấp nhận giao thừa bao nhiêu phần trăm. Để trống thì lấy theo mục Ràng buộc sản xuất của lô."),
    "min_strip_kg": ("Lightest strip coil the customer takes. Empty: no limit.",
                     "Khách không nhận cuộn băng nhẹ hơn mức này. Để trống thì không giới hạn."),
    "max_strip_kg": ("Heaviest strip coil the customer takes. Longer runs are cut across. Empty: no limit.",
                     "Khách không nhận cuộn băng nặng hơn mức này. Nếu nặng hơn, băng sẽ được cắt ngang thành nhiều cuộn. "
                     "Để trống thì không giới hạn."),
    "due": ("Delivery date. Empty: no date.", "Ngày phải giao hàng. Để trống nếu chưa có ngày."),
    "kind": ("'order' for a customer order. 'stock' for a common width that may be cut to use up leftover width.",
             "Ghi 'đơn hàng' cho đơn của khách. Ghi 'cắt sẵn' cho khổ hay dùng, có thể cắt thêm để tận dụng phần khổ còn thừa."),
    "priority": ("'must' orders come first when metal is short, 'low' ones last. Empty: normal.",
                 "Khi thiếu thép, đơn 'phải giao' được ưu tiên giao đủ, đơn 'giao sau' chịu thiếu trước. "
                 "Để trống thì coi là bình thường."),
    "run": ("Number of the pass through the slitter. Without it, all lines of a coil count as one run.",
            "Số thứ tự lần xả. Nếu để trống, mọi dòng của cùng một cuộn được tính là một lần xả."),
    "coil": ("The coil that was slit, written as in the coil list.", "Mã cuộn đã xả, ghi giống như trong danh sách cuộn."),
    "order": ("The order the strips were for. One line per run and order.",
              "Mã đơn hàng của các băng này. Mỗi đơn trong mỗi lần xả ghi một dòng."),
    "strips": ("How many strips of this order lay side by side.", "Số băng của đơn này nằm cạnh nhau theo bề ngang cuộn. "
               "Nếu có cắt ngang thành nhiều cuộn băng thì mỗi băng vẫn chỉ đếm là một."),
    "consumed_kg": ("Weight run through the slitter in this run, without head and tail. The full weight of the coil, or an empty "
                    "cell, means the whole coil.",
                    "Khối lượng đã dùng trong lần xả này, không kể đầu và đuôi cuộn. "
                    "Nếu dùng cả cuộn thì ghi khối lượng của cả cuộn hoặc để trống."),
    "keep_remnant": ("'yes' if the leftover width went back to stock, 'no' if it was scrapped.",
                     "Ghi 'có' nếu phần khổ còn thừa được nhập kho, 'không' nếu bỏ làm phế liệu."),
}  # fmt: skip
SHEET_NAMES = {"coils": ("Coils", "Cuộn"), "orders": ("Orders", "Đơn hàng"), "actual": ("Plan that was run", "Thực tế đã cắt")}
TEMPLATE_ROWS = 1000  # rows with drop-down lists


def template(kind: str, width_unit: str, weight_unit: str, lang: str) -> bytes:
    """An import file with the right column names, one example row and a sheet that explains every column."""
    if kind not in FIELDS or width_unit not in ("mm", "in") or weight_unit not in ("kg", "t", "lb"):
        raise ImportProblem("bad_options", "There is no such template.")
    vi = int(lang == "vi")
    book = Workbook()
    ws = book.active
    ws.title = SHEET_NAMES[kind][vi]
    notes = book.create_sheet(("Notes", "Hướng dẫn")[vi])
    intro = (
        "Write one row for each {}. Delete the example row. Columns marked 'yes' must be filled in, the others may stay empty.",
        "Mỗi {} ghi một dòng. Hãy xóa dòng ví dụ trước khi nhập. Trong bảng dưới đây, cột nào ghi 'có' ở mục Bắt buộc "
        "thì phải điền, các cột khác có thể để trống.",
    )[vi].format(
        {
            "coils": ("coil", "cuộn"),
            "orders": ("order item", "đơn hàng"),
            "actual": ("run and order", "đơn hàng trong một lần xả"),
        }[kind][vi]
    )
    notes.append([intro])
    notes.append([])
    notes.append([("Column", "Needed", "What to write"), ("Cột", "Bắt buộc", "Cách ghi")][vi])
    head, soft = PatternFill("solid", start_color="0B6E6E"), PatternFill("solid", start_color="E2EEEE")
    for col, f in enumerate(FIELDS[kind], 1):
        name = _template_name(f, vi, width_unit, weight_unit)
        letter = get_column_letter(col)
        cell = ws.cell(1, col, name)
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), head
        cell.alignment = Alignment(wrap_text=True, vertical="center")
        note = (NOTES.get(f"{kind}.{f.name}") or NOTES[f.name])[vi]
        cell.comment = Comment(note, "Coilmin", width=280, height=90)
        example = EXAMPLES[kind][f.name]
        if isinstance(example, dict):
            example = example[width_unit if f.name.endswith("_mm") else weight_unit]
        elif isinstance(example, tuple):
            example = example[vi]
        shown = ws.cell(2, col, example)
        shown.font = Font(italic=True, color="55636F")
        # as text, so that Excel leaves ids such as 00123 or 12-5 alone
        shape = "@" if f.reader == "identity" and f.name != "run" else "yyyy-mm-dd" if f.reader == "day" else "General"
        ws.column_dimensions[letter].number_format = shown.number_format = shape
        ws.column_dimensions[letter].width = max(12, min(24, len(name) + 3))
        if f.name in LISTS:
            choices = LISTS[f.name][vi]
            rule = DataValidation("list", formula1=f'"{",".join(choices)}"', allow_blank=True, showErrorMessage=True)
            rule.errorTitle, rule.error = name[:32], ("Choose: ", "Hãy chọn: ")[vi] + ", ".join(choices)
            rule.add(f"{letter}2:{letter}{TEMPLATE_ROWS}")
            ws.add_data_validation(rule)
        notes.append([name, (("yes", "no"), ("có", "không"))[vi][not f.required], note])
    ws.row_dimensions[1].height = 32
    ws.freeze_panes = "A2"
    ws.page_setup.orientation, ws.page_setup.fitToHeight = "landscape", 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = "1:1"
    notes["A1"].font = Font(bold=True)
    for cell in notes[3]:
        cell.font, cell.fill = Font(bold=True), soft
    for letter, width in (("A", 30), ("B", 12), ("C", 95)):
        notes.column_dimensions[letter].width = width
    for row in notes.iter_rows(min_row=4):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _template_name(f: Field, vi: int, width_unit: str, weight_unit: str) -> str:
    name = (f.en, f.vi)[vi]
    if f.reader == "price":
        return f"{name} {weight_unit}"
    if f.name.endswith("_pct"):
        return f"{name} (%)"
    return f"{name} ({width_unit if f.name.endswith('_mm') else weight_unit})" if f.name.endswith(("_mm", "_kg")) else name
