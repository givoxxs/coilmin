"""From shop data to the exact instance, and back to something a person can read."""

from __future__ import annotations

import json
import logging
import multiprocessing
import os
import random
import signal
import subprocess
import sys
import time
from itertools import pairwise

import coilmin.search
import coilmin_check
import pytest
from coilmin.advisor import advise
from coilmin.certificate import build, carry_floor, refloor
from coilmin.clusters import all_columns
from coilmin.compile import band_for, compile_instance, head_tail_kg, to_rows, to_runs
from coilmin.complete import _Shop, complete
from coilmin.domain import CoilRow, Constraints, OrderRow, RunRow, Settings
from coilmin.evaluate import evaluate, in_cutting_order, segment_range
from coilmin.master import RANGES, _partial_ranges
from coilmin.model import Run
from coilmin.pricing import Floor, Pricer
from coilmin.quick import check, floors_of
from coilmin.search import solve
from coilmin.view import pieces, plan_view
from pydantic import ValidationError


def coil(id: str = "C1", **kw) -> CoilRow:
    return CoilRow(**{"id": id, "grade": "S235", "thickness_mm": 2.0, "width_mm": 1250, "weight_kg": 20_000, **kw})


def order(id: str = "A", **kw) -> OrderRow:
    return OrderRow(**{"id": id, "grade": "S235", "thickness_mm": 2.0, "width_mm": 200, "weight_kg": 5_000, **kw})


def codes(comp) -> dict[str, str]:
    return {i.id: i.code for i in comp.issues}


@pytest.mark.parametrize(
    ("o", "code"),
    [
        (order(grade="X120"), "order_no_grade"),
        (order(thickness_mm=2.5), "order_no_gauge"),
        (order(width_mm=25), "order_too_narrow"),
        (order(width_mm=1240), "order_too_wide"),
        (order(finish="galvanised"), "order_no_finish"),
        (order(min_strip_kg=9_000), "order_strip_too_heavy"),
    ],
)
def test_an_order_nobody_can_cut_is_left_out_with_the_reason(o: OrderRow, code: str) -> None:
    comp = compile_instance(Settings(), [coil(finish="oiled")], [order("ok"), o.model_copy(update={"id": "bad"})])
    assert codes(comp)["bad"] == code
    assert [x.id for x in comp.orders] == ["ok"]


def test_grades_match_without_regard_to_spelling_and_through_substitutions() -> None:
    s = Settings(substitutions=[{"order_grade": "S235 JR", "coil_grade": "S355MC"}])
    comp = compile_instance(
        s, [coil("C1", grade="s-235jr"), coil("C2", grade="S355 MC"), coil("C3", grade="DC01")], [order(grade="S235JR")]
    )
    assert [c.id for c in comp.coils] == ["C1", "C2"]
    assert codes(comp) == {"C3": "coil_no_order"}


def test_a_coil_of_exactly_the_ordered_width_needs_no_edge_trim() -> None:
    comp = compile_instance(Settings(), [coil(width_mm=200)], [order()])
    runs, bad = to_runs(comp, [RunRow(coil="C1", strips=[{"order": "A", "count": 1}], consumed_kg=5000)])
    assert not bad and evaluate(comp.instance, runs).feasible
    assert [p[0] for p in pieces(comp.instance, runs[0])] == ["strip"]


def test_strips_are_knife_pairs_minus_one_and_come_from_the_thickness_band() -> None:
    s = Settings()
    comp = compile_instance(s, [coil(thickness_mm=2.0)], [order()])
    assert comp.instance.coils[0].max_strips == band_for(s, 2.0).max_cuts - 1
    assert band_for(s, 2.0000001).max_cuts <= band_for(s, 1.9).max_cuts


def test_head_and_tail_are_taken_off_the_usable_weight_and_charged() -> None:
    s = Settings(line_cost_per_hour=0)
    comp = compile_instance(s, [coil()], [order()])
    lost = head_tail_kg(s, coil())  # 12 m x 1.25 m x 2 mm x 7.85 = 235.5 kg
    assert lost == pytest.approx(235.5)
    c = comp.instance.coils[0]
    assert c.weight_g == round((20_000 - lost) * 1000)
    assert c.handling_cost / comp.instance.units_per_currency == pytest.approx(lost * 1.1 * 0.79, abs=1e-3)


@pytest.mark.parametrize(("price", "currency"), [(0.9, "USD"), (24_500, "VND"), (0.0004, "XAU")])
def test_any_currency_keeps_about_seven_digits_of_a_metal_price(price: float, currency: str) -> None:
    comp = compile_instance(Settings(price_per_kg=price, currency=currency), [coil()], [order()])
    c = comp.instance.coils[0]
    assert c.cost_rate / comp.instance.units_per_currency == pytest.approx(price, rel=1e-5)
    res = solve(comp.instance, 2, workers=1)
    assert res.evaluation.feasible and res.metal_floor.value <= res.evaluation.metal


def test_tolerances_priorities_and_stock_strips() -> None:
    orders = [
        order("n"),
        order("small", weight_kg=400),
        order("own", under_pct=0, over_pct=5),
        order("must", priority="must"),
        order("st", kind="stock"),
    ]
    comp = compile_instance(Settings(), [coil()], orders)
    o = {x.id: x for x in comp.instance.orders}
    assert (o["n"].min_g, o["n"].max_g) == (4_500_000, 5_500_000)
    assert (o["small"].min_g, o["small"].max_g) == (320_000, 480_000)
    assert (o["own"].min_g, o["own"].max_g) == (5_000_000, 5_250_000)
    assert o["must"].curve[0][1] == 10 * o["n"].curve[0][1]
    assert (o["st"].min_g, o["st"].max_g, o["st"].curve[0][1]) == (0, 5_000_000, 0) and o["st"].fill_rate > 0


def test_constraints_take_coils_orders_and_pairs_out() -> None:
    cons = Constraints(skip_coils=["C1"], skip_orders=["A"], forbidden=[{"coil": "C2", "order": "B"}])
    comp = compile_instance(Settings(), [coil("C1"), coil("C2"), coil("C3")], [order("A"), order("B"), order("C")], cons)
    pairs = {(comp.instance.coils[c].id, comp.instance.orders[o].id) for c, e in enumerate(comp.instance.eligible) for o in e}
    assert pairs == {("C2", "C"), ("C3", "B"), ("C3", "C")}


def test_repeated_ids_and_impossible_bands_are_refused() -> None:
    with pytest.raises(ValueError, match="more than once"):
        compile_instance(Settings(), [coil(), coil()], [order()])
    with pytest.raises(ValidationError):
        Settings(
            bands=[
                {"max_thickness_mm": 3, "edge_trim_mm": 5, "max_cuts": 10, "min_strip_mm": 30},
                {"max_thickness_mm": 2, "edge_trim_mm": 5, "max_cuts": 10, "min_strip_mm": 30},
            ]
        )
    with pytest.raises(ValidationError):
        CoilRow(id="x", grade="g", thickness_mm=float("nan"), width_mm=1000, weight_kg=1)


def test_runs_survive_the_round_trip_to_rows_and_pieces_fill_the_coil() -> None:
    coils, orders = (
        [coil("C1"), coil("C2", width_mm=1500)],
        [order("A"), order("B", width_mm=333.3), order("C", width_mm=90, max_strip_kg=700)],
    )
    comp = compile_instance(Settings(), coils, orders)
    res = solve(comp.instance, 3, workers=2)
    again, bad = to_runs(comp, to_rows(comp, res.runs))
    assert not bad and again == res.runs
    view = plan_view(comp, res.runs, res.total_floor, res.metal_floor)
    for r in view["runs"]:
        assert r["pieces"][-1]["to_mm"] == pytest.approx(r["width_mm"], abs=1e-6)
        assert sum(p["kg"] for p in r["pieces"]) == pytest.approx(r["consumed_kg"], abs=1)
    t = view["totals"]
    assert sum(t["breakdown"].values()) == pytest.approx(t["total_cost"], abs=1e-3)
    assert t["consumed_kg"] == pytest.approx(t["delivered_kg"] + t["stock_strips_kg"] + t["trim_kg"] + t["remnant_kg"], abs=2)
    assert t["metal_floor"] <= t["metal_cost"] and t["total_floor"] <= t["total_cost"]


def test_unknown_names_in_a_typed_plan_are_reported_not_dropped() -> None:
    out = check(
        Settings(),
        [coil()],
        [order()],
        Constraints(),
        [RunRow(coil="C9", strips=[]), RunRow(coil="C1", strips=[{"order": "Z", "count": 1}, {"order": "A", "count": 2}])],
    )
    assert [(p["run"], p["code"]) for p in out["run_problems"]] == [(0, "run_unknown_coil"), (1, "run_unknown_order")]
    assert not out["feasible"]


def test_a_floor_carried_to_changed_data_still_holds() -> None:
    coils, orders = [coil("C1"), coil("C2", width_mm=1000)], [order("A"), order("B", width_mm=310), order("C", width_mm=95)]
    comp = compile_instance(Settings(), coils, orders)
    res = solve(comp.instance, 3, workers=2)
    cert = check(Settings(), coils, orders, Constraints(), to_rows(comp, res.runs))["certificate"]
    assert cert["claims"]["metal"]["floor"] == 0  # nothing was proven here, so nothing is claimed
    changed = compile_instance(
        Settings(under_pct=0, scrap_value_pct=5), coils[::-1], [orders[2], orders[0], order("D", width_mm=120)]
    )
    best = solve(changed.instance, 3, workers=2)
    for kind, floor in (("total", res.total_floor), ("metal", res.metal_floor)):
        moved = carry_floor(comp.instance, changed.instance, floor, kind)
        assert 0 <= moved.value <= getattr(best.evaluation, kind)
    assert floors_of(cert)[0].orders == comp.instance.orders


@pytest.mark.parametrize("runs_per_coil", [1, 2])
def test_locked_coils_stay_exactly_as_they_are(runs_per_coil: int) -> None:
    comp = compile_instance(
        Settings(max_runs_per_coil=runs_per_coil),
        [coil("C1"), coil("C2"), coil("C3", width_mm=1000)],
        [order("A"), order("B", width_mm=310), order("C", width_mm=95, weight_kg=9000)],
    )
    held, _ = to_runs(
        comp, [RunRow(coil="C1", strips=[{"order": "A", "count": 1}, {"order": "B", "count": 2}], consumed_kg=6000)]
    )
    inst = comp.instance.with_locks({held[0].coil})
    res = solve(inst, 3, workers=2, locked_runs=held)
    assert res.evaluation.feasible and [r for r in res.runs if r.coil == held[0].coil] == held
    assert res.total_floor.value <= res.evaluation.total and res.metal_floor.value <= res.evaluation.metal


def test_everything_locked_is_answered_at_once() -> None:
    comp = compile_instance(Settings(), [coil("C1")], [order("A")])
    held, _ = to_runs(comp, [RunRow(coil="C1", strips=[{"order": "A", "count": 2}], consumed_kg=15_000)])
    res = solve(comp.instance.with_locks({0}), 30, workers=1, locked_runs=held)
    assert res.stopped == "settled" and res.seconds < 2 and res.runs == held
    assert 0 < res.metal_floor.value <= res.evaluation.metal


def test_the_buying_advice_prefers_a_width_that_the_orders_fill() -> None:
    comp = compile_instance(Settings(remnant_min_mm=600), [coil(width_mm=1250)], [order("A", width_mm=400, weight_kg=20_000)])
    (group,) = advise(comp, step_mm=1, limit=2000)
    loss = {r["width_mm"]: r["loss_pct"] for r in group["widths"]}
    assert loss[1213] == pytest.approx(13 / 1213 * 79, abs=1e-3)  # three strips and two 6.5 mm edges, scrap pays 21% back
    assert loss[1250] == pytest.approx(50 / 1250 * 79, abs=1e-3)
    assert loss[1213] < loss[1212] and loss[1213] < loss[1220]


def ask(req: dict, *, stop_after: int | None = None) -> list[dict]:
    p = subprocess.Popen([sys.executable, "-m", "coilmin.worker"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    p.stdin.write(json.dumps(req) + "\n")
    p.stdin.flush()
    events = []
    for line in p.stdout:
        events.append(json.loads(line))
        if stop_after is not None and len(events) == stop_after:
            p.stdin.write("stop\n")
            p.stdin.flush()
    assert p.wait(timeout=10) == 0
    return events


def request(orders: list[OrderRow], **kw) -> dict:
    return {
        "settings": Settings().model_dump(mode="json"),
        "coils": [coil(f"C{i}", width_mm=w).model_dump(mode="json") for i, w in enumerate((1250, 1000, 1500, 1250))],
        "orders": [o.model_dump(mode="json") for o in orders],
        "title": "t", "created_at": "2026-12-23T00:00:00Z", "seconds": 3, "workers": 2, **kw,
    }  # fmt: skip


def test_the_worker_streams_progress_and_ends_with_one_result() -> None:
    events = ask(request([order(f"O{i}", width_mm=60 + 37 * i, weight_kg=3000 + 700 * i) for i in range(9)]))
    assert [e["type"] for e in events[:-1]] == ["progress"] * (len(events) - 1)
    end = events[-1]
    assert end["type"] == "result" and end["view"]["problems"] == []
    assert end["certificate"]["claims"]["total"]["floor"] <= end["certificate"]["claims"]["total"]["cost"]
    floors = [e["floor"] for e in events[:-1]]
    assert floors == sorted(floors)


def test_the_worker_stops_early_on_request_and_keeps_its_plan() -> None:
    many = [order(f"O{i}", width_mm=60 + 23 * i, weight_kg=2000 + 700 * i) for i in range(14)]
    end = ask(request(many, seconds=20), stop_after=2)[-1]
    assert end["type"] == "result" and end["stopped"] == "user" and end["seconds"] < 10
    assert end["view"]["runs"] and end["view"]["problems"] == []


def test_the_worker_explains_what_it_cannot_do() -> None:
    assert ask(request([order(grade="none")]))[-1]["code"] == "nothing_to_plan"
    assert ask(request([order()], locked=[{"coil": "nope", "strips": []}]))[-1]["code"] == "bad_lock"
    assert ask(request([order(), order()]))[-1]["code"] == "bad_request"


def test_a_search_keeps_to_its_time_limit() -> None:
    rows = [order(f"O{i}", width_mm=40 + 13.7 * i, weight_kg=2000 + 300 * i) for i in range(40)]
    comp = compile_instance(Settings(), [coil(f"C{i}", width_mm=1000 + 50 * (i % 9)) for i in range(40)], rows)
    began = time.monotonic()
    res = solve(comp.instance, 4, workers=3)
    assert time.monotonic() - began < 9
    assert res.evaluation.feasible
    assert res.total_floor.value <= res.evaluation.total and res.metal_floor.value <= res.evaluation.metal
    assert refloor(comp.instance, res.total_floor, "total").value == res.total_floor.value
    assert refloor(comp.instance, res.metal_floor, "metal").value == res.metal_floor.value


@pytest.mark.parametrize("seconds", [0.3, 1, 1.5, 4])
def test_the_floor_of_separate_groups_is_what_a_checker_computes_for_the_whole(seconds: float) -> None:
    coils = [coil(f"{g}{i}", grade=g, width_mm=w) for g in ("S235", "DC01", "S355") for i, w in enumerate((1250, 1000, 1500))]
    rows = [order(f"{g}-{w}", grade=g, width_mm=w, weight_kg=4000) for g in ("S235", "DC01", "S355") for w in (61, 143.5, 310)]
    comp = compile_instance(Settings(), coils, rows)
    held, _ = to_runs(comp, [RunRow(coil="S2350", strips=[{"order": "S235-310", "count": 1}], consumed_kg=5000)])
    inst = comp.instance.with_locks({held[0].coil})
    res = solve(inst, seconds, workers=2, locked_runs=held)
    for kind, floor in (("total", res.total_floor), ("metal", res.metal_floor)):
        # a group that ran out of time may claim less than its prices prove, never more
        proven = refloor(inst, floor, kind, held).value
        assert 0 < floor.value <= proven
        assert not floor.final or floor.value == proven


@pytest.mark.parametrize(
    ("used", "whole"),
    [
        ([None], True),
        ([18_500], True),  # what the books say about the coil
        ([18_264.5], True),  # without head and tail, as plan.csv says
        ([18_300], True),
        ([9_000, 9_500], True),  # two setups that together used up the coil
        ([9_132, 9_132], True),  # each of them rounded to the kilogram
        ([18_510], False),  # more than there ever was
        ([12_000], False),
        ([9_000, 3_000], False),
    ],
)
def test_the_full_weight_of_a_coil_means_the_whole_coil(used: list[float | None], whole: bool) -> None:
    s = Settings(max_runs_per_coil=2)
    comp = compile_instance(s, [coil(weight_kg=18_500)], [order(weight_kg=30_000)])
    net = comp.instance.coils[0].weight_g
    assert net == 18_264_500
    runs, bad = to_runs(comp, [RunRow(coil="C1", strips=[{"order": "A", "count": 5}], consumed_kg=kg) for kg in used])
    assert not bad
    total = sum(r.consumed_g for r in runs)
    assert (total == net) == whole
    ev = evaluate(comp.instance, runs)
    assert ("R6" in {p.code for p in ev.problems}) == (used == [18_510])


def test_a_lost_coil_is_made_up_for_at_once_in_a_big_plan() -> None:
    """The usual morning: yesterday's plan is there, one coil turns out to be damaged, and nobody wants to wait."""
    widths = [90, 115, 140, 180, 220, 260, 310]
    coils, orders = [], []
    for k in range(30):  # thirty grades have nothing to do with each other
        coils += [coil(f"C{k}-{i}", grade=f"G{k}", weight_kg=9_000 + 700 * i) for i in range(8)]
        orders += [order(f"O{k}-{i}", grade=f"G{k}", width_mm=widths[(k + 2 * i) % 7], weight_kg=6_000) for i in range(4)]
    comp = compile_instance(Settings(), coils, orders)
    first = solve(comp.instance, 6, workers=3, seed=1)
    damaged = comp.coils[max(first.runs, key=lambda r: r.consumed_g).coil].id
    now = compile_instance(Settings(), [c for c in coils if c.id != damaged], orders)
    left, bad = to_runs(now, [r for r in to_rows(comp, first.runs) if r.coil != damaged])
    assert not bad
    assert evaluate(now.instance, left).total > 1.05 * first.evaluation.total
    # Two seconds are enough on an idle machine. Spreading the time evenly over all grades stayed at 1.14 even after eight.
    costs = (solve(now.instance, seconds, workers=3, seed=2, start=left).evaluation.total for seconds in (2, 4, 8))
    assert any(cost < 1.04 * first.evaluation.total for cost in costs)


def certified(comp, res) -> dict:
    """What the independent checker says about a plan, through the file that a customer gets."""
    cert = build(comp, res.runs, res.total_floor, res.metal_floor, "t", "2026-12-23T00:00:00Z")
    return coilmin_check.check(json.loads(json.dumps(cert)))


@pytest.mark.parametrize("seed", range(3))
def test_floors_hold_when_materials_need_different_width_grids(seed: int) -> None:
    """A grade whose coils fit one order exactly is searched on a coarse grid of widths, its neighbour on a fine one."""
    rng = random.Random(seed)
    kg = rng.randint(8_000, 20_000)
    coils = [coil(f"A{i}", weight_kg=rng.randint(8_000, 20_000)) for i in range(2)]
    coils += [coil("B1", grade="S355", weight_kg=kg), coil("B2", grade="S355", width_mm=1100, edge_trim_mm=0)]
    coils.append(coil("C1", grade="DC01", width_mm=1500))
    rows = [order(f"A{i}", width_mm=round(rng.uniform(60, 300), 2), weight_kg=rng.randint(2_000, 7_000)) for i in range(4)]
    rows += [order("B1", grade="S355", width_mm=1250, weight_kg=kg), order("B2", grade="S355", width_mm=145.5, kind="stock")]
    rows += [order("C1", grade="DC01", width_mm=300), order("C2", grade="DC01", width_mm=200)]
    comp = compile_instance(Settings(), coils, rows)
    verdict = certified(comp, solve(comp.instance, 1.5, workers=2, seed=seed))
    assert verdict["valid"], verdict["problems"]


def test_a_leftover_is_scrapped_when_that_saves_a_setup() -> None:
    """Coils of slightly different widths can share one setup if their leftovers are cut up instead of kept."""
    s = Settings(allow_partial=False, remnant_value_pct=50, remnant_min_kg=100)
    comp = compile_instance(
        s, [coil(f"C{i}", width_mm=1250 + 3 * i, weight_kg=6_200) for i in range(5)], [order(width_mm=220, weight_kg=27_500)]
    )
    res = solve(comp.instance, 4, workers=2)
    assert certified(comp, res)["valid"]
    assert plan_view(comp, res.runs, res.total_floor, res.metal_floor)["totals"]["setups"] == 1


def shop(grades: int, per_grade: int, seed: int = 1) -> tuple[list[CoilRow], list[OrderRow]]:
    """A big plan: as many coils as orders, and more metal than anybody ordered."""
    rng = random.Random(seed)
    coils = [
        coil(f"C{k}-{i}", grade=f"G{k}", width_mm=rng.choice([1000, 1219, 1250, 1500]), weight_kg=rng.randint(8_000, 24_000))
        for k in range(grades)
        for i in range(per_grade)
    ]
    orders = [
        order(f"O{k}-{i}", grade=f"G{k}", width_mm=rng.randint(40, 450), weight_kg=rng.randint(1_000, 16_000))
        for k in range(grades)
        for i in range(per_grade)
    ]
    return coils, orders


def test_a_big_plan_in_little_time_still_serves_the_orders() -> None:
    """A planner who cuts one coil per order by hand leaves nobody without metal. A search cut short must not do worse."""
    comp = compile_instance(Settings(), *shop(grades=3, per_grade=100))
    res = solve(comp.instance, 6, workers=3)
    assert res.evaluation.feasible
    totals = plan_view(comp, res.runs, res.total_floor, res.metal_floor)["totals"]
    assert totals["orders_short"] <= 30  # it was more than half of them once


def test_more_than_a_thousand_orders_for_one_coil() -> None:
    rng = random.Random(3)
    rows = [order(f"O{i}", width_mm=rng.randint(30, 600), weight_kg=rng.randint(500, 4_000)) for i in range(1_100)]
    comp = compile_instance(Settings(), [coil(f"C{i}") for i in range(3)], rows)
    res = solve(comp.instance, 2, workers=2)
    assert res.evaluation.feasible and res.runs


@pytest.mark.parametrize("scale", [1, 26_000])  # dollars, and dong at the exchange rate
def test_a_currency_with_large_numbers_changes_nothing(scale: int) -> None:
    s = Settings(price_per_kg=1.1 * scale, line_cost_per_hour=180 * scale, currency="VND" if scale > 1 else "USD")
    coils, rows = shop(grades=2, per_grade=12)
    comp = compile_instance(s, coils, rows)
    res = solve(comp.instance, 3, workers=2, seed=1)
    assert certified(comp, res)["valid"]
    totals = plan_view(comp, res.runs, res.total_floor, res.metal_floor)["totals"]
    assert totals["orders_short"] <= 2 and 0 < totals["metal_floor"] <= totals["metal_cost"]


@pytest.mark.parametrize(
    ("c", "o", "strips"),
    [
        (coil(weight_kg=10_000), order(width_mm=1250, weight_kg=10_000, over_pct=0, under_pct=0), 1),
        (
            coil(width_mm=1000, weight_kg=10_000, edge_trim_mm=0),
            order(width_mm=250, weight_kg=10_000, over_pct=0, under_pct=0),
            4,
        ),
        (coil(width_mm=1000, weight_kg=10_000, edge_trim_mm=0), order(width_mm=250, weight_kg=10_000, over_pct=0), 4),
    ],
)
def test_an_order_that_is_exactly_the_coil_gets_all_of_it(c: CoilRow, o: OrderRow, strips: int) -> None:
    comp = compile_instance(Settings(head_tail_m=0), [c], [o])
    res = solve(comp.instance, 3, workers=2)
    assert [r.strips for r in res.runs] == [((0, strips),)]
    assert res.evaluation.metal == 0 and certified(comp, res)["valid"]


def test_one_grade_spelled_two_ways_needs_one_setup() -> None:
    coils = [coil(f"C{i}", grade=g, weight_kg=10_000, edge_trim_mm=0) for i, g in enumerate(("S235JR", "S 235-jr"))]
    rows = [order(grade="S235JR", width_mm=300, weight_kg=18_600, under_pct=0, over_pct=5)]
    comp = compile_instance(Settings(allow_partial=False), coils, rows)
    res = solve(comp.instance, 3, workers=2)
    totals = plan_view(comp, res.runs, res.total_floor, res.metal_floor)["totals"]
    assert (len(res.runs), totals["setups"]) == (2, 1)


def test_what_the_planner_set_aside_is_told_apart_from_what_cannot_be_cut() -> None:
    cons = Constraints(
        skip_coils=["C2"],
        skip_orders=["B"],
        forbidden=[{"coil": "C1", "order": "D"}, {"coil": "C1", "order": "B"}, {"coil": "C9", "order": "A"}],
    )
    coils = [coil("C1"), coil("C2", grade="DC01"), coil("C3")]
    rows = [order("A"), order("B"), order("C", grade="DC01"), order("D"), order("E", width_mm=1240)]
    comp = compile_instance(Settings(), coils, rows, cons)
    assert codes(comp) == {"C": "order_coils_aside", "E": "order_too_wide"}
    cert = check(Settings(), coils, rows, cons, [])["certificate"]
    assert {(x["scope"], x["id"], x["code"]) for x in cert["left_out"]} == {
        ("coil", "C2", "set_aside"),
        ("order", "B", "set_aside"),
        ("order", "C", "order_coils_aside"),
        ("order", "E", "order_too_wide"),
    }
    assert all(x["reason"] for x in cert["left_out"])
    assert cert["forbidden_pairs"] == 2  # there is no coil C9


def test_head_and_tail_are_told_apart_from_handling() -> None:
    s = Settings()
    comp = compile_instance(s, [coil()], [order(weight_kg=9_000)])
    runs, _ = to_runs(comp, [RunRow(coil="C1", strips=[{"order": "A", "count": 5}], consumed_kg=9_000)])
    view = plan_view(comp, runs, None, None)
    (run,), totals = view["runs"], view["totals"]
    lost = head_tail_kg(s, coil())
    assert totals["head_tail_kg"] == pytest.approx(lost, abs=0.06)
    assert run["head_tail_cost"] == totals["breakdown"]["head_tail"] == pytest.approx(lost * 1.1 * 0.79, abs=1e-3)
    assert run["handling_cost"] == totals["breakdown"]["handling"] > 0
    assert sum(totals["breakdown"].values()) == pytest.approx(totals["total_cost"], abs=1e-3)


def test_a_plan_without_metal_has_no_percentage() -> None:
    totals = plan_view(compile_instance(Settings(), [coil()], [order()]), [], *2 * [Floor(0, [0], [[]])])["totals"]
    assert totals["metal_pct"] is None and totals["metal_floor_pct"] is None


def test_the_buying_advice_counts_every_open_order() -> None:
    """Also those which no coil in stock can serve: they are the reason to buy."""
    rows = [order("A", width_mm=300, weight_kg=17_000), order("B", width_mm=560, weight_kg=60_000), order("wide", width_mm=2_400)]
    answers = []
    for coils in ([coil("C1", width_mm=500)], [coil("C1", width_mm=500), coil("C2", edge_trim_mm=0)], [coil(grade="X")]):
        (group,) = advise(compile_instance(Settings(), coils, rows))
        assert (group["orders"], group["weight_kg"], group["left_out_orders"]) == (2, 77_000, 1)
        answers.append((group["unserved_orders"], group["unserved_kg"], group["stock_widths_mm"], group["best"]))
    narrow, both, none = answers
    assert narrow[:3] == (1, 60_000, [500]) and both[:3] == (0, 0, [500, 1250]) and none[:3] == (2, 77_000, [])
    # what is in stock, and how a coil there was trimmed, does not change what is best to buy
    assert [w["loss_pct"] for w in narrow[3]] == [w["loss_pct"] for w in none[3]]


def test_the_buying_advice_never_promises_less_loss_than_the_two_edges() -> None:
    rng = random.Random(5)
    rows = [order(f"O{i}", width_mm=round(rng.uniform(35, 600), 1), weight_kg=rng.randint(1_000, 15_000)) for i in range(150)]
    s = Settings()
    comp = compile_instance(s, [coil()], rows)
    (group,) = advise(comp, step_mm=100)
    edge = band_for(s, 2.0).edge_trim_mm
    for w in group["widths"]:
        assert w["loss_pct"] >= 2 * edge / w["width_mm"] * 79 - 1e-3
    assert len(group["widths"]) > 5


def test_the_buying_advice_leaves_widths_out_when_time_is_short() -> None:
    """A number that is only half worked out can make the best width look like the worst."""
    rng = random.Random(5)
    rows = [order(f"O{i}", width_mm=rng.randint(35, 600), weight_kg=rng.randint(1_000, 15_000)) for i in range(120)]
    comp = compile_instance(Settings(), [coil()], rows)
    (full,), (some,) = advise(comp, step_mm=20, workers=2), advise(comp, step_mm=20, seconds=1)
    assert full["skipped"] == 0 < some["skipped"] and some["widths"]
    assert len(some["widths"]) + some["skipped"] == len(full["widths"])
    loss = {w["width_mm"]: w["loss_pct"] for w in full["widths"]}
    assert all(w["loss_pct"] == pytest.approx(loss[w["width_mm"]], abs=0.005) for w in some["widths"])


def _breaks(*_args: object) -> None:
    raise ZeroDivisionError("a task that fails")


@pytest.mark.parametrize("task", ["_task_sketch", "_task_pool", "_task_dive", "_task_hole", "_task_floor"])
def test_a_task_that_fails_does_not_cost_the_plan(monkeypatch, caplog, task: str) -> None:
    monkeypatch.setattr(coilmin.search, task, _breaks)
    comp = compile_instance(Settings(), *shop(grades=2, per_grade=20 if task == "_task_hole" else 8))
    for seconds in (2, 4, 8):  # on a busy machine it takes longer until every kind of task has had its turn
        caplog.clear()
        with caplog.at_level(logging.ERROR, "coilmin"):
            res = solve(comp.instance, seconds, workers=2)
        assert certified(comp, res)["valid"]
        told = [r for r in caplog.records if r.exc_info]
        assert len(told) <= 1  # once, not once per try
        if told and res.runs:
            return
    pytest.fail("the task was never tried, or there is no plan without it")


def test_the_buying_advice_keeps_the_widths_that_carry_the_metal_exact() -> None:
    """Many small orders of odd widths must not blur one big order: 48.6 inches is three strips of 16 plus the edges."""
    inch = 25.4
    rng = random.Random(3)
    rows = [order("big", width_mm=16 * inch, weight_kg=900_000)]
    rows += [order(f"O{i}", width_mm=round(rng.uniform(2, 12), 3) * inch, weight_kg=rng.randint(100, 900)) for i in range(130)]
    comp = compile_instance(Settings(), [coil(width_mm=48.6 * inch), coil("C2", width_mm=60 * inch)], rows)
    (many,), (few,) = (
        advise(comp, step_mm=2_000, workers=2),
        advise(compile_instance(Settings(), comp.coils, rows[:1]), step_mm=2_000),
    )
    assert many["skipped"] == 0 and many["stock_widths_mm"] == [48.6 * inch, 60 * inch]
    loss, alone = ({round(w["width_mm"] / inch, 1): w["loss_pct"] for w in g["widths"]} for g in (many, few))
    assert loss[48.6] < 1.5 and loss[48.6] == pytest.approx(alone[48.6], abs=0.1)


def test_a_search_goes_on_from_what_is_left_of_an_older_plan() -> None:
    """The coil that was set aside takes its run with it, and nothing else."""
    coils, orders = shop(1, 30, 1)
    comp = compile_instance(Settings(), coils, orders)
    old = [r.model_dump(mode="json") for r in to_rows(comp, solve(comp.instance, 3, workers=2).runs)]
    req = {
        "settings": Settings().model_dump(mode="json"), "coils": [c.model_dump(mode="json") for c in coils],
        "orders": [o.model_dump(mode="json") for o in orders], "constraints": {"skip_coils": [old[0]["coil"]], "skip_orders": []},
        "title": "t", "created_at": "2026-12-23T00:00:00Z", "seconds": 1, "workers": 2, "start": old,
    }  # fmt: skip
    begin = ask(req)[0]
    left = compile_instance(Settings(), [c for c in coils if c.id != old[0]["coil"]], orders)
    runs, _ = to_runs(left, [RunRow.model_validate(r) for r in old[1:]])
    assert begin["phase"] == "start"
    assert begin["cost"] == pytest.approx(evaluate(left.instance, runs).total / left.instance.units_per_currency)


def test_runs_of_an_older_plan_that_the_rules_no_longer_allow_are_dropped() -> None:
    coils, orders = shop(1, 12, 1)
    comp = compile_instance(Settings(), coils, orders)
    old = to_rows(comp, solve(comp.instance, 2, workers=2).runs)
    big = max(old, key=lambda r: sum(x.count for x in r.strips) if r.strips else 0)
    needed = comp.order_at[big.strips[0].order]
    tight = [o.model_copy(update={"weight_kg": 200}) if i == needed else o for i, o in enumerate(comp.orders)]
    now = compile_instance(Settings(), coils, tight)
    start, _ = to_runs(now, old)
    assert not evaluate(now.instance, start).feasible
    kept = coilmin.search._still_possible(now.instance, [], start)
    assert evaluate(now.instance, kept).feasible and len(kept) < len(start)
    assert {r for r in start if needed not in dict(r.strips)} <= set(kept)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_two_runs_per_coil_are_no_worse_than_one_and_have_a_floor(seed: int) -> None:
    rng = random.Random(seed)
    coils = [coil(f"C{i}", width_mm=rng.choice([1000, 1219, 1250, 1500]), weight_kg=rng.randint(8_000, 24_000)) for i in range(6)]
    orders = [order(f"O{i}", width_mm=rng.randint(40, 450), weight_kg=rng.randint(1_000, 16_000)) for i in range(6)]
    once, twice = (compile_instance(Settings(max_runs_per_coil=k), coils, orders) for k in (1, 2))
    best = solve(once.instance, 3, workers=2)
    for seconds in (3, 8):
        res = solve(twice.instance, seconds, workers=2)
        assert certified(twice, res)["valid"]
        if res.evaluation.total < 1.1 * best.evaluation.total and res.total_floor.value > 0.2 * res.evaluation.total:
            return
    pytest.fail(f"{res.evaluation.total} with two runs, {best.evaluation.total} with one, floor {res.total_floor.value}")


@pytest.mark.parametrize("seconds", [2, 3, 4])
def test_the_final_floor_is_not_lower_than_the_one_shown_before(seconds: float) -> None:
    comp = compile_instance(Settings(), *shop(1, 40, 1))
    res = solve(comp.instance, seconds, workers=2)
    assert res.total_floor.value >= 0.98 * max(p.floor for p in res.history)
    assert res.total_floor.value >= res.metal_floor.value  # no plan costs less than its metal
    assert certified(comp, res)["valid"]


def test_head_and_tail_weigh_the_same_however_often_a_coil_runs() -> None:
    comp = compile_instance(
        Settings(max_runs_per_coil=2), [coil(weight_kg=18_500)], [order(weight_kg=9_000), order("B", width_mm=300)]
    )
    rows = [
        RunRow(coil="C1", strips=[{"order": o, "count": n}], consumed_kg=kg) for o, n, kg in (("A", 6, 9_000), ("B", 4, 5_000))
    ]
    totals = plan_view(comp, to_runs(comp, rows)[0])["totals"]
    assert totals["consumed_kg"] + totals["returned_kg"] + totals["head_tail_kg"] == pytest.approx(18_500, abs=0.2)


def test_no_plan_puts_a_few_grams_back() -> None:
    """Rounding makes the last gram of a coil look like a saving; the rules may allow it, but nobody does it."""
    rng = random.Random(3)
    coils = [coil(f"C{i}", weight_kg=rng.randint(8_000, 24_000)) for i in range(6)]
    orders = [order(f"O{i}", width_mm=rng.randint(40, 450), weight_kg=rng.randint(10_000, 30_000)) for i in range(6)]
    comp = compile_instance(Settings(partial_min_return_kg=0), coils, orders)
    runs = plan_view(comp, solve(comp.instance, 3, workers=2).runs)["runs"]
    assert runs and all(r["whole"] or r["rest_kg"] >= 1 for r in runs)


def test_a_killed_process_does_not_cost_the_plan() -> None:
    comp = compile_instance(Settings(), *shop(2, 20, 1))
    killed = []

    def kill(p: coilmin.search.Progress) -> None:
        if p.phase in ("build", "improve") and not killed:
            victim = multiprocessing.active_children()[0]
            killed.append(victim.pid)
            os.kill(victim.pid, signal.SIGKILL)

    res = solve(comp.instance, 20, workers=2, on_progress=kill)
    assert killed and res.stopped == "broken" and res.seconds < 15
    assert res.runs and certified(comp, res)["valid"]


INCH = 25.4


@pytest.mark.parametrize(
    ("s", "c", "o", "by_hand"),
    [
        (Settings(), coil(), order(width_mm=300, weight_kg=4_200, min_strip_kg=1_000, max_strip_kg=1_100), 4_400),
        (Settings(), coil(), order(width_mm=300, min_strip_kg=1_000, max_strip_kg=1_500), 5_000),
        (
            Settings.in_inches(),
            coil(width_mm=48 * INCH, weight_kg=18_143),
            order(width_mm=11.75 * INCH, weight_kg=4_536, min_strip_kg=907, max_strip_kg=1_361),
            4_536,
        ),
    ],
)
def test_strip_coils_between_a_least_and_a_most_weight(s: Settings, c: CoilRow, o: OrderRow, by_hand: float) -> None:
    """Four strips side by side in one length: the weights allowed for other numbers of lengths must not hide this one."""
    comp = compile_instance(s, [c], [o])
    res = solve(comp.instance, 3, workers=1)
    runs, _ = to_runs(comp, [RunRow(coil="C1", strips=[{"order": "A", "count": 4}], consumed_kg=by_hand)])
    hand = evaluate(comp.instance, runs)
    assert hand.feasible and res.evaluation.total <= hand.total and res.evaluation.short_g == [0]
    assert certified(comp, res)["valid"]


def test_the_weights_a_run_may_take_are_exactly_those_that_the_rules_allow() -> None:
    rng = random.Random(1)
    seen = 0
    for _ in range(300):
        limits = []
        for _ in range(2):
            least = rng.randint(200, 2_000)
            limits.append(
                {
                    "min_strip_kg": rng.choice([None, least]),
                    "max_strip_kg": rng.choice([None, round(least * rng.uniform(1.05, 3))]),
                }
            )
        rows = [order(x, width_mm=rng.randint(100, 400), weight_kg=40_000, **lim) for x, lim in zip("AB", limits, strict=True)]
        comp = compile_instance(Settings(partial_min_run_kg=500, partial_min_return_kg=800), [coil(weight_kg=9_000)], rows)
        if len(comp.orders) < 2:
            continue
        strips = ((0, 1), (1, rng.randint(1, 2)))
        parts = _partial_ranges(comp.instance, 0, strips, 0, 10**9)
        assert all(a <= b for a, b in parts) and all(b + 1 < a for (_, b), (a, _) in pairwise(parts))
        if len(parts) == RANGES:
            continue  # the lightest ranges are left out
        edges = [q for part in parts for v in part for q in (v - 1, v, v + 1)]
        for q in [*edges, *(rng.randint(1, comp.instance.coils[0].weight_g - 1) for _ in range(40))]:
            lo, _ = segment_range(comp.instance, 0, strips, q, 0)
            allowed = evaluate(comp.instance, [Run(0, q, strips, 0, lo)]).feasible
            assert allowed == any(a <= q <= b for a, b in parts), (q, parts)
        seen += len(parts) > 1
    assert seen > 10


@pytest.mark.parametrize("workers", [1, 2, 3, 5, 7])
def test_there_is_a_floor_whatever_the_number_of_cores(workers: int) -> None:
    comp = compile_instance(Settings(), *shop(1, 14, 7))
    for seconds in (4, 10):
        res = solve(comp.instance, seconds, workers=workers)
        if res.total_floor.value > 0.3 * res.evaluation.total and res.metal_floor.value > 0:
            return
    pytest.fail(f"floor {res.total_floor.value} of {res.evaluation.total}, metal {res.metal_floor.value}")


@pytest.mark.parametrize(("partial", "a", "b"), [(False, 5_000, 5_000), (True, 8_500, 1_400)])
def test_two_runs_may_use_up_a_coil_without_a_rest(partial: bool, a: int, b: int) -> None:
    """The limits for a run and a rest only count when something goes back to stock."""
    s = Settings(max_runs_per_coil=2, allow_partial=partial, head_tail_m=0)
    rows = [order("A", width_mm=486, weight_kg=a), order("B", width_mm=324, weight_kg=b)]
    comp = compile_instance(s, [coil(width_mm=1000, weight_kg=10_000)], rows)
    for seconds in (3, 8):  # a busy machine needs longer
        res = solve(comp.instance, seconds, workers=1)
        if res.stopped != "time":
            break
    assert res.evaluation.short_g == [0, 0] and len(res.runs) == 2
    assert certified(comp, res)["valid"]


def test_parts_of_coils_do_not_make_plans_dearer() -> None:
    """Every plan of whole coils is still allowed, and there is no excuse for missing it by much."""
    rng = random.Random(11)
    coils = [coil(f"C{i}", width_mm=rng.choice([1250, 1219, 1500]), weight_kg=rng.randint(12_000, 24_000)) for i in range(12)]
    orders = [order(f"O{i}", width_mm=rng.randint(60, 420), weight_kg=rng.randint(2_000, 20_000)) for i in range(16)]
    whole, parts = (compile_instance(Settings(allow_partial=x), coils, orders) for x in (False, True))
    least = solve(whole.instance, 4, workers=2).evaluation.total
    costs = (solve(parts.instance, seconds, workers=2).evaluation.total for seconds in (5, 10, 15))
    assert any(cost < 1.03 * least for cost in costs)


def test_the_buying_advice_sees_strips_that_fill_a_coil_exactly() -> None:
    """Widths in thousandths of an inch are finer than the grid of the calculation."""
    rows = [
        order("A", thickness_mm=0.075 * INCH, width_mm=22.714 * INCH, weight_kg=9_072),
        order("B", thickness_mm=0.075 * INCH, width_mm=37.286 * INCH, weight_kg=14_891),
    ]
    c = coil(thickness_mm=0.075 * INCH, width_mm=60.5 * INCH)
    s = Settings.in_inches()
    (group,) = advise(compile_instance(s, [c], rows), step_mm=INCH)
    (stock,) = [w for w in group["widths"] if w["in_stock"]]
    edges = 2 * band_for(s, c.thickness_mm).edge_trim_mm / c.width_mm * (100 - s.scrap_value_pct)
    assert stock["loss_pct"] == pytest.approx(edges, abs=0.02)


def test_a_floor_survives_a_price_that_passes_a_power_of_ten() -> None:
    coils, orders = [coil("C1"), coil("C2", width_mm=1000)], [order("A"), order("B", width_mm=310, weight_kg=9_000)]
    old = compile_instance(Settings(price_per_kg=9.9), coils, orders)
    for seconds in (2, 6, 15):  # a busy machine needs longer
        if (res := solve(old.instance, seconds, workers=1)).total_floor.value > 0:
            break
    before = res.total_floor.value / old.instance.units_per_currency
    for price in (9.99, 10.0, 10.1):
        now = compile_instance(Settings(price_per_kg=price), coils, orders)
        carried = carry_floor(old.instance, now.instance, res.total_floor, "total").value / now.instance.units_per_currency
        assert 0.97 * before < carried < 1.05 * before


def test_the_planner_cuts_runs_with_the_same_knives_behind_each_other() -> None:
    comp = compile_instance(
        Settings(), [coil(f"C{i}") for i in range(6)], [order("A", weight_kg=50_000), order("B", width_mm=310)]
    )
    runs = [Run(c, comp.instance.coils[c].weight_g, ((o, n),), 0, 1) for c, o, n in [(0, 1, 3), (3, 0, 4), (4, 1, 3), (1, 0, 4)]]
    assert [r.coil for r in in_cutting_order(comp.instance, runs)] == [0, 4, 1, 3]
    setups = [r["setup"] for r in plan_view(comp, solve(comp.instance, 2, workers=1).runs)["runs"]]
    assert setups == sorted(setups)


def test_the_quick_plan_mixes_orders_when_all_coils_are_equal() -> None:
    comp = compile_instance(
        Settings(), [coil(f"C{i}") for i in range(40)], [order(f"O{i}", width_mm=200, weight_kg=2_000) for i in range(300)]
    )
    everything = list(range(40)), list(range(300))
    runs = complete(comp.instance, [], [], *everything, 2.0, longest=20.0)
    short = sum(g > 0 for g in evaluate(comp.instance, runs).short_g)
    assert short <= 80  # a run has room for six strips, so no plan serves more than 240 orders


def test_a_huge_weight_of_shortages_still_fits_the_numbers_of_a_certificate() -> None:
    comp = compile_instance(
        Settings(shortage_factor=1000), [coil()], [order(f"O{i}", weight_kg=50_000, priority="must") for i in range(20)]
    )
    assert certified(comp, solve(comp.instance, 1, workers=1))["valid"]


def test_an_order_that_may_be_left_out_altogether_is_not_short() -> None:
    comp = compile_instance(Settings(), [coil()], [order("A"), order("B", under_pct=100)])
    runs, _ = to_runs(comp, [RunRow(coil="C1", strips=[{"order": "A", "count": 5}], consumed_kg=6_300)])
    view = plan_view(comp, runs)
    assert view["totals"]["orders_short"] == 0 and [o["state"] for o in view["orders"]] == ["ok", "none"]


@pytest.mark.parametrize("partial", [True, False])
def test_finishing_early_in_a_long_search_still_gives_a_plan(partial: bool) -> None:
    """The first plan of a long search may take its time, but not when the user is already waiting for it."""
    comp = compile_instance(
        Settings(allow_partial=partial),
        [coil(f"C{i}", grade=f"G{i % 3}", width_mm=1000 + 50 * (i % 7)) for i in range(45)],
        [order(f"O{i}", grade=f"G{i % 3}", width_mm=60 + 7 * (i % 50)) for i in range(60)],
    )
    t0 = time.monotonic()
    res = solve(comp.instance, 600, workers=2, should_stop=lambda: True)
    assert time.monotonic() - t0 < 30
    assert res.stopped == "user" and res.evaluation.feasible
    assert res.evaluation.total < 0.3 * evaluate(comp.instance, []).total


def test_finishing_does_not_wait_for_a_proof_when_there_is_a_plan(monkeypatch) -> None:
    """With one worker the next rough plan of a group stands behind its proof, which nobody can interrupt."""
    monkeypatch.setattr(coilmin.search, "WHOLE", (0.05, 0.05))  # parts of coils are allowed after 5 s
    rng = random.Random(3)
    comp = compile_instance(
        Settings(),
        [coil(f"C{i}", width_mm=rng.choice([1000, 1219, 1250, 1500]), weight_kg=rng.randint(8_000, 24_000)) for i in range(120)],
        [order(f"O{i}", width_mm=rng.randint(60, 420), weight_kg=rng.randint(1_500, 16_000)) for i in range(150)],
    )
    t0 = time.monotonic()
    res = solve(comp.instance, 100, workers=1, should_stop=lambda: time.monotonic() - t0 > 5.5)
    assert res.stopped == "user" and res.evaluation.feasible
    assert time.monotonic() - t0 < 14


def test_the_quick_builder_keeps_the_second_run_of_a_coil() -> None:
    comp = compile_instance(Settings(max_runs_per_coil=2, partial_min_run_kg=500), [coil()], [order("A", weight_kg=18_000)])
    inst = comp.instance
    shop = _Shop(inst, [Run(0, 9_000_000, ((0, 6),), 0, 1), Run(0, 9_000_000, ((0, 6),), 0, 1)], [], [0], [0], 1)
    once = _Shop(inst, [Run(0, 9_000_000, ((0, 6),), 0, 1)], [], [0], [0], 1)
    assert shop.runs == once.runs and list(shop.got) == list(once.got)


def test_a_pattern_too_light_to_keep_its_side_strip_is_still_offered() -> None:
    s = Settings(setup_minutes=0, remnant_min_kg=1000, partial_min_run_kg=7000, max_edge_mm=None)
    comp = compile_instance(s, [coil(width_mm=1052, weight_kg=8_000)], [order(width_mm=870, weight_kg=6_600, max_strip_kg=3_500)])
    assert all_columns(comp.instance, Pricer(comp.instance, 1), 0, 400)


def test_a_valuable_currency_does_not_end_the_search_early() -> None:
    coils = [coil("C1", width_mm=1500, weight_kg=4_000), coil("C2", weight_kg=2_500)]
    orders = [order(width_mm=310, weight_kg=1_500)]
    costs = []
    for currency, price in (("XAU", 0.0004), ("USD", 1.0)):
        comp = compile_instance(Settings(currency=currency, price_per_kg=price, line_cost_per_hour=0), coils, orders)
        res = solve(comp.instance, 15, workers=2)
        costs.append(res.evaluation.total / comp.instance.units_per_currency / price)
    assert costs[0] == pytest.approx(costs[1], rel=0.001)
