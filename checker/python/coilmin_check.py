#!/usr/bin/env python3
# Copyright (c) 2026 Phan Văn Toàn. PolyForm Noncommercial License 1.0.0, see LICENSE.
# Anybody may run this checker unchanged to check certificates, also in a business; see COMMERCIAL.md.
"""Checks a Coilmin certificate: is the slitting plan feasible, what does it cost, and is the claimed floor proven?

Written from docs/CERTIFICATE.md alone and independent of the planner. One file, standard library only, Python 3.10 or newer:

    python coilmin_check.py plan.json [--json]

Exit codes: 0 = valid, 1 = not valid, 2 = the file cannot be read, 3 = nothing wrong found, but the file needs more work than the
limits below allow. Or, from Python, check(certificate) with the parsed file. The section and rule numbers below are those of
docs/CERTIFICATE.md.

A certificate is untrusted input, so the checker has limits. They are far above what a service centre can produce:

* every number lies between -(2^53 - 1) and 2^53 - 1 (MAX_NUMBER), as section 1 demands;
* the search for the best patterns may take MAX_WORK steps for each of the two floors, in a small file about MAX_WORK_PER_COIL per
  coil, and one table may have MAX_TABLE_BYTES. A step is one byte of a table, about 5 ns, so MAX_WORK means hours. Steps are
  counted, not timed, so the answer for a file does not depend on the computer. A floor above the limit is reported as LIMIT,
  "cannot be checked";
* after MAX_DATA_PROBLEMS mistakes in the data the rest of the file is not read;
* the command line reads files up to MAX_FILE_BYTES.
"""

from __future__ import annotations

import sys

# Before the other imports, because one of them fails on older versions with a message that explains nothing.
if sys.version_info < (3, 10):  # noqa: UP036
    sys.stderr.write(f"This checker needs Python 3.10 or newer, this is Python {sys.version_info[0]}.{sys.version_info[1]}.\n")
    sys.exit(2)

import argparse
import json
from bisect import bisect_left
from collections.abc import Callable, Iterator
from functools import reduce
from heapq import heapify, heapreplace
from itertools import pairwise
from math import gcd
from typing import Any, NamedTuple, TextIO

MAX_NUMBER = 2**53 - 1
MAX_WORK = 4 * 10**12
MAX_WORK_PER_COIL = 2 * 10**9
MAX_TABLE_BYTES = 2**28
MAX_DATA_PROBLEMS = 100
MAX_FILE_BYTES = 64 * 2**20
MAX_PRINTED_PROBLEMS = 50

# How many knapsack items are kept in memory in case another coil needs the same answer.
MAX_REMEMBERED_ITEMS = 500_000

# Section 5: a coil is never divided into more grid steps than this.
MAX_GRID_STEPS = 20000


class _CannotCheck(Exception):
    """A floor needs more work than the limits allow."""


def check(certificate: dict) -> dict:
    """Recompute everything the certificate claims. Never raises for bad input; see docs/API.md section 3 for the result."""
    data = _Data()
    try:
        _check_data(certificate, data)
    except _TooManyProblems:
        data.problems.append(_problem("DATA", "file", f"checking stopped after {MAX_DATA_PROBLEMS} mistakes in the data"))
    if data.problems:
        return _data_only(data.problems)

    problems: list[dict] = []
    runs, incomplete = _read_runs(certificate, problems)
    by_coil: dict[int, list[_Run]] = {}
    for run in runs:
        by_coil.setdefault(run.coil, []).append(run)
    _check_coils(certificate, {c: coil_runs for c, coil_runs in by_coil.items() if c not in incomplete}, problems)
    orders, order_cost = _check_orders(certificate, runs, problems)

    metal_cost = sum(run.metal for run in runs) + order_cost
    metal_cost += sum(_rest_cost(certificate["coils"][c], coil_runs) for c, coil_runs in by_coil.items())
    setups = len({run.setup for run in runs})
    handling = sum(certificate["coils"][run.coil]["handling_cost"] for run in runs)
    cost = {"total": metal_cost + handling + setups * certificate["rules"]["setup_cost"], "metal": metal_cost}

    patterns = _Patterns(0)
    floor: dict[str, int | None] = {}
    for name in cost:
        claim = certificate["claims"][name]
        if claim["cost"] != cost[name]:
            message = f"the file claims a cost of {claim['cost']}, the plan costs {cost[name]}"
            problems.append(_problem("COST", f"claims.{name}.cost", message))
        # Every floor has the same allowance, so that one of them may be finished even if the other is not.
        patterns.allowance = min(MAX_WORK, MAX_WORK_PER_COIL * (len(certificate["coils"]) + 10))
        try:
            floor[name] = _floor(certificate, name, by_coil, patterns)
        except _CannotCheck as reason:
            floor[name] = None
            problems.append(_problem("LIMIT", f"claims.{name}.floor", f"cannot be checked: {reason}"))
            continue
        if claim["floor"] > floor[name]:
            message = f"the file claims a floor of {claim['floor']}, only {floor[name]} is proven"
            problems.append(_problem("FLOOR", f"claims.{name}.floor", message))
    return {
        "valid": not problems,
        "problems": problems,
        "total": {"cost": cost["total"], "floor": floor["total"]},
        "metal": {"cost": cost["metal"], "floor": floor["metal"]},
        "setups": setups,
        "orders": orders,
    }


def _problem(code: str, where: str, message: str) -> dict:
    return {"code": code, "where": where, "message": message}


def _data_only(problems: list[dict]) -> dict:
    return {"valid": False, "problems": problems, "total": None, "metal": None, "setups": None, "orders": None}


def _ceil_div(a: int, b: int) -> int:
    return -(-a // b)


# ------------------------------------------------------------------------------
# Section 2: the data
# ------------------------------------------------------------------------------


class _TooManyProblems(Exception):
    pass


class _Data:
    """Reads values out of untrusted containers and collects what is wrong with them."""

    def __init__(self) -> None:
        self.problems: list[dict] = []

    def bad(self, where: str, message: str) -> None:
        self.problems.append(_problem("DATA", where, message))
        if len(self.problems) >= MAX_DATA_PROBLEMS:
            raise _TooManyProblems

    def is_number(self, value: Any, where: str, low: int | None = None) -> bool:
        # bool is a subclass of int, so isinstance() would accept true and false.
        if type(value) is not int:
            self.bad(where, f"must be an integer, found {_show(value)}")
        elif abs(value) > MAX_NUMBER:
            self.bad(where, f"{_show(value)} is too large")
        elif low is not None and value < low:
            self.bad(where, f"must be at least {low}, found {value}")
        else:
            return True
        return False

    def is_list(self, value: Any, where: str) -> bool:
        if not isinstance(value, list):
            self.bad(where, f"must be a list, found {_show(value)}")
        return isinstance(value, list)

    def is_record(self, value: Any, where: str) -> bool:
        if not isinstance(value, dict):
            self.bad(where, f"must be an object, found {_show(value)}")
        return isinstance(value, dict)

    def check_ascending(self, values: Any, where: str, low: int, end: int) -> None:
        """A strictly ascending list of integers with low <= value < end. Only its first mistake is reported."""
        if not self.is_list(values, where):
            return
        for i, value in enumerate(values):
            if not self.is_number(value, f"{where}[{i}]", low):
                return
            if value >= end:
                return self.bad(f"{where}[{i}]", f"must be below {end}, found {value}")
            if i and value <= values[i - 1]:
                return self.bad(f"{where}[{i}]", "the list must be strictly ascending")

    def has(self, record: dict, where: str, key: str) -> bool:
        if key not in record:
            self.bad(f"{where}{key}", "is missing")
        return key in record

    def numbers(self, record: dict, where: str, lows: dict[str, int | None], nullable: tuple[str, ...] = ()) -> bool:
        """Every key of `lows` is there and holds an integer of at least that size (None = any size), or null where allowed."""
        good = True
        for key, low in lows.items():
            if not self.has(record, where, key):
                good = False
            elif record[key] is not None or key not in nullable:
                good = self.is_number(record[key], where + key, low) and good
        return good

    def typed(self, record: dict, where: str, kind: type, *keys: str) -> bool:
        name = {str: "a text", bool: "true or false"}[kind]
        good = True
        for key in keys:
            if not self.has(record, where, key):
                good = False
            elif not isinstance(record[key], kind):
                self.bad(where + key, f"must be {name}, found {_show(record[key])}")
                good = False
        return good


def _show(value: Any) -> str:
    """A short description of a value that may be hostile: huge numbers cannot be printed, long texts should not be."""
    if value is None or isinstance(value, bool):
        return {None: "null", True: "true", False: "false"}[value]
    if isinstance(value, int):
        return str(value) if value.bit_length() <= 64 else f"a number of {value.bit_length()} bits"
    if isinstance(value, float):
        return f"the number {value!r}"
    if isinstance(value, str):
        return f"the text {value[:40]!r}"
    return {list: "a list", dict: "an object"}.get(type(value), "something else")


def _name(record: dict) -> str:
    return repr(record["id"][:40])


def _check_data(certificate: Any, data: _Data) -> None:
    if not data.is_record(certificate, "file"):
        return
    if certificate.get("format") != "coilmin-certificate":
        data.bad("format", "this is not a Coilmin certificate")
        return
    version = certificate.get("version")
    if type(version) is not int or version != 1:
        data.bad("version", f"this checker reads version 1, found {_show(version)}")
        return
    data.typed(certificate, "", str, "title", "created_at", "currency")
    data.numbers(certificate, "", {"units_per_currency": 1})
    if data.has(certificate, "", "display") and data.is_record(certificate["display"], "display"):
        for key, choices in {"width": ("mm", "in"), "weight": ("kg", "lb", "t")}.items():
            if data.typed(certificate["display"], "display.", str, key) and certificate["display"][key] not in choices:
                data.bad(f"display.{key}", f"must be one of {', '.join(choices)}")
    if data.has(certificate, "", "rules") and data.is_record(certificate["rules"], "rules"):
        lows = {"min_remnant_nm": 1, "min_remnant_g": 0, "setup_cost": 0, "max_runs_per_coil": 1}
        data.numbers(certificate["rules"], "rules.", lows, nullable=("min_remnant_nm",))

    _check_records(certificate, "coils", _check_coil, data)
    _check_records(certificate, "orders", _check_order, data)
    # The rest refers to coils and orders by position, so it can only be judged when those are right.
    if data.problems:
        return
    if data.has(certificate, "", "eligible"):
        _check_eligible(certificate, data)
    if data.has(certificate, "", "plan") and data.is_record(certificate["plan"], "plan"):
        _check_plan_data(certificate, data)
    if data.has(certificate, "", "claims") and data.is_record(certificate["claims"], "claims"):
        for name in ("total", "metal"):
            if data.has(certificate["claims"], "claims.", name):
                _check_claim(certificate, name, data)


def _check_records(certificate: dict, key: str, check_record: Callable[[dict, str, _Data], None], data: _Data) -> None:
    if not data.has(certificate, "", key) or not data.is_list(certificate[key], key):
        return
    seen: dict[str, int] = {}
    for i, record in enumerate(certificate[key]):
        where = f"{key}[{i}]"
        if not data.is_record(record, where):
            continue
        if data.typed(record, f"{where}.", str, "id") and seen.setdefault(record["id"], i) != i:
            data.bad(f"{where}.id", f"{_name(record)} is already the id of {key}[{seen[record['id']]}]")
        check_record(record, f"{where}.", data)


def _check_coil(coil: dict, where: str, data: _Data) -> None:
    data.typed(coil, where, str, "tooling")
    data.typed(coil, where, bool, "allow_partial", "locked")
    lows = {"width_nm": 1, "weight_g": 1, "edge_nm": 0, "max_edge_nm": 0, "max_strips": 1, "cost_rate": 0, "scrap_rate": 0}
    lows |= {"remnant_rate": 0, "handling_cost": 0, "return_rate": 0, "min_run_g": 0, "min_return_g": 0}
    if not data.numbers(coil, where, lows, nullable=("max_edge_nm",)):
        return
    if 2 * coil["edge_nm"] >= coil["width_nm"]:
        data.bad(f"{where}edge_nm", "the two edges leave nothing of the coil")
    if coil["max_edge_nm"] is not None and coil["max_edge_nm"] < coil["edge_nm"]:
        data.bad(f"{where}max_edge_nm", "is smaller than edge_nm")
    for key in ("scrap_rate", "remnant_rate"):
        if coil[key] > coil["cost_rate"]:
            data.bad(where + key, "is larger than cost_rate")


def _check_order(order: dict, where: str, data: _Data) -> None:
    lows = {"width_nm": 1, "target_g": 0, "min_g": 0, "max_g": 1, "fill_rate": 0, "min_strip_g": 1, "max_strip_g": 1}
    good = data.numbers(order, where, lows, nullable=("min_strip_g", "max_strip_g"))
    if good and order["min_g"] > order["max_g"]:
        data.bad(f"{where}min_g", "is larger than max_g")
    if good and None not in (order["min_strip_g"], order["max_strip_g"]) and order["min_strip_g"] > order["max_strip_g"]:
        data.bad(f"{where}min_strip_g", "is larger than max_strip_g")

    if not data.has(order, where, "curve") or not data.is_list(order["curve"], f"{where}curve"):
        return
    curve = order["curve"]
    for i, point in enumerate(curve):
        if not _check_pair(point, f"{where}curve[{i}]", 0, data):
            return
    if len(curve) < 2:
        data.bad(f"{where}curve", "needs at least two points")
    elif any(left[0] >= right[0] for left, right in pairwise(curve)):
        data.bad(f"{where}curve", "the grams must be strictly ascending")
    elif good and (curve[0][0] != 0 or curve[-1][0] != order["max_g"]):
        data.bad(f"{where}curve", "must start at 0 grams and end at max_g")


def _check_pair(pair: Any, where: str, low: int | None, data: _Data) -> bool:
    if not data.is_list(pair, where):
        return False
    if len(pair) != 2:
        data.bad(where, "must be a list of two integers")
        return False
    return all(data.is_number(value, f"{where}[{i}]", low) for i, value in enumerate(pair))


def _check_eligible(certificate: dict, data: _Data) -> None:
    eligible = certificate["eligible"]
    if not data.is_list(eligible, "eligible"):
        return
    if len(eligible) != len(certificate["coils"]):
        data.bad("eligible", f"needs one list per coil ({len(certificate['coils'])}), found {len(eligible)}")
    for c, orders in enumerate(eligible):
        data.check_ascending(orders, f"eligible[{c}]", 0, len(certificate["orders"]))


def _check_plan_data(certificate: dict, data: _Data) -> None:
    """Only the types: values that break a rule are R1 to R9, not DATA."""
    if not data.has(certificate["plan"], "plan.", "runs") or not data.is_list(certificate["plan"]["runs"], "plan.runs"):
        return
    used_coils = set()
    for i, run in enumerate(certificate["plan"]["runs"]):
        where = f"plan.runs[{i}]"
        if not data.is_record(run, where):
            continue
        if data.numbers(run, f"{where}.", dict.fromkeys(("coil", "consumed_g", "remnant_nm", "segments"))):
            used_coils.add(run["coil"])
        if data.has(run, f"{where}.", "strips") and data.is_list(run["strips"], f"{where}.strips"):
            for j, pair in enumerate(run["strips"]):
                _check_pair(pair, f"{where}.strips[{j}]", None, data)
    for c, coil in enumerate(certificate["coils"]):
        if coil["locked"] and c not in used_coils:
            data.bad(f"coils[{c}].locked", "the coil is locked but the plan has no run on it")


def _check_claim(certificate: dict, name: str, data: _Data) -> None:
    claim, where = certificate["claims"][name], f"claims.{name}"
    if not data.is_record(claim, where):
        return
    data.numbers(claim, f"{where}.", {"cost": None, "floor": None})
    if data.has(claim, f"{where}.", "prices") and data.is_list(claim["prices"], f"{where}.prices"):
        if len(claim["prices"]) != len(certificate["orders"]):
            data.bad(f"{where}.prices", f"needs one price per order ({len(certificate['orders'])}), found {len(claim['prices'])}")
        for o, price in enumerate(claim["prices"]):
            data.is_number(price, f"{where}.prices[{o}]")
    if data.has(claim, f"{where}.", "levels") and data.is_list(claim["levels"], f"{where}.levels"):
        if len(claim["levels"]) != len(certificate["coils"]):
            data.bad(f"{where}.levels", f"needs one list per coil ({len(certificate['coils'])}), found {len(claim['levels'])}")
            return
        for c, levels in enumerate(claim["levels"]):
            data.check_ascending(levels, f"{where}.levels[{c}]", 1, certificate["coils"][c]["weight_g"])


# ------------------------------------------------------------------------------
# Sections 3 and 4: is the plan feasible, and what does it cost?
# ------------------------------------------------------------------------------


class _Run(NamedTuple):
    coil: int
    consumed: int
    strips: list[list[int]]  # [order index, count]
    loss_num: int
    metal: int  # run_metal of section 4
    setup: tuple


def _read_runs(certificate: dict, problems: list[dict]) -> tuple[list[_Run], set[int]]:
    """Check R1 to R5 and R9.

    A run that breaks R1 or names an order that does not exist has no defined cost. It is reported and left out of everything
    else. The coils of such runs are returned too, because R6 and R7 cannot be judged there.
    """
    runs, incomplete = [], set()
    for i, raw in enumerate(certificate["plan"]["runs"]):
        where = f"plan.runs[{i}]"
        faults = _malformed(raw, len(certificate["coils"]))
        if faults:
            problems += [_problem("R1", where, fault) for fault in faults]
            incomplete.add(raw["coil"])
            continue
        order_count, defined = len(certificate["orders"]), True
        for o, _ in raw["strips"]:
            if not 0 <= o < order_count:
                problems.append(_problem("R2", where, f"there is no order number {o}"))
                defined = False
            elif not _contains(certificate["eligible"][raw["coil"]], o):
                problems.append(_problem("R2", where, f"order {_name(certificate['orders'][o])} is not eligible for this coil"))
        if defined:
            runs.append(_read_run(certificate, raw, where, problems))
        else:
            incomplete.add(raw["coil"])
    return runs, incomplete


def _malformed(raw: dict, coil_count: int) -> list[str]:
    """Rule R1."""
    faults = []
    if not 0 <= raw["coil"] < coil_count:
        faults.append(f"there is no coil number {raw['coil']}")
    if not raw["strips"]:
        faults.append("the run has no strips")
    if raw["consumed_g"] < 1:
        faults.append("the run consumes nothing")
    if raw["segments"] < 1:
        faults.append("the run needs at least one segment")
    if any(count < 1 for _, count in raw["strips"]):
        faults.append("every strip count must be at least 1")
    if any(left[0] >= right[0] for left, right in pairwise(raw["strips"])):
        faults.append("the orders of a run must be strictly ascending")
    return faults


def _contains(ascending: list[int], value: int) -> bool:
    i = bisect_left(ascending, value)
    return i < len(ascending) and ascending[i] == value


def _read_run(certificate: dict, raw: dict, where: str, problems: list[dict]) -> _Run:
    rules, coil, orders = certificate["rules"], certificate["coils"][raw["coil"]], certificate["orders"]
    width, consumed, remnant, segments = coil["width_nm"], raw["consumed_g"], raw["remnant_nm"], raw["segments"]
    strips = raw["strips"]
    count = sum(n for _, n in strips)
    trim = width - sum(n * orders[o]["width_nm"] for o, n in strips) - remnant

    uncut = count == 1 and remnant == 0 and trim == 0
    if trim < 2 * coil["edge_nm"] and not uncut:
        left = f"{trim} nm is left" if trim >= 0 else f"the strips are {-trim} nm wider than the coil, nothing is left"
        problems.append(_problem("R3", where, f"{left} for the two edges, which need {2 * coil['edge_nm']} nm"))

    side_strip = 1 if remnant > 0 else 0
    scrap_strip = 1 if coil["max_edge_nm"] is not None and trim > 2 * coil["max_edge_nm"] else 0
    if count + side_strip + scrap_strip > coil["max_strips"]:
        extra = " + 1 remnant" * side_strip + " + 1 scrap strip" * scrap_strip
        problems.append(_problem("R4", where, f"{count} strips{extra} is more than the {coil['max_strips']} allowed"))

    if remnant != 0:
        if rules["min_remnant_nm"] is None:
            problems.append(_problem("R5", where, "the rules allow no remnant"))
        elif remnant < rules["min_remnant_nm"]:
            problems.append(_problem("R5", where, f"the remnant of {remnant} nm is narrower than {rules['min_remnant_nm']} nm"))
        elif consumed * remnant < rules["min_remnant_g"] * width * segments:
            problems.append(_problem("R5", where, f"the remnant is lighter than {rules['min_remnant_g']} g"))

    for o, _ in strips:
        lightest, heaviest = orders[o]["min_strip_g"], orders[o]["max_strip_g"]
        # One finished strip weighs strip_num / strip_den grams.
        strip_num, strip_den = consumed * orders[o]["width_nm"], width * segments
        about = f"a strip of order {_name(orders[o])} weighs about {strip_num // strip_den} g"
        if heaviest is not None and strip_num > heaviest * strip_den:
            problems.append(_problem("R9", where, f"{about}, more than {heaviest} g"))
        if lightest is not None and strip_num < lightest * strip_den:
            problems.append(_problem("R9", where, f"{about}, less than {lightest} g"))

    loss_num = trim * (coil["cost_rate"] - coil["scrap_rate"]) + remnant * (coil["cost_rate"] - coil["remnant_rate"])
    loss_num += sum(n * orders[o]["width_nm"] * orders[o]["fill_rate"] for o, n in strips)

    # Orders of the same width are interchangeable in a setup.
    by_width: dict[int, int] = {}
    for o, n in strips:
        by_width[orders[o]["width_nm"]] = by_width.get(orders[o]["width_nm"], 0) + n
    setup = (coil["tooling"], tuple(sorted(by_width.items())), remnant)
    return _Run(raw["coil"], consumed, strips, loss_num, _ceil_div(consumed * loss_num, 1000 * width), setup)


def _check_coils(certificate: dict, by_coil: dict[int, list[_Run]], problems: list[dict]) -> None:
    """Rules R6 and R7."""
    limit = certificate["rules"]["max_runs_per_coil"]
    for c, runs in sorted(by_coil.items()):
        coil, where = certificate["coils"][c], f"coils[{c}]"
        rest = coil["weight_g"] - sum(run.consumed for run in runs)
        if len(runs) > limit:
            problems.append(_problem("R6", where, f"{len(runs)} runs, the rules allow {limit}"))
        if rest < 0:
            problems.append(_problem("R6", where, f"the runs consume {-rest} g more than the coil weighs"))
        if rest > 0:
            if not coil["allow_partial"]:
                problems.append(_problem("R7", where, f"{rest} g are left, but this coil must be used up"))
            if rest < coil["min_return_g"]:
                problems.append(_problem("R7", where, f"the rest of {rest} g is lighter than {coil['min_return_g']} g"))
            if any(run.consumed < coil["min_run_g"] for run in runs):
                problems.append(_problem("R7", where, f"a run that leaves a rest must consume at least {coil['min_run_g']} g"))


def _rest_cost(coil: dict, runs: list[_Run]) -> int:
    rest = coil["weight_g"] - sum(run.consumed for run in runs)
    return _ceil_div(rest * coil["return_rate"], 1000) if runs and rest > 0 else 0


def _check_orders(certificate: dict, runs: list[_Run], problems: list[dict]) -> tuple[list[dict], int]:
    """Rule R8, the delivered weights and the sum of order_cost."""
    orders = certificate["orders"]
    low, high = [0] * len(orders), [0] * len(orders)
    for run in runs:
        width = certificate["coils"][run.coil]["width_nm"]
        for o, n in run.strips:
            grams_num = run.consumed * n * orders[o]["width_nm"]
            low[o] += grams_num // width
            high[o] += _ceil_div(grams_num, width)
    result, cost = [], 0
    for o, order in enumerate(orders):
        if high[o] > order["max_g"]:
            problems.append(_problem("R8", f"orders[{o}]", f"{high[o]} g delivered, at most {order['max_g']} g are allowed"))
        cost += _order_cost(order, low[o], high[o])
        short = max(0, order["min_g"] - low[o])
        result.append({"id": order["id"], "delivered_lo": low[o], "delivered_hi": high[o], "short": short})
    return result, cost


def _order_cost(order: dict, low: int, high: int) -> int:
    curve, high = order["curve"], min(high, order["max_g"])
    low = min(low, high)
    between = [cost for grams, cost in curve if low < grams < high]
    return max(_curve_at(curve, low), _curve_at(curve, high), *between)


def _curve_at(curve: list[list[int]], grams: int) -> int:
    for (g0, c0), (g1, c1) in pairwise(curve):
        if grams <= g1:
            return c0 + _ceil_div((c1 - c0) * (grams - g0), g1 - g0)
    raise AssertionError("the curve ends at max_g and grams never exceeds it")


# ------------------------------------------------------------------------------
# Sections 5 and 6: the floor
# ------------------------------------------------------------------------------


def _floor(certificate: dict, name: str, by_coil: dict[int, list[_Run]], patterns: _Patterns) -> int:
    rules, orders = certificate["rules"], certificate["orders"]
    prices, levels = certificate["claims"][name]["prices"], certificate["claims"][name]["levels"]
    order_part = sum(min(c + p * g // 1000 for g, c in order["curve"]) for order, p in zip(orders, prices, strict=True))

    terms: dict[str, int] = {}
    locked_setups: dict[str, set[tuple]] = {}
    for c, coil in enumerate(certificate["coils"]):
        handling = coil["handling_cost"] if name == "total" else 0
        if coil["locked"]:
            runs = by_coil.get(c, [])
            term = _rest_cost(coil, runs) + sum(handling + _priced_run(run, coil, orders, prices) for run in runs)
            locked_setups.setdefault(coil["tooling"], set()).update(run.setup for run in runs)
        else:
            eligible = [(orders[o], prices[o]) for o in certificate["eligible"][c]]
            term = _coil_term(_PricedCoil(coil, rules, eligible, handling), levels[c], patterns) if eligible else 0
        terms[coil["tooling"]] = terms.get(coil["tooling"], 0) + term

    if name == "metal":
        return max(0, order_part + sum(terms.values()))
    coil_part = 0
    for tooling, term in terms.items():
        if tooling in locked_setups:
            coil_part += rules["setup_cost"] * len(locked_setups[tooling]) + term
        else:
            coil_part += min(0, rules["setup_cost"] + term)
    return max(0, order_part + coil_part)


def _priced_run(run: _Run, coil: dict, orders: list[dict], prices: list[int]) -> int:
    """Section 6: what a locked run costs once its strips are paid for at the prices, without handling."""
    priced = run.loss_num - sum(n * orders[o]["width_nm"] * prices[o] for o, n in run.strips)
    return run.consumed * priced // (1000 * coil["width_nm"])


class _Remnant(NamedTuple):
    """bonus(s, N) = start - slope * s for 0 <= s <= last; no bonus for larger s."""

    start: int
    slope: int
    last: int


class _Knapsack(NamedTuple):
    """What is left of B(low, top) in units of the grid. Equal knapsacks are solved once."""

    items: tuple[tuple[int, int, int], ...]  # (units, gain, limit), every gain and limit > 0
    size: int  # m
    max_strips: int
    full_from: int  # smallest s a pattern of max_strips strips may have
    remnant: _Remnant | None


class _PricedCoil:
    """A coil that is not locked, under the prices of one claim. The names in quotes are those of section 5."""

    def __init__(self, coil: dict, rules: dict, eligible: list[tuple[dict, int]], handling: int) -> None:
        self.coil, self.rules, self.handling = coil, rules, handling
        self.weight, self.width, self.max_strips = coil["weight_g"], coil["width_nm"], coil["max_strips"]
        self.cap = self.width - 2 * coil["edge_nm"]
        self.metal = coil["cost_rate"] - coil["scrap_rate"]  # "K"
        self.credit = max(0, coil["remnant_rate"] - coil["scrap_rate"])
        self.single_run = rules["max_runs_per_coil"] == 1
        self.grid = gcd(*(order["width_nm"] for order, _ in eligible))
        if self.cap // self.grid > MAX_GRID_STEPS:
            self.grid = _ceil_div(self.cap, MAX_GRID_STEPS)
        self.size = self.cap // self.grid  # "m"
        self.full_from = 0
        if coil["max_edge_nm"] is not None:
            spill = max(order["width_nm"] % self.grid for order, _ in eligible)
            needed = self.width - 2 * coil["max_edge_nm"] - self.max_strips * spill
            self.full_from = max(0, _ceil_div(needed, self.grid))
        self.items = []
        for order, price in eligible:
            gain = _ceil_div(order["width_nm"] * (self.metal + price - order["fill_rate"]), self.grid)
            # An order without gain never helps, but it counted for the grid and the spill above.
            if gain > 0:
                self.items.append((order["width_nm"], gain, order["max_g"] * self.width))
        self.items.sort(key=lambda item: (item[0], -item[1]))  # as _useful_copies wants them: sorting sorted items again is fast
        self.rough = self.rough_bound()

    def rough_bound(self) -> int:
        """At least B(low, top) for every range: as if the strip that earns the most per unit of width filled the whole width."""
        strips = [(gain, width // self.grid) for width, gain, _ in self.items]
        credit = 0 if self.rules["min_remnant_nm"] is None else self.credit
        start = _ceil_div(self.cap * credit, self.grid)
        if not all(units for _, units in strips):  # strips that take no width on the coarse grid
            return self.max_strips * max(gain for gain, _ in strips) + start
        most = max((gain * self.size // units for gain, units in strips), default=0)
        # Width that is left may earn the credit instead. That makes the sum linear in s, so the best s is one of the two ends.
        most = max(most + start - credit * self.size, start)
        return max(most, max((gain for width, gain, _ in self.items if width == self.width), default=0))

    def ranges(self, levels: list[int]) -> list[tuple[int, int]]:
        """(low, top) for every way to run the coil: all of it, or a part that leaves a rest."""
        result = [(self.weight, self.weight)]
        if self.single_run and self.coil["allow_partial"]:
            first, last = max(1, self.coil["min_run_g"]), self.weight - max(1, self.coil["min_return_g"])
            if first <= last:
                cuts = [level for level in levels if first <= level < last]
                result += zip([first, *(level + 1 for level in cuts)], [*cuts, last], strict=True)
        return result

    def knapsack(self, low: int, top: int) -> tuple[_Knapsack, int]:
        """B(low, top) is the larger of the best pattern of this knapsack and the gain of an uncut run, the second result."""
        items, uncut = [], 0
        for item_width, gain, reach in self.items:
            limit = reach // (low * item_width) if self.single_run else self.max_strips
            if limit > 0:
                items.append((item_width // self.grid, gain, limit))
                if item_width == self.width:
                    uncut = max(uncut, gain)
        remnant = None
        if self.rules["min_remnant_nm"] is not None and self.credit > 0:
            narrowest = max(self.rules["min_remnant_nm"], _ceil_div(self.rules["min_remnant_g"] * self.width, top))
            if narrowest <= self.cap:
                start = _ceil_div(self.cap * self.credit, self.grid)
                remnant = _Remnant(start, self.credit, (self.cap - narrowest) // self.grid)
        items = _useful_copies(items, self.size, self.max_strips)
        return _Knapsack(items, self.size, self.max_strips, self.full_from, remnant), uncut

    def value(self, top: int, best: int) -> int:
        """value(low, top) for B(low, top) = best. It falls when best grows."""
        num = top * (self.width * self.metal - self.grid * best) + (self.weight - top) * self.coil["return_rate"] * self.width
        return self.handling + num // (1000 * self.width)


def _coil_term(coil: _PricedCoil, levels: list[int], patterns: _Patterns) -> int:
    # Only the smallest value counts. So the ranges wait in a queue ordered by an estimate that is never too large, and only the
    # estimate of the first one is improved, step by step: 0 = rough, 1 = linear bound, 2 = strips not counted, 3 = exact. When
    # the first one is exact, no other range can be smaller.
    ranges = coil.ranges(levels)
    patterns.spend(1000 * (len(ranges) + len(coil.items)))
    queue = [(coil.value(top, coil.rough), 0, low, top) for low, top in ranges]
    heapify(queue)
    while queue[0][0] < 0:
        estimate, step, low, top = queue[0]
        if step == 3:
            return estimate
        patterns.spend(1000 * (10 + len(coil.items)))
        knapsack, uncut = coil.knapsack(low, top)
        if step == 0:
            best, exact = _bounds(knapsack).total, False
        else:
            best, exact = patterns.relaxed(knapsack) if step == 1 else (patterns.best(knapsack), True)
        heapreplace(queue, (coil.value(top, max(uncut, best)), 3 if exact or best <= uncut else step + 1, low, top))
    return 0


def _useful_copies(items: list[tuple[int, int, int]], size: int, max_strips: int) -> tuple[tuple[int, int, int], ...]:
    """Cap every limit at what fits. Strips of equal size are interchangeable, so only the most valuable of them are kept."""
    result: list[tuple[int, int, int]] = []
    previous, room = -1, 0
    for units, gain, limit in sorted(items, key=lambda item: (item[0], -item[1])):
        if units != previous:
            previous, room = units, min(max_strips, size // units) if units else max_strips
        if room > 0:
            copies = min(limit, room)
            room -= copies
            result.append((units, gain, copies))
    return tuple(result)


def _doubling(limit: int) -> Iterator[int]:
    """1, 2, 4, ... and a remainder: taking or leaving each of these bundles once gives every count from 0 to limit."""
    copies = 1
    while limit > 0:
        copies = min(copies, limit)
        yield copies
        limit -= copies
        copies *= 2


class _Bounds(NamedTuple):
    """No pattern earns more than `total`, and one with k copies of an item earns at most total - k * loss."""

    total: int
    items: list[tuple[int, int, int, int]]  # (loss, units, gain, limit)

    def worthwhile(self, loss: int, limit: int, found: int) -> int:
        """The most copies of an item that a pattern better than `found` can have: every copy costs the loss once."""
        return min(limit, (self.total - found - 1) // loss) if loss > 0 else limit


def _bounds(knapsack: _Knapsack, count_strips: bool = False) -> _Bounds:
    """Charge a rent for every unit of width and, if strips are counted, a fee per strip.

    With rent r >= 0 and fee f >= 0 a pattern of s units and N strips earns
    sum(n * gain) = r*s + f*N + sum(n * (gain - r*units - f)) <= r*size + f*max_strips + sum(limit * max(0, gain - r*units - f)).
    A strip with gain < r*units + f lowers this by the difference, its loss. If r >= slope, a remnant earns at most the rent of
    the width it takes, apart from the rounding in `start`. This holds for every r and f, so they may be chosen with floats.
    """
    items, size, max_strips, _, remnant = knapsack
    fee = _strip_fee(knapsack) if count_strips else 0
    rent_num, rent_den, room = 0, 1, size
    for units, gain, limit in _by_value(items, fee):
        room -= units * limit
        if room < 0:
            rent_num, rent_den = gain - fee, units
            break
    rounding = 0
    if remnant:
        rounding = remnant.start - remnant.slope * size
        if rent_num < remnant.slope * rent_den:
            rent_num, rent_den = remnant.slope, 1
    total = rent_num * size + (rounding + fee * max_strips) * rent_den
    losses = []
    for units, gain, limit in items:
        loss = rent_num * units + (fee - gain) * rent_den
        total += limit * max(0, -loss)
        losses.append((loss // rent_den, units, gain, limit))
    return _Bounds(total // rent_den, losses)


def _by_value(items: tuple[tuple[int, int, int], ...], fee: int) -> list[tuple[int, int, int]]:
    """The items worth more than the fee, best value per unit of width first."""
    return sorted((item for item in items if item[1] > fee), key=lambda item: item[0] / (item[1] - fee))


def _strip_fee(knapsack: _Knapsack) -> int:
    """The smallest fee per strip at which filling the width by value takes no more than max_strips strips."""
    slope = knapsack.remnant.slope if knapsack.remnant else 0
    low, high = 0, max(gain for _, gain, _ in knapsack.items)
    while low < high:
        fee = (low + high) // 2
        strips, room = 0, knapsack.size
        for units, gain, limit in _by_value(knapsack.items, fee):
            if room < units or gain - fee < slope * units:
                break
            copies = min(limit, room // units) if units else limit
            strips += copies
            room -= copies * units
        if strips > knapsack.max_strips:
            low = fee + 1
        else:
            high = fee
    return low


class _Lanes:
    """`count` numbers side by side in one big integer, so that one operation works on all of them at once.

    No number may exceed `peak`. The highest bit of each lane, the guard, is 0 between operations.
    """

    def __init__(self, peak: int, count: int) -> None:
        self.bytes = (peak.bit_length() + 8) // 8
        self.bits = 8 * self.bytes
        self.count = count
        self.ones = int.from_bytes((1).to_bytes(self.bytes, "little") * count, "little")
        self.guards = self.ones << (self.bits - 1)

    def first(self, row: int, count: int) -> int:
        return row & ((1 << (self.bits * count)) - 1)

    def at(self, row: int, lane: int) -> int:
        return (row >> (self.bits * lane)) & ((1 << self.bits) - 1)

    def larger(self, a: int, b: int) -> int:
        """The larger number of a and b in every lane."""
        difference = (a | self.guards) - b
        kept = difference & self.guards  # the guard survives the subtraction where a >= b
        return b + (difference & (kept - (kept >> (self.bits - 1))))

    def adding(self, steps: int, gain: int) -> Callable[[int], int]:
        """A function that adds gain to every lane and moves all lanes up by `steps`; lanes that leave the row are dropped."""
        added, staying, shift = gain * self.ones, self.first(-1, self.count - steps), self.bits * steps
        return lambda row: ((row + added) & staying) << shift

    def largest(self, row: int) -> int:
        count = self.count
        while count > 1:
            half = (count + 1) // 2
            row = self.larger(self.first(row, half), row >> (self.bits * half))
            count = half
        return row

    def bonus(self, remnant: _Remnant) -> int:
        steps = int.from_bytes(b"".join(s.to_bytes(self.bytes, "little") for s in range(self.count)), "little")
        return self.first(remnant.start * self.ones - remnant.slope * steps, remnant.last + 1)


class _Patterns:
    """Solves knapsacks and keeps the answers, because many coils of a stock are alike."""

    def __init__(self, allowance: int) -> None:
        self.allowance = allowance
        self.known: dict[_Knapsack, tuple[int, bool]] = {}
        self.known_items = 0

    def relaxed(self, knapsack: _Knapsack) -> tuple[int, bool]:
        """The best pattern when strips are not counted, and whether that pattern is allowed. If not, it is an upper bound."""
        if knapsack not in self.known:
            answer = self._relaxed(knapsack)
            self.known_items += len(knapsack.items)
            if self.known_items > MAX_REMEMBERED_ITEMS:
                self.known.clear()
                self.known_items = len(knapsack.items)
            self.known[knapsack] = answer
        return self.known[knapsack]

    def best(self, knapsack: _Knapsack) -> int:
        bound, exact = self.relaxed(knapsack)
        if not exact:
            bound = self._counted(knapsack, bound)
            self.known[knapsack] = (bound, True)
        return bound

    def spend(self, steps: int) -> None:
        self.allowance -= steps
        if self.allowance < 0:
            raise _CannotCheck("finding the best patterns needs too much work")

    def _relaxed(self, knapsack: _Knapsack) -> tuple[int, bool]:
        """Table over the size: lane s holds the best gain of the patterns of at most s units."""
        _, size, max_strips, full_from, remnant = knapsack
        bounds = _bounds(knapsack)
        most = sum(gain * limit for _, gain, limit in knapsack.items) + (remnant.start if remnant else 0)
        # Each number is gain * scale - strips, so that among equal gains the pattern with the fewest strips wins.
        scale = sum(limit for _, _, limit in knapsack.items) + 1
        lanes = _Lanes(most * scale, size + 1)
        table = 0
        for loss, units, gain, limit in sorted(bounds.items):
            found = _ceil_div(lanes.at(table, size), scale)
            if remnant:
                found = max(found, _ceil_div(lanes.at(table, remnant.last), scale) + remnant.start - remnant.slope * remnant.last)
            if bounds.total - loss <= found:
                break
            for copies in _doubling(bounds.worthwhile(loss, limit, found)):
                self.spend(lanes.count * lanes.bytes)
                add = lanes.adding(units * copies, (gain * scale - 1) * copies)
                table = lanes.larger(table, add(table))
        if remnant:
            table += scale * lanes.bonus(remnant)
        packed = lanes.largest(table)
        gain = _ceil_div(packed, scale)
        strips = gain * scale - packed
        # A pattern of exactly max_strips strips may not have a remnant and may have to be wide enough (R4).
        safe_strips = max_strips if remnant is None and full_from == 0 else max_strips - 1
        return gain, strips <= safe_strips

    def _counted(self, knapsack: _Knapsack, bound: int) -> int:
        """Table over the strips and the size: lane s of row n holds the best gain of exactly n strips and exactly s units."""
        items, size, max_strips, full_from, remnant = knapsack
        most = max_strips * max(gain for _, gain, _ in items)
        extra = remnant.start if remnant else 0
        # A lane that no pattern reaches holds a number below `reached`: it starts at 0 and can only grow by most + extra.
        reached = most + extra + 1
        lanes = _Lanes(reached + most + extra, size + 1)
        if (max_strips + 1) * lanes.count * lanes.bytes > MAX_TABLE_BYTES:
            raise _CannotCheck("a table over the strip count and the width does not fit into memory")
        self.spend(500 * len(items) * most.bit_length())  # what _strip_fee costs
        rows = [reached] + [0] * max_strips
        bonus = lanes.bonus(remnant) if remnant else 0

        def best_so_far() -> int:
            best = lanes.largest(reduce(lanes.larger, rows[:-1]) + bonus)
            full = lanes.largest(rows[-1] >> (lanes.bits * full_from)) if full_from <= size else 0
            return max(best, full) - reached

        bounds = _bounds(knapsack, count_strips=True)
        bound = min(bound, bounds.total)
        for loss, units, gain, limit in sorted(bounds.items):
            found = best_so_far()
            if min(bound, bounds.total - loss) <= found:
                break
            for copies in _doubling(bounds.worthwhile(loss, limit, found)):
                self.spend((max_strips + 1 - copies) * lanes.count * lanes.bytes)
                add = lanes.adding(units * copies, gain * copies)
                for n in range(max_strips, copies - 1, -1):
                    if rows[n - copies]:
                        rows[n] = lanes.larger(rows[n], add(rows[n - copies]))
        return best_so_far()


# ------------------------------------------------------------------------------
# Command line
# ------------------------------------------------------------------------------


class _Unreadable(Exception):
    pass


def _read_file(path: str) -> Any:
    """Parse strict JSON: no duplicate keys, because two readers could pick different ones, and no NaN or Infinity."""

    def no_duplicates(pairs: list[tuple[str, Any]]) -> dict:
        record: dict[str, Any] = {}
        for key, value in pairs:
            if key in record:
                raise ValueError(f"the key {key[:40]!r} appears twice in one object")
            record[key] = value
        return record

    def integer(text: str) -> int:
        # Newer Python versions have this limit themselves. Without it a file of digits keeps int() busy for hours.
        if len(text) > 4300:
            raise ValueError(f"a number with {len(text)} digits")
        return int(text)

    def constant(text: str) -> None:
        raise ValueError(f"{text} is not a JSON number")

    try:
        with open(path, "rb") as file:
            content = file.read(MAX_FILE_BYTES + 1)
        if len(content) > MAX_FILE_BYTES:
            raise ValueError(f"larger than {MAX_FILE_BYTES} bytes")
        text = content.decode("utf-8-sig")
        return json.loads(text, object_pairs_hook=no_duplicates, parse_int=integer, parse_constant=constant)
    except RecursionError:
        raise _Unreadable("the lists and objects are nested too deeply") from None
    except (OSError, ValueError) as error:
        raise _Unreadable(getattr(error, "strerror", None) or str(error)) from None


def _summary(certificate: dict, result: dict) -> str:
    lines = []
    if result["total"] is not None:
        rows = [("", "total", "metal only")]
        cost, floor = ([result[name][key] for name in ("total", "metal")] for key in ("cost", "floor"))
        per, currency = certificate["units_per_currency"], _plain(certificate["currency"])
        # Rounded so that the printed floor is never more than what is proven and the printed cost never less than the plan costs.
        rows.append(("plan cost", *(_money(units, per, round_up=True) for units in cost)))
        rows.append(("proven floor", *("not finished" if f is None else _money(f, per, round_up=False) for f in floor)))
        gaps = (None if f is None else c - f for c, f in zip(cost, floor, strict=True))
        rows.append(("difference", *("" if gap is None else _money(gap, per, round_up=True) for gap in gaps)))
        counts = f"coils: {len(certificate['coils'])}, orders: {len(certificate['orders'])}"
        counts += f", runs: {len(certificate['plan']['runs'])}, setups: {result['setups']}"
        counts += f", short orders: {sum(order['short'] > 0 for order in result['orders'])}"
        lines += [f"{_plain(certificate['title'])} ({_plain(certificate['created_at'])})", counts, ""]
        lines += [f"{name:<14}{total:>20}{metal:>20}" for name, total, metal in rows]
        lines += [f"{'':<14}{'(' + currency + ')':>20}{'(' + currency + ')':>20}", ""]
        locked = sum(coil["locked"] for coil in certificate["coils"])
        if locked:
            lines.append(f"{locked} of {len(certificate['coils'])} coils are locked: the floor only covers plans that contain")
            lines.append("exactly their runs.")
    if result["valid"]:
        lines.append("VALID. The plan keeps every rule in the file and costs what the file claims,")
        lines.append("and no plan under these rules can cost less than the proven floor.")
        lines.append("Not checked: whether the data in the file is true.")
    elif _unfinished(result):
        lines.append("NOT FINISHED. Nothing wrong was found, but the file needs more work than this checker allows,")
        lines.append("so not every floor is confirmed. The limits are explained at the top of coilmin_check.py.")
        lines += [f"  {problem['where']}: {problem['message']}" for problem in result["problems"]]
    else:
        lines.append(f"NOT VALID, {len(result['problems'])} problem(s):")
        for problem in result["problems"][:MAX_PRINTED_PROBLEMS]:
            lines.append(f"  {problem['code']:<6}{_plain(problem['where'])}: {_plain(problem['message'])}")
        if len(result["problems"]) > MAX_PRINTED_PROBLEMS:
            lines.append(f"  ... and {len(result['problems']) - MAX_PRINTED_PROBLEMS} more, use --json to see them all")
    return "\n".join(lines)


def _unfinished(result: dict) -> bool:
    """Section 7: some floor was not recomputed, and apart from that nothing is wrong."""
    return not result["valid"] and all(problem["code"] == "LIMIT" for problem in result["problems"])


def _money(units: int, units_per_currency: int, round_up: bool) -> str:
    hundredths = _ceil_div(100 * units, units_per_currency) if round_up else 100 * units // units_per_currency
    whole, cents = divmod(abs(hundredths), 100)
    return f"{'-' if hundredths < 0 else ''}{whole:,}.{cents:02d}"


def _plain(text: str) -> str:
    """Text from the file, short and without line breaks or terminal control codes."""
    return "".join(char if char.isprintable() else "?" for char in text[:200])


def _print(text: str, stream: TextIO) -> None:
    """Print also where the terminal cannot show every character."""
    encoding = stream.encoding or "utf-8"
    print(text.encode(encoding, "backslashreplace").decode(encoding), file=stream)


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check a Coilmin certificate without trusting the planner.")
    parser.add_argument("file", help="the certificate, a JSON file")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON")
    options = parser.parse_args(arguments)
    try:
        certificate = _read_file(options.file)
    except _Unreadable as reason:
        if options.json:
            print(json.dumps(_data_only([_problem("DATA", "file", str(reason))]), indent=2))
        _print(f"Cannot read {_plain(options.file)}: {_plain(str(reason))}", sys.stderr)
        return 2
    result = check(certificate)
    _print(json.dumps(result, indent=2) if options.json else _summary(certificate, result), sys.stdout)
    return 0 if result["valid"] else 3 if _unfinished(result) else 1


if __name__ == "__main__":
    sys.exit(main())
