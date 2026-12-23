"""Slit tickets. The pages are checked as drawn: every text is recorded with its place and size."""

import re
from dataclasses import dataclass
from itertools import combinations

import pytest
from coilmin.domain import Band, CoilRow, Constraints, OrderRow, RunRow, Settings
from coilmin.quick import check
from coilmin_server import tickets
from coilmin_server.tickets import tickets_pdf
from reportlab.pdfbase.pdfmetrics import getFont, stringWidth
from reportlab.pdfgen.canvas import Canvas

LONG_NAME = "Công ty Cổ phần Thép và Thiết bị Công nghiệp Nguyễn Hoàng Phượng Vỹ (Chi nhánh Đồng Nai)"
WIDE_OPEN = [Band(max_thickness_mm=None, edge_trim_mm=5, max_cuts=200, min_strip_mm=5)]


@dataclass(frozen=True)
class Text:
    page: int
    x0: float
    x1: float
    y: float
    size: float
    text: str

    def touches(self, other):
        # capitals reach 0.7 of the size above the line, tails 0.2 below it
        return (
            self.page == other.page
            and self.x0 < other.x1 - 0.2
            and other.x0 < self.x1 - 0.2
            and self.y - 0.2 * self.size < other.y + 0.7 * other.size
            and other.y - 0.2 * other.size < self.y + 0.7 * self.size
        )


@pytest.fixture
def drawn(monkeypatch):
    """Make a PDF and return its texts, page by page."""
    texts = []

    class Recorder(Canvas):
        def note(self, x, y, text, share):
            width = stringWidth(text, self._fontname, self._fontsize)
            texts.append(Text(self.getPageNumber(), x - share * width, x + (1 - share) * width, y, self._fontsize, text))

        def drawString(self, x, y, text, *a, **k):
            self.note(x, y, text, 0)
            super().drawString(x, y, text, *a, **k)

        def drawRightString(self, x, y, text, *a, **k):
            self.note(x, y, text, 1)
            super().drawRightString(x, y, text, *a, **k)

        def drawCentredString(self, x, y, text, *a, **k):
            self.note(x, y, text, 0.5)
            super().drawCentredString(x, y, text, *a, **k)

    monkeypatch.setattr(tickets, "Canvas", Recorder)

    def make(view, settings, lang="en", paper="a4", title="Week 51 - Plan 3"):
        texts.clear()
        data = tickets_pdf(view, settings, title, lang, paper)
        assert data.startswith(b"%PDF-")
        pages = max((t.page for t in texts), default=0)
        assert len(re.findall(rb"/Type\s*/Page\b", data)) == pages
        return [[t for t in texts if t.page == p] for p in range(1, pages + 1)]

    return make


def plan(coils, orders, runs, **settings):
    s = Settings(**settings)
    coils = [
        CoilRow(**{"grade": "S235JR", "thickness_mm": 2, "width_mm": 1250, "weight_kg": 10000, "location": "A12"} | c)
        for c in coils
    ]
    orders = [OrderRow(**{"grade": "S235JR", "thickness_mm": 2, "width_mm": 200, "weight_kg": 5000} | o) for o in orders]
    rows = [RunRow(coil=c, strips=[{"order": o, "count": n} for o, n in strips], **more) for c, strips, more in runs]
    return check(s, coils, orders, Constraints(), rows)["view"], s


def words(page):
    return " | ".join(t.text for t in page)


def test_a_ticket_tells_the_operator_everything(drawn):
    view, s = plan(
        [{"id": "C26248"}],
        [{"id": "SO-1", "customer": "Tube works", "width_mm": 354}, {"id": "SO-2", "customer": "Shelving Co", "width_mm": 87.5}],
        [("C26248", [("SO-1", 2), ("SO-2", 6)], {})],
    )
    (page,) = drawn(view, s)
    text = words(page)
    for wanted in (
        "C26248",
        "S235JR",
        "2.00 mm",
        "1,250 mm",
        "10,000 kg",
        "A12",
        "Page 1 of 1",
        "Use the whole coil: ",
        "Reference edge = 0",
        "Week 51 - Plan 3",
    ):
        assert wanted in text, wanted
    lines = {}
    for t in page:
        lines.setdefault(round(t.y), []).append(t.text)
    row = next(r for r in lines.values() if "SO-2" in r)
    edge = (1250 - 2 * 354 - 6 * 87.5) / 2
    first = edge + 2 * 354
    each = view["runs"][0]["consumed_kg"] * 87.5 / 1250
    assert row == [f"{v:,.1f}" for v in (87.5, first, first + 87.5)] + ["3", "SO-2", "Shelving Co", f"{each:,.0f}", "1"]
    assert sum("Edge trim" in r for r in lines.values()) == 2
    assert {"1", "2", "3", "4", "5", "6", "7", "8"} <= {t.text for t in page if t.size >= 13}


def test_inch_positions_have_four_decimals_and_lengths_are_feet(drawn):
    view, s = plan(
        [{"id": "C1", "width_mm": 1219.2}],
        [{"id": "A", "width_mm": 127}],
        [("C1", [("A", 9)], {})],
        width_unit="in",
        weight_unit="lb",
    )
    (page,) = drawn(view, s, paper="letter")
    edge = (48 - 45) / 2
    for k in range(10):
        assert f"{edge + 5 * k:.4f}" in words(page)
    assert "48.0000 in" in words(page)
    assert re.search(r"about [\d,]+ ft", words(page))
    assert not re.search(r"\bmm\b|\bkg\b", words(page))


def test_what_to_do_with_the_rest_of_the_coil(drawn):
    coils = [{"id": "C1", "weight_kg": 20000}, {"id": "C2"}]
    orders = [{"id": "A", "weight_kg": 40000}, {"id": "B", "width_mm": 300, "weight_kg": 40000}]
    runs = [
        ("C1", [("A", 6)], {"consumed_kg": 6000}),
        ("C1", [("A", 6)], {"consumed_kg": 5000}),
        ("C2", [("A", 6)], {}),
        ("C1", [("B", 4)], {"consumed_kg": 4000}),
    ]
    view, s = plan(coils, orders, runs, max_runs_per_coil=4, max_edge_mm=None)
    pages = [words(p) for p in drawn(view, s)]
    assert "Use only 6,000 kg of this coil" in pages[0] and "run 2 goes on with it" in pages[0]
    assert "Keep the rest for run 4" in pages[1]
    assert "Nothing goes back to stock" in pages[2]
    assert re.search(r"Back to stock: 4,\d{3} kg", pages[3])
    assert [("Same setup as previous run" in p, "New setup" in p) for p in pages] == [
        (False, True),
        (True, False),
        (True, False),
        (False, True),
    ]


def test_the_same_knives_with_another_cut_for_scrap_are_not_called_the_same(drawn):
    orders = [{"id": "A", "weight_kg": 40000}]
    coils = [
        {"id": "C1", "width_mm": 1220},
        {"id": "C2", "width_mm": 1500},
        {"id": "C3", "width_mm": 1500},
        {"id": "C4", "width_mm": 1220},
    ]
    view, s = plan(coils, orders, [(c["id"], [("A", 6)], {}) for c in coils], max_edge_mm=30)
    assert [r["setup"] for r in view["runs"]] == [1, 1, 1, 1]
    pages = [words(p) for p in drawn(view, s)]
    assert ["Scrap strip" in p for p in pages] == [False, True, True, False]
    assert ["Same setup as previous run" in p for p in pages] == [False, False, True, True]
    assert "Same setup, but set the | cut for the scrap strip" in pages[1]


def test_leftover_width_and_scrap_strip(drawn):
    orders = [{"id": "A", "weight_kg": 9000}]
    kept, s = plan([{"id": "C1"}], orders, [("C1", [("A", 3)], {"keep_remnant": True})])
    text = words(drawn(kept, s)[0])
    assert "Leftover, back to stock" in text and "Leftover width back to stock: " in text
    assert "Nothing goes back" not in text
    scrap, s = plan([{"id": "C1"}], orders, [("C1", [("A", 3)], {})])
    text = words(drawn(scrap, s)[0])
    assert "Scrap strip" in text and "Leftover" not in text


def test_an_uncut_coil_and_lengths(drawn):
    orders = [{"id": "A", "width_mm": 1250, "weight_kg": 10000, "max_strip_kg": 3500}]
    view, s = plan([{"id": "C1"}], orders, [("C1", [("A", 1)], {})])
    assert view["runs"][0]["segments"] == 3
    text = words(drawn(view, s)[0])
    assert "Edge trim" not in text
    assert "Cut across into 3 equal lengths of about" in text


def test_a_run_that_breaks_a_rule_says_stop(drawn):
    view, s = plan(
        [{"id": "C1"}, {"id": "C2"}],
        [{"id": "A", "width_mm": 700, "weight_kg": 30000}],
        [("C1", [("A", 2)], {}), ("C2", [("A", 1)], {})],
    )
    bad, fine = drawn(view, s)
    assert "Do not cut." in words(bad)
    assert "Do not cut." not in words(fine)


@pytest.mark.parametrize("paper", ["a4", "letter"])
@pytest.mark.parametrize(
    ("lang", "width", "weight"), [("en", "mm", "kg"), ("vi", "mm", "t"), ("en", "in", "lb"), ("vi", "in", "lb")]
)
def test_nothing_overlaps_or_leaves_the_page(drawn, paper, lang, width, weight):
    ids = ["SO-2026-000731-B/17", "4500012345-00010-REV.C", "Đơn hàng số ộ ẫ ử 12", "W" * 80, "A"]
    coils = [
        {"id": "HP-2026-12-000451-A/7731-LONG-COIL-ID", "grade": "S355MC EN 10149-2 pickled and oiled", "location": "Hall 7, row 12, place 4"},
        {"id": "Cuộn-Đặc-biệt-ộ", "width_mm": 1524}, {"id": "W" * 80, "location": LONG_NAME}, {"id": "C9", "weight_kg": 32123.4}, {"id": "C10"},
    ]  # fmt: skip
    orders = [
        {"id": i, "customer": LONG_NAME if k % 2 else "ACME", "width_mm": 38.125, "max_strip_kg": 100} for k, i in enumerate(ids)
    ]
    orders[0]["grade"] = orders[1]["grade"] = coils[0]["grade"]
    orders += [{"id": "wide", "width_mm": 1111.125, "customer": LONG_NAME}, {"id": "thin", "width_mm": 11, "customer": "ACME"}]
    runs = [
        (coils[0]["id"], [(ids[0], 15), (ids[1], 15)], {}),
        (coils[1]["id"], [(i, 6) for i in ids], {"keep_remnant": True}),
        (coils[2]["id"], [("wide", 1)], {"consumed_kg": 4000}),
        ("C9", [("wide", 1), (ids[3], 1)], {"consumed_kg": 20000}),
        ("C10", [("thin", 100)], {}),
    ]
    view, s = plan(coils, orders, runs, width_unit=width, weight_unit=weight, bands=WIDE_OPEN)
    pages = drawn(view, s, lang, paper, title=LONG_NAME * 2)
    assert len(pages) >= 5
    w, h = {"a4": (595.3, 841.9), "letter": (612, 792)}[paper]
    for page in pages:
        for t in page:
            assert t.x0 >= 20 and t.x1 <= w - 20 and t.y >= 20 and t.y + t.size * 0.7 <= h - 20, t
            assert t.size >= 5.5, t
        for a, b in combinations(page, 2):
            assert not a.touches(b), (a, b)


@pytest.mark.parametrize("paper", ["a4", "letter"])
def test_thirty_strips_fit_on_one_page(drawn, paper):
    view, s = plan([{"id": "C1"}], [{"id": "A", "width_mm": 35}], [("C1", [("A", 30)], {"keep_remnant": True})], bands=WIDE_OPEN)
    assert len(view["runs"][0]["pieces"]) == 33
    (page,) = drawn(view, s, paper=paper)
    assert min(t.size for t in page if t.text == "A") >= 8.5
    assert "Operator, signature" in words(page)


def test_very_many_strips_go_on_on_the_next_page(drawn):
    view, s = plan(
        [{"id": "C1"}, {"id": "C2"}],
        [{"id": "A", "width_mm": 12, "weight_kg": 30000}],
        [("C1", [("A", 100)], {}), ("C2", [("A", 5)], {})],
        bands=WIDE_OPEN,
    )
    pages = drawn(view, s)
    numbers = [t.text for p in pages[:-1] for t in p if t.x1 < 62 and t.text.isdigit()]
    assert [n for n in numbers if n in map(str, range(1, 101))][-1] == "100"
    assert all("Continued on the next page" in words(p) for p in pages[:-2])
    assert "Operator, signature" not in words(pages[0])
    assert "Operator, signature" in words(pages[-2])
    assert f"Page {len(pages)} of {len(pages)}" in words(pages[-1])


def test_the_font_can_write_vietnamese_and_replaces_what_it_cannot(drawn):
    view, s = plan(
        [{"id": "C1", "location": "仓库 7"}], [{"id": "A", "customer": "Tie\u0302\u0301n Đạt ỹ ⅜"}], [("C1", [("A", 5)], {})]
    )
    (page,) = drawn(view, s, "vi")
    text = words(page)
    assert "Tiến Đạt ỹ 3⁄8" in text or "Tiến Đạt ỹ 38" in text
    assert "?? 7" in text
    for name in (tickets.PLAIN, tickets.BOLD):
        known = getFont(name).face.charToGlyph
        said = "".join(vi + en for en, vi in tickets.TEXT.values())
        assert not {c for c in said if ord(c) not in known}


@pytest.mark.parametrize(
    ("coil", "bars"), [("C26248", True), ("HP-2026-12-000451", True), ("a b/c", True), ("Cuộn 7", False), ("X" * 80, False)]
)
def test_a_barcode_holds_the_exact_id_or_is_left_out(drawn, monkeypatch, coil, bars):
    codes = []
    real = tickets.Code128Auto

    def note(value, **k):
        codes.append((value, k["barWidth"]))
        return real(value, **k)

    monkeypatch.setattr(tickets, "Code128Auto", note)
    view, s = plan([{"id": coil}], [{"id": "A"}], [(coil, [("A", 5)], {})])
    (page,) = drawn(view, s)
    assert {c for c, _ in codes} <= {coil}
    assert ("No barcode" in words(page)) != bars
    if bars:
        assert codes[-1][1] >= 0.5


def test_a_plan_without_runs_is_still_a_page(drawn):
    view, s = plan([{"id": "C1"}], [{"id": "A"}], [])
    (page,) = drawn(view, s)
    assert "nothing to cut" in words(page)


def test_unknown_languages_fall_back_to_english(drawn):
    view, s = plan([{"id": "C1"}], [{"id": "A"}], [("C1", [("A", 5)], {})])
    assert "Slit ticket" in words(drawn(view, s, "fr")[0])
