"""Tests of checker/python/coilmin_check.py, written from docs/CERTIFICATE.md alone.

Three independent sources say what is right: numbers computed by hand (the arithmetic is in the comments), a slow and literal
transcription of the specification at the top of this file, and the claims of the certificates in tests/fixtures.
"""

import ast
import copy
import itertools
import json
import math
import random
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "checker" / "python" / "coilmin_check.py"
FIXTURES = sorted((ROOT / "tests" / "fixtures" / "certificates").glob("*.json"))
sys.path.insert(0, str(CHECKER.parent))

import coilmin_check
from coilmin_check import check

# ------------------------------------------------------------------------------
# The specification, transcribed literally and slowly
# ------------------------------------------------------------------------------


def slow_f(curve, grams):
    for (g0, c0), (g1, c1) in itertools.pairwise(curve):
        if g0 <= grams <= g1:
            return c0 + math.ceil(Fraction((c1 - c0) * (grams - g0), g1 - g0))
    raise AssertionError


def slow_loss_num(coil, orders, run):
    trim = coil["width_nm"] - sum(n * orders[o]["width_nm"] for o, n in run["strips"]) - run["remnant_nm"]
    fill = sum(n * orders[o]["width_nm"] * orders[o]["fill_rate"] for o, n in run["strips"])
    return trim * (coil["cost_rate"] - coil["scrap_rate"]) + run["remnant_nm"] * (coil["cost_rate"] - coil["remnant_rate"]) + fill


def slow_setup(coil, orders, run):
    widths = sorted(orders[o]["width_nm"] for o, n in run["strips"] for _ in range(n))
    return coil["tooling"], tuple(widths), run["remnant_nm"]


def slow_rest_cost(coil, runs):
    rest = coil["weight_g"] - sum(run["consumed_g"] for run in runs)
    return math.ceil(Fraction(rest * coil["return_rate"], 1000)) if rest > 0 else 0


def slow_plan(cert):
    """Sections 3 and 4 for a plan that keeps R1: (broken rules, total cost, metal cost, setups)."""
    rules, coils, orders = cert["rules"], cert["coils"], cert["orders"]
    broken, metal, handling, setups, by_coil = set(), 0, 0, set(), {}
    lo, hi = [0] * len(orders), [0] * len(orders)
    for run in cert["plan"]["runs"]:
        c, strips, remnant, consumed = run["coil"], run["strips"], run["remnant_nm"], run["consumed_g"]
        coil = coils[c]
        width = coil["width_nm"]
        by_coil.setdefault(c, []).append(run)
        trim = width - sum(n * orders[o]["width_nm"] for o, n in strips) - remnant
        if any(o not in cert["eligible"][c] for o, _ in strips):
            broken.add("R2")
        uncut = len(strips) == 1 and strips[0][1] == 1 and remnant == 0 and orders[strips[0][0]]["width_nm"] == width
        if not uncut and trim < 2 * coil["edge_nm"]:
            broken.add("R3")
        a = 1 if remnant > 0 else 0
        b = 1 if coil["max_edge_nm"] is not None and trim > 2 * coil["max_edge_nm"] else 0
        if sum(n for _, n in strips) + a + b > coil["max_strips"]:
            broken.add("R4")
        if remnant != 0:
            allowed = rules["min_remnant_nm"] is not None and remnant >= rules["min_remnant_nm"]
            if not allowed or Fraction(consumed * remnant, width * run["segments"]) < rules["min_remnant_g"]:
                broken.add("R5")
        for o, n in strips:
            strip = Fraction(consumed * orders[o]["width_nm"], width * run["segments"])
            if orders[o]["max_strip_g"] is not None and strip > orders[o]["max_strip_g"]:
                broken.add("R9")
            if orders[o]["min_strip_g"] is not None and strip < orders[o]["min_strip_g"]:
                broken.add("R9")
            delivered = Fraction(consumed * n * orders[o]["width_nm"], width)
            lo[o] += math.floor(delivered)
            hi[o] += math.ceil(delivered)
        metal += math.ceil(Fraction(consumed * slow_loss_num(coil, orders, run), 1000 * width))
        handling += coil["handling_cost"]
        setups.add(slow_setup(coil, orders, run))
    for c, runs in by_coil.items():
        rest = coils[c]["weight_g"] - sum(run["consumed_g"] for run in runs)
        if len(runs) > rules["max_runs_per_coil"] or rest < 0:
            broken.add("R6")
        if rest > 0:
            light = any(run["consumed_g"] < coils[c]["min_run_g"] for run in runs)
            if not coils[c]["allow_partial"] or rest < coils[c]["min_return_g"] or light:
                broken.add("R7")
        metal += slow_rest_cost(coils[c], runs)
    for o, order in enumerate(orders):
        if hi[o] > order["max_g"]:
            broken.add("R8")
        low, high = min(lo[o], order["max_g"]), min(hi[o], order["max_g"])
        inside = [cost for grams, cost in order["curve"] if low < grams < high]
        metal += max([slow_f(order["curve"], low), slow_f(order["curve"], high), *inside])
    return broken, metal + handling + len(setups) * rules["setup_cost"], metal, len(setups)


def slow_best(cert, c, prices, low, top):
    """B(low, top) of section 5 by trying every combination of counts; low is None when limit_o is unlimited."""
    rules, coil, eligible = cert["rules"], cert["coils"][c], cert["eligible"][c]
    orders = [cert["orders"][o] for o in eligible]
    width, max_strips, max_edge = coil["width_nm"], coil["max_strips"], coil["max_edge_nm"]
    cap = width - 2 * coil["edge_nm"]
    credit = max(0, coil["remnant_rate"] - coil["scrap_rate"])
    g = slow_grid(cert, c)
    units = [order["width_nm"] // g for order in orders]
    gains = [
        math.ceil(Fraction(order["width_nm"] * (coil["cost_rate"] - coil["scrap_rate"] + prices[o] - order["fill_rate"]), g))
        for o, order in zip(eligible, orders, strict=True)
    ]
    m, spill = cap // g, max(order["width_nm"] % g for order in orders)
    limits = [max_strips if low is None else order["max_g"] * width // (low * order["width_nm"]) for order in orders]
    best = None
    for counts in itertools.product(*(range(min(limit, max_strips) + 1) for limit in limits)):
        s, n = sum(map(int.__mul__, counts, units)), sum(counts)
        if s > m or n > max_strips:
            continue
        if n == max_strips and max_edge is not None and g * s + n * spill < width - 2 * max_edge:
            continue
        x, bonus = cap - g * s, 0
        wide = rules["min_remnant_nm"] is not None and x >= rules["min_remnant_nm"]
        if wide and n < max_strips and x * top >= rules["min_remnant_g"] * width:
            bonus = math.ceil(Fraction(x * credit, g))
        earned = sum(map(int.__mul__, counts, gains)) + bonus
        best = earned if best is None else max(best, earned)
    for order, limit, gain in zip(orders, limits, gains, strict=True):
        if order["width_nm"] == width and limit >= 1:
            best = max(best, gain)
    return best


def slow_grid(cert, c):
    coil = cert["coils"][c]
    cap, g = coil["width_nm"] - 2 * coil["edge_nm"], 0
    for o in cert["eligible"][c]:
        g = math.gcd(g, cert["orders"][o]["width_nm"])
    return math.ceil(Fraction(cap, 20000)) if cap // g > 20000 else g


def slow_term(cert, c, claim, handling):
    coil = cert["coils"][c]
    if not cert["eligible"][c]:
        return 0
    width, weight, metal = coil["width_nm"], coil["weight_g"], coil["cost_rate"] - coil["scrap_rate"]
    g = slow_grid(cert, c)

    def value(low, top):
        best = slow_best(cert, c, claim["prices"], low, top)
        num = top * (width * metal - g * best) + (weight - top) * coil["return_rate"] * width
        return handling + math.floor(Fraction(num, 1000 * width))

    if cert["rules"]["max_runs_per_coil"] > 1:
        return min(0, value(None, weight))
    values = [0, value(weight, weight)]
    first, last = max(1, coil["min_run_g"]), weight - max(1, coil["min_return_g"])
    if coil["allow_partial"] and first <= last:
        low = first
        for level in [level for level in claim["levels"][c] if first <= level < last] + [last]:
            values.append(value(low, level))
            low = level + 1
    return min(values)


def slow_floor(cert, name):
    claim, orders, rules = cert["claims"][name], cert["orders"], cert["rules"]
    result = sum(
        min(cost + math.floor(Fraction(p * grams, 1000)) for grams, cost in order["curve"])
        for order, p in zip(orders, claim["prices"], strict=True)
    )
    for tooling in {coil["tooling"] for coil in cert["coils"]}:
        terms, locked_setups, locked = 0, set(), False
        for c, coil in enumerate(cert["coils"]):
            if coil["tooling"] != tooling:
                continue
            handling = coil["handling_cost"] if name == "total" else 0
            if not coil["locked"]:
                terms += slow_term(cert, c, claim, handling)
                continue
            locked = True
            runs = [run for run in cert["plan"]["runs"] if run["coil"] == c]
            terms += slow_rest_cost(coil, runs)
            for run in runs:
                locked_setups.add(slow_setup(coil, orders, run))
                paid = sum(n * orders[o]["width_nm"] * claim["prices"][o] for o, n in run["strips"])
                num = run["consumed_g"] * (slow_loss_num(coil, orders, run) - paid)
                terms += handling + math.floor(Fraction(num, 1000 * coil["width_nm"]))
        if name == "metal":
            result += terms
        elif locked:
            result += rules["setup_cost"] * len(locked_setups) + terms
        else:
            result += min(0, rules["setup_cost"] + terms)
    return max(0, result)


# ------------------------------------------------------------------------------
# Miniature certificates
# ------------------------------------------------------------------------------


def order(width, max_g, curve, **changes):
    result = {"id": f"O{width}", "width_nm": width, "target_g": max_g, "min_g": max_g, "max_g": max_g, "curve": curve}
    return result | {"fill_rate": 0, "min_strip_g": None, "max_strip_g": None} | changes


def coil(**changes):
    result = {"id": "C0", "tooling": "steel 3 mm", "width_nm": 100, "weight_g": 1000, "edge_nm": 5, "max_edge_nm": None}
    result |= {
        "max_strips": 10,
        "cost_rate": 3000,
        "scrap_rate": 1000,
        "remnant_rate": 2000,
        "handling_cost": 7,
        "return_rate": 0,
    }
    return result | {"allow_partial": False, "min_run_g": 0, "min_return_g": 0, "locked": False} | changes


def run(strips, coil=0, consumed=1000, remnant=0, segments=1):
    return {"coil": coil, "consumed_g": consumed, "strips": strips, "remnant_nm": remnant, "segments": segments}


def certificate(coils, orders, runs, total, metal, prices, levels=None, eligible=None, **rules):
    """total and metal are (cost, floor); both claims use the same prices and levels."""
    claim = {"prices": prices, "levels": levels or [[] for _ in coils]}
    # Through JSON, so that the two claims do not share their lists.
    return json.loads(
        json.dumps(
            {
                "format": "coilmin-certificate",
                "version": 1,
                "title": "miniature",
                "created_at": "2026-12-23T10:00:00Z",
                "currency": "USD",
                "units_per_currency": 1,
                "display": {"width": "mm", "weight": "kg"},
                "rules": {"min_remnant_nm": None, "min_remnant_g": 0, "setup_cost": 11, "max_runs_per_coil": 1} | rules,
                "coils": [c | {"id": f"C{i}"} for i, c in enumerate(coils)],
                "orders": [o | {"id": f"O{i}"} for i, o in enumerate(orders)],
                "eligible": eligible or [list(range(len(orders))) for _ in coils],
                "plan": {"runs": runs},
                "claims": {
                    "total": {"cost": total[0], "floor": total[1], **claim},
                    "metal": {"cost": metal[0], "floor": metal[1], **claim},
                },
            }
        )
    )


def base(**coil_changes):
    """One coil, one order, three strips; nothing can be better.

    Plan: used = 3*30 = 90, trim = 100-90 = 10 = both edges. K = 3000-1000 = 2000, loss_num = 10*2000 = 20000,
    run_metal = 1000*20000/(1000*100) = 200. Delivered 1000*90/100 = 900 g exactly, order_cost = f(900) = 0.
    metal = 200, total = 200 + 7 handling + 11 setup = 218.
    Floor at price 1000: D = min(5000 + 0, 0 + 1000*900/1000) = 900. Grid 30, cap 90, m = 3, limit = 900*100/(1000*30) = 3,
    gain = 30*(2000+1000)/30 = 3000, B = 9000, value without H = 1000*(100*2000 - 30*9000)/(1000*100) = -700.
    metal: 900 - 700 = 200. total: 900 + min(0, 11 + 7 - 700) = 218.
    """
    return certificate(
        [coil(**coil_changes)], [order(30, 900, [[0, 5000], [900, 0]])], [run([[0, 3]])], (218, 218), (200, 200), [1000]
    )


def with_remnant(min_remnant_g=300):
    """Two strips and a remnant of 30 nm, the widest that leaves the edges.

    Plan: used = 60, X = 30, trim = 10, R = 3000-2000 = 1000, loss_num = 10*2000 + 30*1000 = 50000, metal = 500, total = 518.
    The remnant weighs 1000*30/100 = 300 g. Delivered 600 g, so no order cost.
    Floor at price 3000: D = min(5000, 1800) = 1800, gain = 2000+3000 = 5000, limit = 600*100/(1000*30) = 2, credit = 1000.
    Two strips leave x = 30: 10000 + 30*1000/30 = 11000; one strip leaves x = 60: 5000 + 2000 = 7000. B = 11000,
    value = (200000 - 330000)/100 = -1300. metal: 1800-1300 = 500, total: 1800 + (18-1300) = 518.
    """
    result = certificate(
        [coil()],
        [order(30, 600, [[0, 5000], [600, 0]])],
        [run([[0, 2]], remnant=30)],
        (518, 518),
        (500, 500),
        [3000],
        min_remnant_nm=20,
    )
    result["rules"]["min_remnant_g"] = min_remnant_g
    return result


def with_rest(levels=(500,)):
    """Half of the coil is cut, the rest goes back to stock for 50 per kg.

    Plan: 500 g, trim 10, metal = 500*20000/100000 = 100; rest 500 g costs 500*50/1000 = 25. Delivered 500*90/100 = 450 g.
    metal = 125, total = 143.
    Floor at price 1000: D = min(5000, 450) = 450, gain = 3000. Partial runs consume 300 to 800 g. With the level 500:
      whole coil:  limit = 450*100/(1000*30) = 1, B = 3000, value = (200000-90000)/100 = 1100
      [300, 500]:  limit = 450*100/(300*30) = 5, B = 9000, value = 500*(200000-270000)/100000 + 500*50/1000 = -350+25 = -325
      [501, 800]:  limit = 45000/(501*30) = 2.99 -> 2, B = 6000, value = 800*(200000-180000)/100000 + 200*50/1000 = 160+10 = 170
    metal: 450-325 = 125, total: 450 + 18 - 325 = 143.
    """
    partial = coil(allow_partial=True, min_run_g=300, min_return_g=200, return_rate=50)
    plan = [run([[0, 3]], consumed=500)]
    return certificate(
        [partial], [order(30, 450, [[0, 5000], [450, 0]])], plan, (143, 143), (125, 125), [1000], levels=[list(levels)]
    )


def with_uncut(fill_rate=500):
    """The coil already has the ordered width.

    Plan: trim = 0, loss_num = 1*100*500 (fill rate) = 50000, metal = 500, total = 518.
    Floor at price 1000: D = min(5000, 1000) = 1000. Grid 100, cap 90, so m = 0 and only the uncut run is left:
    gain = 100*(2000+1000-500)/100 = 2500, value = (200000-250000)/100 = -500. metal 500, total 1000+18-500 = 518.
    """
    wide = order(100, 1000, [[0, 5000], [1000, 0]], fill_rate=fill_rate)
    return certificate([coil(max_edge_nm=5)], [wide], [run([[0, 1]])], (518, 518), (500, 500), [1000])


def with_two_runs():
    """max_runs_per_coil = 2: two halves of one coil with different setups.

    Plan: each run 500 g with trim 10: 100 each. Delivered 500*90/100 = 450 g of both orders.
    metal = 200, total = 200 + 2*7 + 2*11 = 236.
    Floor at price 1000: D = 450+450. Grid gcd(30, 45) = 15, m = 6, gains 30*3000/15 = 6000 and 45*3000/15 = 9000 for 2 and 3
    units, B = 18000, value = (200000 - 15*18000)/100 = -700. metal = 200; total = 900 + (7+11-700) = 218: the floor
    knows only one run and one setup.
    """
    orders = [order(30, 450, [[0, 5000], [450, 0]]), order(45, 450, [[0, 5000], [450, 0]])]
    runs = [run([[0, 3]], consumed=500), run([[1, 2]], consumed=500)]
    return certificate([coil()], orders, runs, (236, 218), (200, 200), [1000, 1000], levels=[[300, 600]], max_runs_per_coil=2)


def with_scrap_strip():
    """A single strip next to so much trim that the surplus must be wound as a strip of its own.

    Plan: trim = 70 > 2*10, so one strip and one scrap strip fill both places. metal = 70*2000*1000/100000 = 1400, delivered 300 g:
    f(300) = 5000 + ceil(-5000*300/600) = 2500. metal = 3900, total = 3918.
    Floor at price 8333: D = min(5000, floor(4999.8)) = 4999, gain = 10333. Two strips would use 60 < 100-2*10 and are refused, so
    B = 10333, value = floor((200000 - 309990)/100) = -1100. metal = 3899, total = 4999 + 18 - 1100 = 3917.
    """
    narrow = coil(max_strips=2, max_edge_nm=10)
    return certificate([narrow], [order(30, 600, [[0, 5000], [600, 0]])], [run([[0, 1]])], (3918, 3917), (3900, 3899), [8333])


def with_lock():
    """A poor run is locked, so the floor speaks about plans with that run.

    Plan: 2 strips, trim 40: 800. Delivered 600 of 900 g: f(600) = 5000 + ceil(-3333.3) = 1667. metal = 2467, total = 2485.
    Floor at price 5555: D = min(5000, floor(4999.5)) = 4999; the run is 1000*(40*2000 - 2*30*5555)/100000 = -2533.
    metal = 2466, total = 4999 + 7 + 11 - 2533 = 2484.
    """
    curve = [[0, 5000], [900, 0]]
    return certificate([coil(locked=True)], [order(30, 900, curve)], [run([[0, 2]])], (2485, 2484), (2467, 2466), [5555])


def with_coarse_grid(max_edge=None):
    """Widths without a useful common divisor.

    gcd(300040, 199999) = 1 gives 1000000 steps, too many: grid = ceil(1000000/20000) = 50, m = 20000.
    Units 6000 (rest 40) and 3999 (rest 49), spill 49. Gains at price 1000: ceil(300040*3000/50) = 18002400 and
    ceil(199999*3000/50) = 11999940. Limits: 601*10^6/(1000*300040) = 2 and 401*10^6/(1000*199999) = 2.
    On the grid 2+2 strips fit (19998 units) although 1000078 nm do not: B = 60004680,
    value = floor((2*10^9 - 50*60004680)/10^6) = floor(-1000.234) = -1001.
    D = min(3000, 0+601) + min(3000, 50+401) = 1052. metal = 51, total = 1052 + 18 - 1001 = 69.
    Plan: 2+1 strips, trim 199921: ceil(399.842) = 400. Delivered 600.08 g and 199.999 g, so lo = 600, 199 and hi = 601, 200:
    3000 - 3000*600/601 = 4.99 -> 5 and 3000 - 2950*199/401 = 1536.03 -> 1537. metal = 1942, total = 1960.
    With max_edge = 0 a pattern of 4 = max_strips strips needs 50*19998 + 4*49 = 1000096 >= 1000000, which only the spill makes true.
    """
    wide = coil(width_nm=1000000, edge_nm=0, max_edge_nm=max_edge, max_strips=4)
    orders = [order(300040, 601, [[0, 3000], [601, 0]]), order(199999, 401, [[0, 3000], [401, 50]])]
    return certificate([wide], orders, [run([[0, 2], [1, 1]])], (1960, 69), (1942, 51), [1000, 1000])


def with_peak():
    """A curve that goes up and down again: the peak at 600 g lies between the smallest and the largest possible delivery.

    One strip on 999 g and one on 1001 g deliver 299.7 + 300.3 g: lo = 299+300, hi = 300+301. f(599) = f(601) = 0, but the point
    [600, 500] is inside, so the order costs 500. Runs: ceil(999*70*2000/100000) = 1399 and ceil(1401.4) = 1402.
    metal = 3301, total = 3301 + 14 + 11 (one setup) = 3326.
    Floor at price 500 without help from the coils: D = min(3000, 299, 800, 300, 450) = 299. gain = 2500, three strips give
    7500, value = 7 + (200000-225000)/100 per kilogram: whole coils 999 g -> limit 900*100/(999*30) = 3.003 -> 3 and
    1001 g -> 2.997 -> 2, B = 5000, no gain. metal: 299 + floor(999*-0.25) = 299-250 = 49; total: 299 + min(0, 11+7-250) = 67.
    """
    curve = [[0, 3000], [599, 0], [600, 500], [601, 0], [900, 0]]
    coils = [coil(weight_g=999), coil(weight_g=1001)]
    runs = [run([[0, 1]], consumed=999), run([[0, 1]], coil=1, consumed=1001)]
    return certificate(coils, [order(30, 900, curve)], runs, (3326, 67), (3301, 49), [500])


MINIATURES = {
    "base": base,
    "remnant": with_remnant,
    "rest": with_rest,
    "uncut": with_uncut,
    "two runs": with_two_runs,
    "scrap strip": with_scrap_strip,
    "lock": with_lock,
    "coarse grid": with_coarse_grid,
    "coarse grid, spill": lambda: with_coarse_grid(max_edge=0),
    "peak": with_peak,
}


def codes(cert):
    return {problem["code"] for problem in check(cert)["problems"]}


def broken_rules(cert):
    """The rules a plan breaks. A changed plan usually costs something else, so COST and FLOOR are left out."""
    return codes(cert) - {"COST", "FLOOR"}


def numbers(result):
    return [(result[name]["cost"], result[name]["floor"]) for name in ("total", "metal")]


def changed(cert, path, value):
    cert = copy.deepcopy(cert)
    holder = cert
    for key in path[:-1]:
        holder = holder[key]
    holder[path[-1]] = value
    return cert


@pytest.mark.parametrize("name", MINIATURES)
def test_miniatures_have_the_numbers_computed_by_hand(name):
    cert = MINIATURES[name]()
    result = check(cert)
    assert result["problems"] == []
    assert result["valid"] is True
    # The claims hold the numbers computed by hand; "valid" alone would also accept a claimed floor that is too low.
    assert numbers(result) == [(cert["claims"][n]["cost"], cert["claims"][n]["floor"]) for n in ("total", "metal")]


@pytest.mark.parametrize("name", MINIATURES)
def test_miniatures_agree_with_the_slow_transcription(name):
    cert = MINIATURES[name]()
    broken, total, metal, setups = slow_plan(cert)
    result = check(cert)
    assert not broken
    assert numbers(result) == [(total, slow_floor(cert, "total")), (metal, slow_floor(cert, "metal"))]
    assert result["setups"] == setups


@pytest.mark.parametrize("path", FIXTURES, ids=lambda path: path.stem)
def test_fixtures_have_the_claimed_numbers(path):
    cert = json.loads(path.read_text())
    result = check(cert)
    assert result["problems"] == []
    assert numbers(result) == [(cert["claims"][n]["cost"], cert["claims"][n]["floor"]) for n in ("total", "metal")]


def test_there_are_fixtures():
    assert len(FIXTURES) > 10


# ------------------------------------------------------------------------------
# Rules R1 to R9
# ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_run",
    [
        run([[0, 3]], coil=1),
        run([[0, 3]], coil=-1),
        run([]),
        run([[0, 3]], consumed=0),
        run([[0, 3]], consumed=-1000),
        run([[0, 3]], segments=0),
        run([[0, 0]]),
        run([[0, -3]]),
        run([[0, 1], [0, 2]]),
        run([[1, 1], [0, 2]]),
    ],
    ids=[
        "coil 1",
        "coil -1",
        "no strips",
        "0 g",
        "negative g",
        "0 segments",
        "count 0",
        "count -3",
        "order twice",
        "not ascending",
    ],
)
def test_r1(bad_run):
    cert = base()
    cert["orders"].append(order(45, 900, [[0, 0], [900, 0]], id="O1"))
    cert["eligible"] = [[0, 1]]
    for claim in cert["claims"].values():
        claim["prices"].append(0)
    assert broken_rules(cert) == set()
    cert["plan"]["runs"] = [bad_run]
    assert broken_rules(cert) == {"R1"}


def test_a_run_that_breaks_r1_is_left_out_of_everything_else():
    # The first run alone would leave a rest that this coil may not have, but the weight of the second run is not known.
    cert = with_two_runs()
    cert["plan"]["runs"][1]["segments"] = 0
    result = check(cert)
    assert broken_rules(cert) == {"R1"}
    # The cost is that of the first run: 100, 7 handling, 11 setup, and 5000 because nothing of the second order is delivered.
    assert (result["total"]["cost"], result["metal"]["cost"]) == (5118, 5100)


def test_r2_order_not_eligible():
    # Without eligible orders the coil's term is 0, so the floor is D = 900 for both claims.
    cert = changed(base(), ["eligible"], [[]])
    result = check(cert)
    assert broken_rules(cert) == {"R2"}
    assert result["total"]["floor"] == result["metal"]["floor"] == 900


@pytest.mark.parametrize("missing", [1, -1, 2**53 - 1])
def test_r2_order_does_not_exist(missing):
    cert = base()
    cert["plan"]["runs"] = [run([[missing, 3]])]
    assert broken_rules(cert) == {"R2"}


def test_r3_edges():
    # Three strips leave exactly 2*5; one nanometre more edge is too much.
    assert broken_rules(changed(base(), ["coils", 0, "edge_nm"], 6)) == {"R3"}
    assert broken_rules(changed(base(), ["orders", 0, "width_nm"], 34)) >= {"R3"}


def test_r3_uncut_run_needs_no_edges():
    cert = with_uncut()
    assert check(cert)["valid"]
    # One nanometre narrower and it is an ordinary strip without room for the edges.
    assert broken_rules(changed(cert, ["orders", 0, "width_nm"], 99)) == {"R3"}
    # Two strips that fill the coil are not an uncut run either.
    halves = changed(cert, ["orders", 0, "width_nm"], 50)
    halves["plan"]["runs"] = [run([[0, 2]])]
    assert broken_rules(halves) == {"R3"}


def test_r4_strip_places():
    assert broken_rules(changed(base(), ["coils", 0, "max_strips"], 3)) == set()
    assert broken_rules(changed(base(), ["coils", 0, "max_strips"], 2)) == {"R4"}


def test_r4_counts_the_remnant():
    assert broken_rules(changed(with_remnant(), ["coils", 0, "max_strips"], 3)) == set()
    assert broken_rules(changed(with_remnant(), ["coils", 0, "max_strips"], 2)) == {"R4"}


def test_r4_counts_the_scrap_strip():
    cert = with_scrap_strip()
    cert["plan"]["runs"] = [run([[0, 2]])]  # trim 40
    assert broken_rules(cert) == {"R4"}  # 2 strips + 1 scrap strip on 2 places
    assert broken_rules(changed(cert, ["coils", 0, "max_strips"], 3)) == set()
    assert broken_rules(changed(cert, ["coils", 0, "max_edge_nm"], 19)) == {"R4"}
    assert broken_rules(changed(cert, ["coils", 0, "max_edge_nm"], 20)) == set()  # 40 = 2*20 can be wound
    assert broken_rules(changed(cert, ["coils", 0, "max_edge_nm"], None)) == set()


def test_r4_counts_remnant_and_scrap_strip_together():
    cert = with_remnant()
    cert["coils"][0] |= {"max_edge_nm": 5, "max_strips": 3}
    assert broken_rules(cert) == set()  # trim 10 = 2*5
    cert["plan"]["runs"] = [run([[0, 2]], remnant=29)]  # trim 11
    cert["rules"]["min_remnant_g"] = 0
    assert broken_rules(cert) == {"R4"}
    assert broken_rules(changed(cert, ["coils", 0, "max_strips"], 4)) == set()


def test_r5_remnant():
    cert = with_remnant()
    assert broken_rules(changed(cert, ["rules", "min_remnant_nm"], None)) == {"R5"}
    assert broken_rules(changed(cert, ["rules", "min_remnant_nm"], 30)) == set()
    assert broken_rules(changed(cert, ["rules", "min_remnant_nm"], 31)) == {"R5"}
    assert broken_rules(changed(cert, ["rules", "min_remnant_g"], 301)) == {"R5"}
    # Cut into two lengths the remnant is two pieces of 150 g.
    halves = changed(cert, ["plan", "runs", 0, "segments"], 2)
    assert broken_rules(halves) == {"R5"}
    assert broken_rules(changed(halves, ["rules", "min_remnant_g"], 150)) == set()


def test_r5_negative_remnant():
    # 4*30 nm + (-30) nm: the arithmetic would leave 10 nm for the edges.
    cert = with_remnant()
    cert["plan"]["runs"] = [run([[0, 4]], remnant=-30)]
    assert "R5" in broken_rules(cert)


def test_r6_number_of_runs():
    assert broken_rules(changed(with_two_runs(), ["rules", "max_runs_per_coil"], 1)) == {"R6"}


def test_r6_weight():
    assert broken_rules(changed(with_two_runs(), ["coils", 0, "weight_g"], 999)) == {"R6"}


def test_r7_rest():
    cert = with_rest()
    path = ["coils", 0]
    assert broken_rules(changed(cert, [*path, "allow_partial"], False)) == {"R7"}
    assert broken_rules(changed(cert, [*path, "min_return_g"], 500)) == set()
    assert broken_rules(changed(cert, [*path, "min_return_g"], 501)) == {"R7"}
    assert broken_rules(changed(cert, [*path, "min_run_g"], 500)) == set()
    assert broken_rules(changed(cert, [*path, "min_run_g"], 501)) == {"R7"}


def test_r7_does_not_apply_to_a_coil_that_is_used_up():
    assert check(base(min_run_g=5000, min_return_g=5000))["valid"]


def test_r7_every_run_must_be_heavy_enough():
    cert = with_two_runs()
    cert["coils"][0] |= {"allow_partial": True, "min_run_g": 450}
    cert["plan"]["runs"] = [run([[0, 3]], consumed=500), run([[1, 2]], consumed=449)]
    assert broken_rules(cert) == {"R7"}
    cert["plan"]["runs"][1]["consumed_g"] = 450
    assert broken_rules(cert) == set()


def test_r8_rounds_the_delivery_up():
    # 1001 g * 90/100 = 900.9 g counts as 901 g; 1000 g deliver exactly the 900 g allowed.
    cert = base(weight_g=1001)
    cert["plan"]["runs"] = [run([[0, 3]], consumed=1001)]
    assert broken_rules(cert) == {"R8"}
    # For the cost the delivery is capped at max_g: f(900) = 0. metal = ceil(1001*20000/100000) = 201 (200.2).
    assert check(cert)["metal"]["cost"] == 201
    assert check(cert)["orders"] == [{"id": "O0", "delivered_lo": 900, "delivered_hi": 901, "short": 0}]


def test_r8_rounds_every_run_up():
    # 333 g * 30/100 = 99.9 g in each of three runs: 300 g by rounding every run up, 299.7 g in truth.
    cert = base()
    cert["rules"]["max_runs_per_coil"] = 3
    cert["coils"][0]["allow_partial"] = True
    cert["orders"][0] |= {"max_g": 300, "min_g": 0, "curve": [[0, 0], [300, 0]]}
    cert["plan"]["runs"] = [run([[0, 1]], consumed=333) for _ in range(3)]
    assert broken_rules(cert) == set()
    assert check(cert)["orders"] == [{"id": "O0", "delivered_lo": 297, "delivered_hi": 300, "short": 0}]
    cert["orders"][0] |= {"max_g": 299, "curve": [[0, 0], [299, 0]]}
    assert broken_rules(cert) == {"R8"}


def test_r9_strip_weight():
    # One strip weighs 1000*30/100 = 300 g, or 150 g when the run is cut into two lengths.
    path = ["orders", 0]
    assert broken_rules(changed(base(), [*path, "max_strip_g"], 300)) == set()
    assert broken_rules(changed(base(), [*path, "max_strip_g"], 299)) == {"R9"}
    assert broken_rules(changed(base(), [*path, "min_strip_g"], 300)) == set()
    assert broken_rules(changed(base(), [*path, "min_strip_g"], 301)) == {"R9"}
    halves = changed(base(), ["plan", "runs", 0, "segments"], 2)
    assert broken_rules(changed(halves, [*path, "max_strip_g"], 150)) == set()
    assert broken_rules(changed(halves, [*path, "min_strip_g"], 151)) == {"R9"}


def test_r9_is_exact():
    # 1001 g: a strip weighs 300.3 g, more than 300 and less than 301.
    cert = base(weight_g=1001)
    cert["orders"][0] |= {"max_g": 901, "curve": [[0, 5000], [901, 0]]}
    cert["plan"]["runs"] = [run([[0, 3]], consumed=1001)]
    assert broken_rules(changed(cert, ["orders", 0, "max_strip_g"], 301)) == set()
    assert broken_rules(changed(cert, ["orders", 0, "max_strip_g"], 300)) == {"R9"}
    assert broken_rules(changed(cert, ["orders", 0, "min_strip_g"], 300)) == set()
    assert broken_rules(changed(cert, ["orders", 0, "min_strip_g"], 301)) == {"R9"}


# ------------------------------------------------------------------------------
# COST and FLOOR
# ------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["total", "metal"])
def test_cost_must_be_exact(name):
    cost = base()["claims"][name]["cost"]
    for wrong in (cost - 1, cost + 1):
        assert codes(changed(base(), ["claims", name, "cost"], wrong)) == {"COST"}


@pytest.mark.parametrize("name", ["total", "metal"])
def test_floor_may_be_claimed_lower_but_not_higher(name):
    floor = base()["claims"][name]["floor"]
    assert codes(changed(base(), ["claims", name, "floor"], floor + 1)) == {"FLOOR"}
    assert check(changed(base(), ["claims", name, "floor"], floor - 1))["valid"]


def test_a_floor_needs_good_prices():
    # Price 0: D = 0, gain = 2000, B = 6000, value = 7 + (200000-180000)/100 > 0. Nothing is proven.
    cert = changed(base(), ["claims", "total", "prices"], [0])
    result = check(cert)
    assert codes(cert) == {"FLOOR"}
    assert numbers(result) == [(218, 0), (200, 200)]


def test_a_negative_price():
    # D = min(5000, -900) = -900, the coil earns less than nothing, and a floor is never below 0.
    cert = changed(base(), ["claims", "total", "prices"], [-1000])
    assert check(cert)["total"]["floor"] == 0


def test_an_order_part_uses_the_inner_points_of_the_curve():
    # No coils: the floor is D and the plan costs f(0) = 1000. At price 500 the points give 1000, 900+200, 100+300, 0+450.
    curve = [[0, 1000], [400, 900], [600, 100], [900, 0]]
    cert = certificate([], [order(30, 900, curve)], [], (1000, 400), (1000, 1000), [500], eligible=[])
    # At price 1667: 1000, 900+666, 100+1000, 0+1500.
    cert["claims"]["metal"]["prices"] = [1667]
    result = check(cert)
    assert result["valid"]
    assert numbers(result) == [(1000, 400), (1000, 1000)]
    # At price -2000: 1000, 900-800, 100-1200, -1800.
    cert["claims"]["total"]["prices"] = [-2000]
    assert check(cert)["total"]["floor"] == 0


def test_without_levels_the_floor_of_a_partial_coil_is_weaker():
    # One range [300, 800]: limit 5, B = 9000, value = 800*(-70000)/100000 + 200*50/1000 = -560+10 = -550.
    # metal: 450-550 < 0; total: 450 + 18 - 550 < 0.
    result = check(with_rest(levels=[]))
    assert numbers(result) == [(143, 0), (125, 0)]


def test_levels_outside_the_partial_range_are_ignored():
    # Partial runs consume 300 to 800 g, so only 500 cuts; 800 is the last weight and leaves nothing behind it.
    assert numbers(check(with_rest(levels=[299, 500, 800, 999]))) == [(143, 143), (125, 125)]


def test_a_remnant_that_is_too_light_is_no_help():
    # At 301 g the 30 nm remnant is too light. Two strips earn 10000, one strip and 60 nm earn 7000: value = (200000-300000)/100.
    # Without the remnant the plan loses 40*2000 -> 800.
    cert = with_remnant(min_remnant_g=301)
    cert["plan"]["runs"] = [run([[0, 2]])]
    assert numbers(check(cert)) == [(818, 818), (800, 800)]


def test_a_remnant_needs_a_strip_place():
    # On two places two strips leave no place for the remnant: the same numbers as with a remnant that is too light.
    cert = with_remnant()
    cert["coils"][0]["max_strips"] = 2
    cert["plan"]["runs"] = [run([[0, 2]])]
    assert numbers(check(cert)) == [(818, 818), (800, 800)]


def test_the_scrap_strip_needs_a_place_in_the_floor():
    # With three places two strips are possible: B = 20666, value = floor((200000-619980)/100) = -4200.
    cert = with_scrap_strip()
    cert["coils"][0]["max_strips"] = 3
    assert numbers(check(cert)) == [(3918, 4999 + 18 - 4200), (3900, 4999 - 4200)]


def test_two_runs_ignore_the_limits_of_the_orders():
    # With one run per coil the limit of each order is 450*100/(1000*30) = 1 and 450*100/(1000*45) = 1: B = 15000 and
    # value = (200000 - 15*15000)/100 = -250. With two runs the limits do not hold.
    cert = with_two_runs()
    assert check(cert)["metal"]["floor"] == 200
    cert["rules"]["max_runs_per_coil"] = 1
    assert check(cert)["metal"]["floor"] == 900 - 250


def test_setups():
    # Two coils, 1800 g ordered. Orders of the same width are interchangeable in a setup.
    orders = [order(30, 900, [[0, 5000], [900, 0]]), order(30, 900, [[0, 5000], [900, 0]])]
    runs = [run([[0, 3]]), run([[1, 3]], coil=1)]
    # metal 2*200, total 400 + 2*7 + 11. Floor: 1800 - 2*700 for metal, 1800 + 11 + 2*(7-700) for total.
    cert = certificate([coil(), coil()], orders, runs, (425, 425), (400, 400), [1000, 1000])
    assert numbers(check(cert)) == [(425, 425), (400, 400)]
    assert check(cert)["setups"] == 1
    # The same strips in another mix are still the same setup.
    cert["plan"]["runs"] = [run([[0, 1], [1, 2]]), run([[0, 2], [1, 1]], coil=1)]
    assert check(cert)["valid"]
    # Another tooling needs a second setup, in the plan and in the floor.
    other = changed(cert, ["coils", 1, "tooling"], "aluminium 1 mm")
    assert numbers(check(other)) == [(436, 436), (400, 400)]
    assert check(other)["setups"] == 2
    # So does another remnant width.
    cert["rules"]["min_remnant_nm"] = 20
    cert["plan"]["runs"] = [run([[0, 2]], remnant=30), run([[0, 1], [1, 1]], coil=1, remnant=29)]
    assert check(cert)["setups"] == 2


# ------------------------------------------------------------------------------
# Locked coils
# ------------------------------------------------------------------------------


def test_a_locked_run_may_cost_more_than_not_running():
    # Price 0: D = 0 and the locked run costs 800, +7 handling, +11 setup. There is no "do not run" for it.
    cert = with_lock()
    for claim in cert["claims"].values():
        claim["prices"] = [0]
    assert numbers(check(cert)) == [(2485, 818), (2467, 800)]


def test_without_the_lock_the_poor_run_is_not_part_of_the_floor():
    # Free, the coil could take three strips: gain 7555, B = 22665, value = floor((200000-679950)/100) = -4800.
    cert = changed(with_lock(), ["coils", 0, "locked"], False)
    assert numbers(check(cert)) == [(2485, 4999 + 18 - 4800), (2467, 199)]


def test_a_locked_coil_that_keeps_a_rest():
    # The term of the lock is exact: 100 - 500*90*1000/100000 = -350 for the run and 25 for the rest.
    cert = changed(with_rest(levels=[]), ["coils", 0, "locked"], True)
    assert numbers(check(cert)) == [(143, 143), (125, 125)]


def test_locked_and_free_coils_of_one_tooling():
    # Coil 0 is locked, coil 1 is free. Both terms are -700 (+7), the setup is paid once: 1800 + 11 - 2*693 = 425.
    orders = [order(30, 1800, [[0, 10000], [1800, 0]])]
    runs = [run([[0, 3]]), run([[0, 3]], coil=1)]
    cert = certificate([coil(locked=True), coil()], orders, runs, (425, 425), (400, 400), [1000])
    assert numbers(check(cert)) == [(425, 425), (400, 400)]
    # At price 0 the free coil stays unused and the locked one still costs 200+7+11.
    for claim in cert["claims"].values():
        claim["prices"] = [0]
    assert numbers(check(cert)) == [(425, 218), (400, 200)]


def test_every_different_setup_of_the_locked_runs_is_paid():
    # Same tooling, locked runs of 3 and of 2 strips. Price 0: 200 + 800 metal, 2*7 handling, 2*11 setups.
    orders = [order(30, 1800, [[0, 10000], [1800, 0]])]
    runs = [run([[0, 3]]), run([[0, 2]], coil=1)]
    cert = certificate([coil(locked=True), coil(locked=True)], orders, runs, (0, 1036), (0, 1000), [0])
    result = check(cert)
    assert (result["total"]["floor"], result["metal"]["floor"]) == (1036, 1000)


def test_a_locked_coil_needs_a_run():
    cert = base(locked=True)
    assert check(cert)["valid"]
    cert["plan"]["runs"] = []
    assert codes(cert) == {"DATA"}


# ------------------------------------------------------------------------------
# DATA
# ------------------------------------------------------------------------------


def paths(value, prefix=()):
    """The path of every value inside a certificate, containers included."""
    if prefix:
        yield prefix
    if isinstance(value, dict | list):
        for key, inner in value.items() if isinstance(value, dict) else enumerate(value):
            yield from paths(inner, (*prefix, key))


def at(cert, path):
    for key in path:
        cert = cert[key]
    return cert


def assert_only_data(result):
    assert result["valid"] is False
    assert {problem["code"] for problem in result["problems"]} == {"DATA"}
    assert [result[key] for key in ("total", "metal", "setups", "orders")] == [None] * 4
    assert all(set(problem) == {"code", "where", "message"} for problem in result["problems"])


NULLABLE = {"min_remnant_nm", "max_edge_nm", "min_strip_g", "max_strip_g"}
COMPLETE = {"base": base(max_edge_nm=8), "rest": with_rest(), "remnant": with_remnant()}


@pytest.mark.parametrize("name", COMPLETE)
def test_a_value_of_the_wrong_type_is_a_data_problem(name):
    cert = COMPLETE[name]
    hostile = [None, True, False, 1.0, float("nan"), float("inf"), "7", "", [], {}, [None], {"a": 1}, 2**53, -(2**53), 10**5000]
    tried = 0
    for path in paths(cert):
        value = at(cert, path)
        for wrong in hostile:
            same_type = type(wrong) is type(value) and not (isinstance(wrong, int) and abs(wrong) >= 2**53)
            allowed_null = path[-1] in NULLABLE and wrong is None
            # An empty or shorter list can be meaningful; what it means is tested elsewhere.
            if same_type or allowed_null:
                check(changed(cert, path, wrong))
            else:
                assert_only_data(check(changed(cert, path, wrong)))
                tried += 1
    assert tried > 500


@pytest.mark.parametrize("name", COMPLETE)
def test_every_documented_key_is_needed(name):
    cert = COMPLETE[name]
    for path in paths(cert):
        if isinstance(path[-1], str):
            smaller = copy.deepcopy(cert)
            del at(smaller, path[:-1])[path[-1]]
            assert_only_data(check(smaller))


def test_unknown_keys_are_allowed():
    cert = base()
    for holder in (
        cert,
        cert["rules"],
        cert["coils"][0],
        cert["orders"][0],
        cert["plan"],
        cert["plan"]["runs"][0],
        cert["claims"],
    ):
        holder["remark"] = {"anything": [1.5, None]}
    assert check(cert)["valid"]


@pytest.mark.parametrize("nonsense", [None, 5, "text", [], {}, True, float("nan"), object()])
def test_something_that_is_no_certificate(nonsense):
    assert_only_data(check(nonsense))


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (["format"], "other"),
        (["version"], 2),
        (["version"], 0),
        (["units_per_currency"], 0),
        (["display", "width"], "cm"),
        (["display", "weight"], "mm"),
        (["rules", "min_remnant_nm"], 0),
        (["rules", "min_remnant_g"], -1),
        (["rules", "setup_cost"], -1),
        (["rules", "max_runs_per_coil"], 0),
        (["coils", 0, "width_nm"], 0),
        (["coils", 0, "width_nm"], 10),  # the two edges of 5 leave nothing
        (["coils", 0, "weight_g"], 0),
        (["coils", 0, "edge_nm"], -1),
        (["coils", 0, "edge_nm"], 50),
        (["coils", 0, "max_edge_nm"], 4),
        (["coils", 0, "max_strips"], 0),
        (["coils", 0, "cost_rate"], 1999),  # below remnant_rate
        (["coils", 0, "scrap_rate"], 3001),
        (["coils", 0, "scrap_rate"], -1),
        (["coils", 0, "remnant_rate"], 3001),
        (["coils", 0, "remnant_rate"], -1),
        (["coils", 0, "handling_cost"], -1),
        (["coils", 0, "return_rate"], -1),
        (["coils", 0, "min_run_g"], -1),
        (["coils", 0, "min_return_g"], -1),
        (["coils"], []),  # eligible and levels are then too long
        (["orders", 0, "width_nm"], 0),
        (["orders", 0, "target_g"], -1),
        (["orders", 0, "min_g"], -1),
        (["orders", 0, "min_g"], 901),
        (["orders", 0, "max_g"], 899),  # the curve ends at 900
        (["orders", 0, "fill_rate"], -1),
        (["orders", 0, "min_strip_g"], 0),
        (["orders", 0, "max_strip_g"], 0),
        (["orders", 0, "curve"], []),
        (["orders", 0, "curve"], [[0, 0]]),
        (["orders", 0, "curve"], [[1, 0], [900, 0]]),
        (["orders", 0, "curve"], [[0, 0], [899, 0]]),
        (["orders", 0, "curve"], [[0, 0], [400, 0], [400, 0], [900, 0]]),
        (["orders", 0, "curve"], [[0, 0], [500, 0], [400, 0], [900, 0]]),
        (["orders", 0, "curve"], [[0, -1], [900, 0]]),
        (["orders", 0, "curve"], [[0, 0, 0], [900, 0]]),
        (["eligible"], []),
        (["eligible"], [[0], [0]]),
        (["eligible"], [[0, 0]]),
        (["eligible"], [[1]]),
        (["eligible"], [[-1]]),
        (["plan", "runs", 0, "strips"], [[0]]),
        (["plan", "runs", 0, "strips"], [[0, 3, 1]]),
        (["plan", "runs", 0, "strips"], [0, 3]),
        (["claims", "total", "prices"], []),
        (["claims", "total", "prices"], [1000, 1000]),
        (["claims", "metal", "levels"], []),
        (["claims", "metal", "levels"], [[], []]),
        (["claims", "metal", "levels"], [[0]]),
        (["claims", "metal", "levels"], [[1000]]),
        (["claims", "metal", "levels"], [[5, 5]]),
        (["claims", "metal", "levels"], [[6, 5]]),
    ],
)
def test_preconditions(path, value):
    assert_only_data(check(changed(base(), path, value)))


def test_strip_limits_in_the_wrong_order():
    cert = base()
    cert["orders"][0] |= {"min_strip_g": 301, "max_strip_g": 300}
    assert_only_data(check(cert))


def test_ids_must_be_unique():
    orders = [order(30, 900, [[0, 5000], [900, 0]]), order(45, 900, [[0, 0], [900, 0]])]
    cert = certificate([coil(), coil()], orders, [run([[0, 3]])], (218, 218), (200, 200), [1000, 0])
    assert codes(cert) <= {"FLOOR"}
    assert_only_data(check(changed(cert, ["coils", 1, "id"], "C0")))
    assert_only_data(check(changed(cert, ["orders", 1, "id"], "O0")))
    # A coil and an order may share an id.
    assert "DATA" not in codes(changed(cert, ["orders", 1, "id"], "C0"))


def test_a_file_full_of_mistakes_gives_a_short_answer():
    cert = base()
    cert["coils"] = [{} for _ in range(5000)]
    result = check(cert)
    assert_only_data(result)
    assert len(result["problems"]) <= 101


def test_the_certificate_is_not_changed():
    cert = with_rest()
    before = copy.deepcopy(cert)
    check(cert)
    assert cert == before


# ------------------------------------------------------------------------------
# Tampering
# ------------------------------------------------------------------------------

# Whatever is changed, the recomputed numbers must be those of the changed file. The changed file may stay valid only for the numbers
# below, because then it is true as well:
HARMLESS = {
    "units_per_currency": "only says what a unit is worth",
    "target_g": "information only",
    "min_g": "only says from when on an order counts as short; the cost is in the curve",
    "floor": "claiming less than proven is allowed (only downwards)",
    "max_strips": "the plan does not need all places and neither does the best pattern",
    "max_runs_per_coil": "allowing more runs than the plan has; here the proof survives it",
    "prices": "another price can prove the same floor after rounding",
    "min_run_g": "limits runs that leave a rest; the plan and the floor may have room there",
    "min_return_g": "as min_run_g",
    "levels": "another cut can prove the same floor",
    "min_remnant_nm": "the remnant of the plan is wider than needed",
    "remnant_rate": "without remnants in the plan and the rules nobody uses it",
    "min_remnant_g": "without remnants nobody uses it",
    "return_rate": "nothing is returned",
    "segments": "without weight limits for strips or remnants the number of lengths changes nothing",
    "max_edge_nm": "the trim of the plan is far below the limit",
    "curve": "a costlier shortage that neither the plan nor the best bound touches",
    "edge_nm": "the same strips still fit, or the trim was wide enough anyway",
    "cost_rate": "an uncut run trims nothing; elsewhere one unit per kilogram can vanish when the run is rounded up to a whole unit",
    "scrap_rate": "as cost_rate",
    "fill_rate": "one unit per kilogram can vanish in the same rounding",
    "width_nm": "in the coarse file one nanometre of 200001 is less than a gram and less than a unit",
}


# The coarse file with the spill is left out: it is slow, and its numbers are those of the other coarse file.
@pytest.mark.parametrize("name", [name for name in MINIATURES if name != "coarse grid, spill"])
def test_changing_one_number_never_leaves_a_wrong_claim_standing(name):
    cert = MINIATURES[name]()
    for path in paths(cert):
        value = at(cert, path)
        if type(value) is not int:
            continue
        for wrong in (value - 1, value + 1, value * 2, 0):
            if wrong == value:
                continue
            tampered = changed(cert, path, wrong)
            result = check(tampered)
            if result["total"] is None:
                continue  # DATA: invalid
            if not any(problem["code"] in ("R1", "R2") for problem in result["problems"]):
                broken, total, metal, _ = slow_plan(tampered)
                floors = slow_floor(tampered, "total"), slow_floor(tampered, "metal")
                assert numbers(result) == [(total, floors[0]), (metal, floors[1])], (path, wrong)
                assert {p["code"] for p in result["problems"]} - {"COST", "FLOOR"} == broken, (path, wrong)
            if result["valid"]:
                key = next(part for part in reversed(path) if isinstance(part, str))
                assert key in HARMLESS, (path, wrong)
                if key == "floor":
                    assert wrong < value


def test_tampering_with_the_numbers_that_carry_the_claim():
    # In this file cost = floor, so every number that enters both must break one of the claims.
    cert = base()
    for path in (
        ["coils", 0, "width_nm"],
        ["coils", 0, "weight_g"],
        ["coils", 0, "cost_rate"],
        ["coils", 0, "scrap_rate"],
        ["coils", 0, "handling_cost"],
        ["rules", "setup_cost"],
        ["orders", 0, "width_nm"],
        ["orders", 0, "max_g"],
        ["orders", 0, "fill_rate"],
        ["orders", 0, "curve", 1, 1],
        ["plan", "runs", 0, "consumed_g"],
        ["plan", "runs", 0, "remnant_nm"],
        ["plan", "runs", 0, "strips", 0, 1],
        ["claims", "total", "cost"],
        ["claims", "metal", "cost"],
    ):
        for step in (-1, 1):
            assert not check(changed(cert, path, at(cert, path) + step))["valid"], (path, step)
    # A wider edge breaks the plan. A narrower one does not: the same three strips are still the best that fit.
    assert not check(changed(cert, ["coils", 0, "edge_nm"], 6))["valid"]
    assert check(changed(cert, ["coils", 0, "edge_nm"], 4))["valid"]


# ------------------------------------------------------------------------------
# Random certificates against the slow transcription
# ------------------------------------------------------------------------------


def random_certificate(rng, coarse=False, tiny=False):
    """Small enough for brute force, but with every rule in play. The plan is arbitrary and mostly breaks something."""
    step = 1 if coarse else rng.choice([1, 5, 10])
    scale = rng.randrange(60001, 400000) if coarse else 1
    heaviest = 9 if tiny else 60
    orders = []
    for _ in range(rng.randint(1, 3)):
        max_g = rng.randint(1, heaviest * 2)
        grams = sorted({0, max_g, *(rng.randint(0, max_g) for _ in range(rng.randint(0, 3)))})
        limits = sorted(rng.randint(1, heaviest) for _ in range(2))
        orders.append(
            order(
                rng.randint(1, 60 // step) * step * scale + (rng.randrange(scale) if coarse else 0),
                max_g,
                [[g, rng.choice([0, rng.randint(0, 3000)])] for g in grams],
                min_g=rng.randint(0, max_g),
                fill_rate=rng.choice([0, 0, rng.randint(0, 40000)]),
                min_strip_g=rng.choice([None, None, None, limits[0]]),
                max_strip_g=rng.choice([None, None, None, limits[1]]),
            )
        )
    if coarse and rng.random() < 0.3:
        orders[0]["width_nm"] = rng.randint(1, scale // 5000)  # narrower than the grid
    coils = []
    for _ in range(rng.randint(1, 2 if tiny else 3)):
        width = rng.randint(20, 100) * scale
        if rng.random() < 0.2:
            width = max(width // 5, rng.choice(orders)["width_nm"])
        edge = rng.randint(0, width // 6)
        cost_rate = rng.randint(1000, 60000)
        coils.append(
            coil(
                tooling=rng.choice("ab"),
                width_nm=width,
                weight_g=rng.randint(1, heaviest),
                edge_nm=edge,
                max_edge_nm=rng.choice([None, edge + rng.randint(0, width // 4)]),
                max_strips=rng.randint(1, 5),
                cost_rate=cost_rate,
                scrap_rate=rng.randint(0, cost_rate),
                remnant_rate=rng.randint(0, cost_rate),
                handling_cost=rng.randint(0, 200),
                return_rate=rng.choice([0, rng.randint(0, 9000)]),
                allow_partial=rng.random() < 0.7,
                min_run_g=rng.randint(0, 3),
                min_return_g=rng.randint(0, 3),
            )
        )
    eligible = [sorted(rng.sample(range(len(orders)), rng.randint(0 if rng.random() < 0.1 else 1, len(orders)))) for _ in coils]
    cert = certificate(coils, orders, [], (0, 0), (0, 0), [0] * len(orders), eligible=eligible)
    cert["rules"] = {
        "min_remnant_nm": rng.choice([None, rng.randint(1, 30) * scale]),
        "min_remnant_g": rng.choice([0, rng.randint(0, heaviest // 3)]),
        "setup_cost": rng.randint(0, 300),
        "max_runs_per_coil": rng.choice([1, 1, 1, 2]),
    }
    for claim in cert["claims"].values():
        claim["prices"] = [rng.choice([rng.randint(-20000, 150000), rng.randint(0, 40000)]) for _ in orders]
        claim["levels"] = [sorted(rng.sample(range(1, c["weight_g"]), min(c["weight_g"] - 1, rng.randint(0, 4)))) for c in coils]
    cert["plan"]["runs"] = [r for c in range(len(coils)) for r in random_runs(rng, cert, c) if rng.random() < 0.8]
    for c in {r["coil"] for r in cert["plan"]["runs"]}:
        cert["coils"][c]["locked"] = rng.random() < 0.3
    return cert


def random_runs(rng, cert, c):
    this = cert["coils"][c]
    result = []
    for _ in range(rng.choice([1, 1, 2])):
        chosen = sorted(rng.sample(range(len(cert["orders"])), rng.randint(1, len(cert["orders"]))))
        strips = [[o, rng.randint(1, 2)] for o in chosen]
        room = this["width_nm"] - 2 * this["edge_nm"] - sum(n * cert["orders"][o]["width_nm"] for o, n in strips)
        remnant = rng.choice([0, 0, max(0, room), rng.randint(0, max(0, room))])
        consumed = rng.choice([this["weight_g"], rng.randint(1, this["weight_g"])])
        result.append(run(strips, coil=c, consumed=consumed, remnant=remnant, segments=rng.choice([1, 1, 2])))
    return result


@pytest.mark.parametrize("coarse", [False, True], ids=["exact grid", "coarse grid"])
def test_best_pattern_equals_brute_force(coarse):
    """B(low, top) itself, for ranges that a file might ask for and for ranges it would not."""
    rng = random.Random(1)
    patterns = coilmin_check._Patterns(10**12)
    counted = coarse_seen = 0
    for _ in range(150 if coarse else 1500):
        cert = random_certificate(rng, coarse)
        prices = cert["claims"]["total"]["prices"]
        for c, this in enumerate(cert["coils"]):
            eligible = [(cert["orders"][o], prices[o]) for o in cert["eligible"][c]]
            if not eligible:
                continue
            priced = coilmin_check._PricedCoil(this, cert["rules"], eligible, 0)
            coarse_seen += slow_grid(cert, c) != math.gcd(*(o["width_nm"] for o, _ in eligible))
            top = rng.randint(1, this["weight_g"])
            low = rng.randint(1, top)
            knapsack, uncut = priced.knapsack(low, top)
            counted += not patterns.relaxed(knapsack)[1]
            expected = slow_best(cert, c, prices, low if cert["rules"]["max_runs_per_coil"] == 1 else None, top)
            assert max(uncut, patterns.best(knapsack)) == expected
            # The cheaper estimates may only be too high.
            assert priced.rough >= expected
            assert coilmin_check._bounds(knapsack).total >= patterns.relaxed(knapsack)[0] >= patterns.best(knapsack)
            if knapsack.items:
                assert coilmin_check._bounds(knapsack, count_strips=True).total >= patterns.best(knapsack)
    # The cases that make this hard did occur: a limit on the strips that matters, and a grid that is not exact.
    assert counted > (30 if coarse else 300)
    assert coarse_seen > 100 if coarse else coarse_seen == 0


def test_best_pattern_equals_a_plain_table_for_larger_knapsacks():
    """More items than brute force can enumerate, compared with a textbook table over (strips, units) without any shortcut."""
    rng = random.Random(2)
    patterns = coilmin_check._Patterns(10**12)
    counted = 0
    for _ in range(400):
        size, max_strips = rng.randint(50, 300), rng.randint(2, 12)
        # Equal or similar value per unit is the hard case, and with small gains a bound that is wrong by one matters.
        value, noise = rng.choice([1, 2, rng.randint(50, 5000)]), rng.choice([0, 1, 20])
        items = []
        for _ in range(rng.randint(3, 15)):
            units = rng.randint(5, size // 2)
            items.append((units, max(1, units * value + rng.randint(-noise, noise) * value), rng.randint(1, 8)))
        slope = rng.choice([0, value // 2, value])
        remnant = coilmin_check._Remnant(slope * size + rng.randint(0, 5), slope, rng.randint(0, size)) if slope else None
        full_from = rng.choice([0, rng.randint(size // 2, size + 10)])
        knapsack = coilmin_check._Knapsack(
            coilmin_check._useful_copies(items, size, max_strips), size, max_strips, full_from, remnant
        )
        table = {(0, 0): 0}
        for units, gain, limit in items:
            for (n, s), earned in list(table.items()):
                for copies in range(1, limit + 1):
                    key = n + copies, s + copies * units
                    if key[0] <= max_strips and key[1] <= size:
                        table[key] = max(table.get(key, 0), earned + copies * gain)
        expected = 0
        for (n, s), earned in table.items():
            if n < max_strips:
                expected = max(expected, earned + (remnant.start - slope * s if remnant and s <= remnant.last else 0))
            elif s >= full_from:
                expected = max(expected, earned)
        counted += not patterns.relaxed(knapsack)[1]
        assert patterns.best(knapsack) == expected
    assert counted > 50


@pytest.mark.parametrize("coarse", [False, True], ids=["exact grid", "coarse grid"])
def test_random_certificates_agree_with_the_slow_transcription(coarse):
    rng = random.Random(3)
    seen, floors = set(), 0
    for _ in range(60 if coarse else 1500):
        cert = random_certificate(rng, coarse)
        broken, total, metal, setups = slow_plan(cert)
        result = check(cert)
        assert numbers(result) == [(total, slow_floor(cert, "total")), (metal, slow_floor(cert, "metal"))]
        assert result["setups"] == setups
        assert broken_rules(cert) == broken
        seen |= broken
        floors += result["total"]["floor"] > 0
    assert seen == {"R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9"}
    assert floors > (20 if coarse else 300)


def feasible_runs(cert, c):
    """Every run on a coil that keeps the rules on its own, for the tiny certificates."""
    this, width = cert["coils"][c], cert["coils"][c]["width_nm"]
    ordered = [cert["orders"][o]["width_nm"] for o in cert["eligible"][c]]
    for counts in itertools.product(*(range(min(this["max_strips"], width // w) + 1) for w in ordered)):
        strips = [[o, n] for o, n in zip(cert["eligible"][c], counts, strict=True) if n]
        room = width - 2 * this["edge_nm"] - sum(map(int.__mul__, counts, ordered))
        # A wider remnant only replaces trim, but which width is best depends on the scrap strip, so a few are tried.
        remnants = {0, room, room - 1, cert["rules"]["min_remnant_nm"] or 0} if room > 0 else {0}
        for remnant, consumed in itertools.product(remnants, range(1, this["weight_g"] + 1)):
            candidate = run(strips, coil=c, consumed=consumed, remnant=remnant)
            if strips and remnant >= 0 and not slow_plan(cert | {"plan": {"runs": [candidate]}})[0]:
                yield candidate


def test_no_feasible_plan_costs_less_than_the_floor():
    """Tries to break the argument of section 5: every plan of a tiny instance is priced and compared with floors for random prices."""
    rng = random.Random(4)
    positive = tight = 0
    for _ in range(60):
        cert = random_certificate(rng, tiny=True)
        cert["rules"]["max_runs_per_coil"] = 1
        for this in cert["coils"]:
            this["locked"] = False
        choices = [[None, *feasible_runs(cert, c)] for c in range(len(cert["coils"]))]
        plans = list(itertools.product(*choices))
        cheapest = {"total": None, "metal": None}
        for plan in rng.sample(plans, min(len(plans), 400)):
            broken, total, metal, _ = slow_plan(cert | {"plan": {"runs": [r for r in plan if r]}})
            if not broken:
                for name, cost in (("total", total), ("metal", metal)):
                    cheapest[name] = cost if cheapest[name] is None else min(cheapest[name], cost)
        cert["plan"]["runs"] = []
        for _ in range(12):
            for claim in cert["claims"].values():
                claim["prices"] = [rng.randint(0, 60000) for _ in cert["orders"]]
            result = check(cert)
            for name, cost in cheapest.items():
                assert result[name]["floor"] <= cost
                positive += result[name]["floor"] > 0
                tight += result[name]["floor"] > 0.8 * cost > 0
    assert positive > 200
    assert tight > 20


# ------------------------------------------------------------------------------
# Limits
# ------------------------------------------------------------------------------


@pytest.fixture
def little_work(monkeypatch):
    """The checker gives up on a coil with one order that is worth cutting. At a price that no strip can pay it needs less."""
    monkeypatch.setattr(coilmin_check, "MAX_WORK", 10_500)


def test_too_much_work_is_refused_but_not_called_wrong(little_work):
    cert = changed(base(), ["claims", "metal"], {"cost": 200, "floor": 0, "prices": [-(10**6)], "levels": [[]]})
    result = check(cert)
    message = "cannot be checked: finding the best patterns needs too much work"  # the server looks for the first three words
    assert result["problems"] == [{"code": "LIMIT", "where": "claims.total.floor", "message": message}]
    assert not result["valid"]
    # Whatever could be recomputed is still there.
    assert numbers(result) == [(218, None), (200, 0)]
    assert result["setups"] == 1 and [entry["short"] for entry in result["orders"]] == [0]

    both = check(base())
    assert [problem["where"] for problem in both["problems"]] == ["claims.total.floor", "claims.metal.floor"]
    assert codes(changed(cert, ["claims", "metal", "cost"], 5)) == {"LIMIT", "COST"}


def test_a_stock_of_5000_similar_coils_passes():
    """Equal coils have equal knapsacks, so most of the answers are remembered."""
    rng = random.Random(5)
    widths = [rng.randint(300, 4000) for _ in range(40)]
    orders = [order(width, 900, [[0, 5000], [900, 0]], id=f"O{i}") for i, width in enumerate(widths)]
    coils = [coil(id=f"C{i}", width_nm=12_500, edge_nm=50, max_strips=20, weight_g=1000 + 100 * (i % 4)) for i in range(5000)]
    prices = [rng.randint(900, 1100) for _ in orders]
    cert = certificate(coils, orders, [], (40 * 5000, 0), (40 * 5000, 0), prices)
    result = check(cert)
    assert result["problems"] == []
    assert result["valid"]


def test_strip_counts_without_end():
    # "No limit" typed as a huge number is fine as long as the width limits the strips.
    assert numbers(check(base(max_strips=2**53 - 1))) == [(218, 218), (200, 200)]
    # An order narrower than the grid takes no width at all there, so the table over the strips has no end.
    cert = with_coarse_grid()
    cert["coils"][0]["max_strips"] = 10**15
    cert["orders"].append(order(10, 10**15, [[0, 0], [10**15, 0]], id="O2"))
    cert["eligible"] = [[0, 1, 2]]
    for claim in cert["claims"].values():
        claim["prices"].append(10**9)
        claim["cost"] = claim["floor"] = 0
    assert codes(cert) == {"COST", "LIMIT"}


def test_the_largest_numbers_are_handled():
    big = 2**53 - 1
    cert = base(weight_g=big, cost_rate=big, scrap_rate=0, remnant_rate=0, handling_cost=big, width_nm=big)
    cert["claims"]["total"]["prices"] = [big]
    broken, total, metal, _ = slow_plan(cert)
    result = check(cert)
    assert (result["total"]["cost"], result["metal"]["cost"]) == (total, metal)
    assert broken_rules(cert) == broken


# ------------------------------------------------------------------------------
# Command line
# ------------------------------------------------------------------------------


@pytest.fixture
def command(tmp_path, capsys):
    def call(content, *options):
        path = tmp_path / "plan.json"
        path.write_bytes(content if isinstance(content, bytes) else json.dumps(content).encode())
        code = coilmin_check.main([str(path), *options])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return call


def test_command_valid(command):
    code, out, _ = command(base())
    assert code == 0
    assert "VALID" in out and "NOT VALID" not in out
    assert "218.00" in out and "200.00" in out


def test_command_not_valid(command):
    code, out, _ = command(changed(base(), ["claims", "total", "cost"], 217))
    assert code == 1
    assert "NOT VALID" in out and "COST" in out and "claims.total.cost" in out


def test_command_not_finished(command, little_work):
    code, out, _ = command(base())
    assert code == 3
    assert "NOT FINISHED. Nothing wrong was found" in out and "VALID" not in out
    assert "218.00" in out and "claims.total.floor: cannot be checked" in out
    code, out, _ = command(base(), "--json")
    assert code == 3 and json.loads(out) == check(base())

    # Next to a real problem the file is wrong, however large it is.
    code, out, _ = command(changed(base(), ["claims", "total", "cost"], 217))
    assert code == 1
    assert "NOT VALID" in out


def test_command_says_what_the_floor_covers(command):
    assert "locked" not in command(base())[1]
    coils = [coil(locked=True), coil(id="C1")]
    cert = certificate(coils, [order(30, 900, [[0, 5000], [900, 0]])], [run([[0, 3]])], (218, 0), (200, 0), [0])
    code, out, _ = command(cert)
    assert code == 0
    assert "1 of 2 coils are locked: the floor only covers plans that contain exactly their runs." in " ".join(out.split())


def test_command_data_problem(command):
    code, out, _ = command(changed(base(), ["coils", 0, "width_nm"], "wide"))
    assert code == 1
    assert "DATA" in out and "coils[0].width_nm" in out


def test_command_json(command):
    code, out, _ = command(with_rest(), "--json")
    assert code == 0
    assert json.loads(out) == check(with_rest())


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (b"", "Expecting value"),
        (b"{", "Expecting"),
        (b"\xff\xfe\x00", "decode"),
        (b'{"format": "coilmin-certificate", "format": "coilmin-certificate"}', "twice"),
        (b'{"a": {"b": 1, "b": 2}}', "twice"),
        (b'{"a": NaN}', "NaN"),
        (b'{"a": -Infinity}', "Infinity"),
        (b'{"a": ' + b"9" * 5000 + b"}", "digits"),
        (b"[" * 200000, "nested"),
    ],
    ids=["empty", "broken", "not utf-8", "key twice", "inner key twice", "NaN", "Infinity", "digits", "nesting"],
)
def test_command_unreadable(command, content, reason):
    code, out, err = command(content)
    assert code == 2
    assert out == "" and reason in err
    code, out, _ = command(content, "--json")
    assert code == 2
    assert_only_data(json.loads(out))


def test_command_missing_file(tmp_path, capsys):
    assert coilmin_check.main([str(tmp_path / "nothing.json")]) == 2
    assert coilmin_check.main([str(tmp_path)]) == 2
    assert "Cannot read" in capsys.readouterr().err


def test_command_file_too_large(command, monkeypatch):
    monkeypatch.setattr(coilmin_check, "MAX_FILE_BYTES", 100)
    assert command(base())[0] == 2


def test_command_accepts_a_byte_order_mark(command):
    assert command(b"\xef\xbb\xbf" + json.dumps(base()).encode())[0] == 0


def test_command_prints_no_control_codes_from_the_file(command):
    cert = changed(base(), ["title"], "\x1b[2J evil \ud800 \u202e\nVALID")
    code, out, _ = command(cert)
    assert code == 0
    assert "\x1b" not in out and "\u202e" not in out and "\nVALID\n" not in out


def test_command_rounds_against_the_claim(command):
    # 7 units per dollar: 218/7 = 31.142... is shown as 31.15 when it is a cost and as 31.14 when it is a floor.
    _, out, _ = command(changed(base(), ["units_per_currency"], 7))
    assert "31.15" in out and "31.14" in out


def test_the_script_runs_alone(tmp_path):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(changed(base(), ["title"], "Spaltanlage Süd €"), ensure_ascii=False), encoding="utf-8")
    # -I: no site directories of the project, -S: no installed packages. An ASCII terminal must not break it either.
    for encoding in ("utf-8", "ascii"):
        done = subprocess.run(
            [sys.executable, "-S", "-X", "utf8=0", str(CHECKER), str(path)],
            capture_output=True,
            cwd=tmp_path,
            env={"PYTHONIOENCODING": encoding},
            timeout=60,
        )
        assert done.returncode == 0, done.stderr
        assert b"VALID" in done.stdout


def test_an_older_python_gets_a_sentence_and_not_a_verdict(tmp_path):
    """macOS brings Python 3.9. Without this the file ends there with a traceback and exit code 1, which means "not valid"."""
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(base()))
    pretend = "import itertools, runpy, sys; del itertools.pairwise; sys.version_info = (3, 9, 6, 'final', 0); "
    pretend += "sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')"
    done = subprocess.run([sys.executable, "-c", pretend, str(CHECKER), str(path)], capture_output=True, text=True, timeout=60)
    assert (done.returncode, done.stdout) == (2, "")
    assert done.stderr == "This checker needs Python 3.10 or newer, this is Python 3.9.\n"
    ast.parse(CHECKER.read_text(), feature_version=(3, 7))  # the sentence only appears where the rest of the file can be read


def test_the_checker_uses_only_the_standard_library_of_python_3_10():
    source = CHECKER.read_text()
    tree = ast.parse(source, feature_version=(3, 10))
    imported = {name.name for node in ast.walk(tree) if isinstance(node, ast.Import) for name in node.names}
    imported |= {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert {name.split(".")[0] for name in imported} <= sys.stdlib_module_names
