"""Linear and integer master problems over a pool of columns (coil + pattern), solved with HiGHS."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

import highspy
import numpy as np

from .evaluate import ceil_div, segment_range
from .model import Instance, Run
from .pricing import Pattern

INF = highspy.kHighsInf
RANGES = 12  # so many of the heaviest ranges a pattern keeps; more only cost time
MARGIN_G = 60  # partial runs stop this far below an order's maximum, because rounding yields costs a few grams per run


class SolverError(RuntimeError):
    """HiGHS ended in a state that carries no usable solution."""


@dataclass(frozen=True, slots=True)
class Column:
    coil: int
    strips: tuple[tuple[int, int], ...]
    remnant_nm: int
    setup: tuple
    loss: float  # currency per kg consumed
    reach: int  # grams this pattern can consume before some order is over its maximum
    full: bool  # the whole coil may run with this pattern
    parts: tuple[tuple[int, int], ...]  # grams a run may take without using up the coil: separate ranges, lightest first

    @property
    def key(self) -> tuple:
        return (self.coil, self.strips, self.remnant_nm)


def make_column(inst: Instance, coil: int, pattern: Pattern) -> Column | None:
    strips, remnant = pattern
    c = inst.coils[coil]
    used = 0
    fill = 0
    widths: dict[int, int] = defaultdict(int)
    for o, n in strips:
        od = inst.orders[o]
        used += n * od.width_nm
        fill += n * od.width_nm * od.fill_rate
        widths[od.width_nm] += n
    trim = c.width_nm - used - remnant
    loss = (trim * c.trim_loss + remnant * c.remnant_loss + fill) / c.width_nm / inst.unit
    lo, hi = segment_range(inst, coil, strips, c.weight_g, remnant)
    reach = min((inst.orders[o].max_g - MARGIN_G) * c.width_nm // (n * inst.orders[o].width_nm) for o, n in strips)
    exact = all(ceil_div(c.weight_g * n * inst.orders[o].width_nm, c.width_nm) <= inst.orders[o].max_g for o, n in strips)
    full = lo <= hi and exact
    parts = _partial_ranges(inst, coil, strips, remnant, reach)
    if not full and not parts:
        return None
    setup = (c.tooling, tuple(sorted(widths.items())), remnant)
    return Column(coil, strips, remnant, setup, loss, reach, full, parts)


def without_remnant(inst: Instance, col: Column) -> Column | None:
    """The same strips with the side strip scrapped, or None when the line cannot do that.

    Coils of slightly different widths keep side strips of different widths, so each needs a setup of its own; scrapped side
    strips let them share one."""
    c = inst.coils[col.coil]
    if not col.remnant_nm:
        return None
    left = c.width_nm - sum(n * inst.orders[o].width_nm for o, n in col.strips)
    if c.max_edge_nm is not None and left > 2 * c.max_edge_nm and sum(n for _, n in col.strips) >= c.max_strips:
        return None
    return make_column(inst, col.coil, (col.strips, 0))


def _partial_ranges(inst: Instance, coil: int, strips: tuple, remnant: int, reach: int) -> tuple[tuple[int, int], ...]:
    """Grams a run may take when it does not use up the coil. There are gaps when strip coils have a least and a most weight:
    what is too heavy for one length can be too light for two."""
    c, rules = inst.coils[coil], inst.rules
    if rules.max_runs_per_coil > 1:  # other runs may take the rest; what a rest has to weigh is up to the integer model
        bottom, top = 1, c.weight_g - 1
    elif c.allow_partial:
        bottom, top = max(1, c.min_run_g), c.weight_g - c.rest_g
    else:
        return ()
    top = min(top, reach)
    out: list[tuple[int, int]] = []
    for s in range(1, 200):
        lo, hi = bottom, top
        for o, _ in strips:
            od = inst.orders[o]
            if od.min_strip_g is not None:
                lo = max(lo, ceil_div(od.min_strip_g * s * c.width_nm, od.width_nm))
            if od.max_strip_g is not None:
                hi = min(hi, od.max_strip_g * s * c.width_nm // od.width_nm)
        if remnant:
            lo = max(lo, ceil_div(rules.min_remnant_g * s * c.width_nm, remnant))
        if lo > top:
            break
        if lo <= hi:
            if out and lo <= out[-1][1] + 1:
                out[-1] = (out[-1][0], max(out[-1][1], hi))
            else:
                out.append((lo, hi))
            if hi >= top:
                break
    return tuple(out[-RANGES:])


@dataclass
class Demand:
    """What is still open per order after some runs are fixed: a shifted copy of the order curve."""

    fixed_kg: np.ndarray

    @staticmethod
    def after(inst: Instance, runs: Iterable[Run]) -> Demand:
        d = np.zeros(len(inst.orders))
        for r in runs:
            w = inst.coils[r.coil].width_nm
            for o, n in r.strips:
                d[o] += r.consumed_g * n * inst.orders[o].width_nm / w / 1000
        return Demand(d)


def _new_highs(time_limit: float | None = None) -> highspy.Highs:
    h = highspy.Highs()
    h.setOptionValue("output_flag", False)
    h.setOptionValue("threads", 1)  # every instance in a process must agree on this, or run() refuses to start
    if time_limit is not None:
        h.setOptionValue("time_limit", float(max(0.05, time_limit)))
    return h


@dataclass
class _Rows:
    """Order balance rows with their curve segments; shared by the LP and the MIP."""

    orders: list[int]
    row_of: dict[int, int] = field(default_factory=dict)
    constant: float = 0.0


def _safe_curve(curve: Sequence[tuple[int, int]]) -> list[tuple[int, float]]:
    """The cost curve with its knees moved a few grams, because rounding yields costs a few grams per run: aim a little past
    the minimum and stop a little before the maximum. New knees lie on the old curve, so no plan looks cheaper than it is.
    Knees above the straight line between their neighbours are dropped: a linear model would fill such segments out of order."""
    out: list[tuple[int, float]] = [curve[0]]
    for i in range(1, len(curve)):
        (g0, c0), (g1, c1) = (curve[i - 1], curve[i]) if i == len(curve) - 1 else (curve[i], curve[i + 1])
        shift = min(MARGIN_G, (g1 - g0) // 4)
        g = g1 - shift if i == len(curve) - 1 else g0 + shift
        c = c0 + (c1 - c0) * (g - g0) / (g1 - g0)
        while len(out) > 1 and (out[-1][1] - out[-2][1]) * (g - out[-2][0]) >= (c - out[-2][1]) * (out[-1][0] - out[-2][0]):
            out.pop()
        out.append((g, c))
    return out


def _add_orders(h: highspy.Highs, inst: Instance, orders: Sequence[int], demand: Demand) -> _Rows:
    rows = _Rows(list(orders), {o: i for i, o in enumerate(orders)})
    unit = inst.unit
    none_i, none_f = np.array([], np.int32), np.array([])
    for o in orders:
        f = float(demand.fixed_kg[o])
        h.addRow(-f, -f, 0, none_i, none_f)
    for o in orders:
        od = inst.orders[o]
        r = rows.row_of[o]
        rows.constant += od.curve[0][1] / unit
        knees = _safe_curve(od.curve)
        dearest = 1.0
        # the last grams up to the maximum cost a trifle, so that they are only used by coils that fit exactly
        (g0, c0), (g1, c1) = knees[-1], od.curve[-1]
        parts = [((c1 - c0) / unit / ((g1 - g0) / 1000) + 1, (g1 - g0) / 1000)] if g1 > g0 else []
        for (g0, c0), (g1, c1) in zip(knees, knees[1:], strict=False):
            slope, length = (c1 - c0) / unit / ((g1 - g0) / 1000), (g1 - g0) / 1000
            parts.append((slope, length))
            dearest = max(dearest, abs(slope))
        # escape hatch: a fixed plan may already sit above the maximum
        for slope, length in [*parts, (1000 * dearest, INF)]:
            h.addCol(slope, 0.0, length, 1, np.array([r], np.int32), np.array([-1.0]))
    # Without this the objective is a huge negative number (what deliveries save against delivering nothing), and a relative
    # gap of 0.01% of that is more than the plan itself costs.
    h.changeObjectiveOffset(rows.constant)
    return rows


def lp_grams(inst: Instance, col: Column) -> int:
    """What a pattern takes of its coil in the relaxation. When a coil may run more than once, a pattern that can only take a
    part shares the coil with others, so the whole coil is what the bound counts with too."""
    return inst.coils[col.coil].weight_g if col.full or inst.rules.max_runs_per_coil > 1 else col.parts[-1][1]


class LpMaster:
    """Column generation master. A pattern enters as a full-coil run or, failing that, at its longest partial run."""

    def __init__(self, inst: Instance, orders: Sequence[int], coils: Sequence[int], demand: Demand, handling: bool = True):
        self.inst, self.handling = inst, handling
        self.h = _new_highs()
        self.rows = _add_orders(self.h, inst, orders, demand)
        self.coil_row: dict[int, int] = {}
        none_i, none_f = np.array([], np.int32), np.array([])
        for c in coils:
            self.coil_row[c] = len(orders) + len(self.coil_row)
            self.h.addRow(-INF, 1.0, 0, none_i, none_f)
        self.first = self.h.getNumCol()
        self.columns: list[Column] = []
        self.seen: set[tuple] = set()

    def add(self, cols: Iterable[Column]) -> int:
        inst = self.inst
        cost, starts, index, value = [], [], [], []
        for col in cols:
            if col.key in self.seen or col.coil not in self.coil_row:
                continue
            self.seen.add(col.key)
            self.columns.append(col)
            c = inst.coils[col.coil]
            g = lp_grams(inst, col)
            kg = g / 1000
            starts.append(len(index))
            for o, n in col.strips:
                index.append(self.rows.row_of[o])
                value.append(kg * n * inst.orders[o].width_nm / c.width_nm)
            index.append(self.coil_row[col.coil])
            value.append(1.0)
            back = (c.weight_g - g) / 1000 * c.return_rate
            cost.append(col.loss * kg + (back + (c.handling_cost if self.handling else 0)) / inst.unit)
        n = len(cost)
        if n:
            self.h.addCols(
                n, np.array(cost), np.zeros(n), np.full(n, INF), len(index),
                np.array(starts, np.int32), np.array(index, np.int32), np.array(value),
            )  # fmt: skip
        return n

    def solve(self) -> tuple[float, np.ndarray, dict[int, float]]:
        self.h.run()
        if self.h.getModelStatus() != highspy.HighsModelStatus.kOptimal:
            raise SolverError(f"LP ended as {self.h.modelStatusToString(self.h.getModelStatus())}")
        dual = np.array(self.h.getSolution().row_dual)
        obj = self.h.getInfo().objective_function_value
        price = dual[: len(self.rows.orders)]
        return obj, price, {c: float(dual[r]) for c, r in self.coil_row.items()}

    def fractions(self) -> np.ndarray:
        return np.array(self.h.getSolution().col_value)[self.first :]


def solve_restricted(
    inst: Instance,
    pool: Sequence[Column],
    fixed: Sequence[Run],
    orders: Sequence[int],
    time_limit: float,
    abs_gap: float = 0.0,
    start: Sequence[Run] = (),
) -> tuple[list[Run] | None, bool]:
    """Best integer choice of runs from `pool`, next to the `fixed` runs (None if nothing usable was found), and whether
    the solver finished, so that nothing in this pool beats it by more than `abs_gap`."""
    rules, unit = inst.rules, inst.unit
    most_runs = rules.max_runs_per_coil
    h = _new_highs(time_limit)
    h.setOptionValue("mip_rel_gap", 1e-4)
    h.setOptionValue("mip_abs_gap", max(1e-6, abs_gap))
    rows = _add_orders(h, inst, orders, Demand.after(inst, fixed))
    none_i, none_f = np.array([], np.int32), np.array([])
    nrow = len(rows.orders)
    ints: list[int] = []
    paid = {_key(inst, r) for r in fixed}
    setup_cost = rules.setup_cost / unit

    def row(lo: float, hi: float) -> int:
        nonlocal nrow
        h.addRow(lo, hi, 0, none_i, none_f)
        nrow += 1
        return nrow - 1

    def col(cost: float, hi: float, entries: list[tuple[int, float]], integer: bool) -> int:
        j = h.getNumCol()
        h.addCol(cost, 0.0, hi, len(entries), np.array([r for r, _ in entries], np.int32), np.array([v for _, v in entries]))
        if integer:
            ints.append(j)
        return j

    by_coil: dict[int, list[Column]] = defaultdict(list)
    for p in pool:
        by_coil[p.coil].append(p)
    multi = most_runs > 1
    setup_row: dict[tuple, int] = {}
    setup_col: dict[tuple, int] = {}
    if setup_cost > 0:
        uses: dict[tuple, int] = defaultdict(int)
        for p in pool:
            uses[p.setup] += p.full + len(p.parts)
        for k, n in uses.items():
            if k not in paid:
                setup_row[k] = row(-INF, 0.0)
                cap = min(n, sum(1 for _ in by_coil) * most_runs)
                setup_col[k] = col(setup_cost, 1.0, [(setup_row[k], -float(cap))], True)

    # column, choice variable, amount variable and the range of the amount; the last two only for runs of a part of the coil
    picks: list[tuple[Column, int, int | None, tuple[int, int]]] = []
    shared_out: dict[int, tuple[int, int]] = {}  # coil: (it is used, nothing of it is left), when it may run more than once
    for ci, cols in by_coil.items():
        c = inst.coils[ci]
        kg = c.weight_g / 1000
        hand, back = c.handling_cost / unit, c.return_rate / unit
        pick_row = row(-INF, float(most_runs))
        metal_row = rest_row = used_row = -1
        if multi:
            # used - spent: rest is either zero (done = 1) or at least min_return
            metal_row = row(-INF, 0.0)  # sum(q) - kg*used + min_return*(used - done) <= 0
            rest_row = row(0.0, INF)  # sum(q) - kg*done >= 0
            used_row = row(-INF, 0.0)  # sum(choice) - R*used <= 0
            mr = c.rest_g / 1000
            tie = row(-INF if c.allow_partial else 0.0, 0.0)  # done <= used; without partial coils nothing may be left
            some = col(back * kg, 1.0, [(metal_row, mr - kg), (used_row, -float(most_runs)), (tie, -1.0)], True)
            shared_out[ci] = some, col(0.0, 1.0, [(metal_row, -mr), (rest_row, -kg), (tie, 1.0)], True)
        for p in cols:
            gives = [(rows.row_of[o], n * inst.orders[o].width_nm / c.width_nm) for o, n in p.strips]
            shared = [(setup_row[p.setup], 1.0)] if p.setup in setup_row else []
            shared.append((pick_row, 1.0))
            if multi:
                shared.append((used_row, 1.0))
            if p.full:
                e = [(r, v * kg) for r, v in gives] + shared
                if multi:
                    e += [(metal_row, kg), (rest_row, kg)]
                picks.append((p, col(p.loss * kg + hand - (back * kg if multi else 0.0), 1.0, e, True), None, (0, 0)))
            for span in p.parts:
                a, b = span[0] / 1000, span[1] / 1000
                up, dn = row(-INF, 0.0), row(0.0, INF)
                y = col(hand + (0.0 if multi else back * kg), 1.0, [(up, -b), (dn, -a), *shared], True)
                e = gives + [(up, 1.0), (dn, 1.0)] + ([(metal_row, 1.0), (rest_row, 1.0)] if multi else [])
                q = col(p.loss - back, b, e, False)
                picks.append((p, y, q, span))
                if multi and span[0] < c.min_run_g:  # a run may only be this short when nothing is left of the coil
                    short, least = row(0.0, INF), c.min_run_g / 1000
                    for j, v in ((q, 1.0), (y, -least), (shared_out[ci][1], least)):
                        h.changeCoeff(short, j, v)
    if ints:
        h.changeColsIntegrality(len(ints), np.array(ints, np.int32), np.full(len(ints), 1, np.uint8))
    if start and ints:
        begun = {(q.coil, q.strips, q.remnant_nm): q.consumed_g for q in start}
        on = dict.fromkeys(ints, 0.0)
        for ci, (some, all_of_it) in shared_out.items():
            spent = sum(q.consumed_g for q in start if q.coil == ci)
            on[some], on[all_of_it] = float(spent > 0), float(spent == inst.coils[ci].weight_g)
        for p, y, q, (a, b) in picks:
            g = begun.get(p.key)
            if g is not None and (g == inst.coils[p.coil].weight_g if q is None else a <= g <= b):
                on[y] = 1.0
        for p, y, _, _ in picks:
            if on[y] and p.setup in setup_col:
                on[setup_col[p.setup]] = 1.0
        idx = np.array(sorted(on), np.int32)
        h.setSolution(len(idx), idx, np.array([on[int(j)] for j in idx]))
    h.run()
    if h.getInfo().primal_solution_status != 2:  # time ran out before any plan was found
        return None, False
    finished = h.getModelStatus() == highspy.HighsModelStatus.kOptimal
    x = np.array(h.getSolution().col_value)
    taken: list[tuple[Column, int]] = []
    for p, y, q, (a, b) in picks:
        if x[y] > 0.5:
            taken.append((p, inst.coils[p.coil].weight_g if q is None else min(max(int(round(x[q] * 1000)), a), b)))
    for ci, (_, all_of_it) in shared_out.items():  # rounding must not leave a gram, or a rest a gram too light
        mine = [k for k, (p, _) in enumerate(taken) if p.coil == ci]
        if mine:
            left = inst.coils[ci].weight_g - sum(taken[k][1] for k in mine)
            want = 0 if x[all_of_it] > 0.5 else max(left, inst.coils[ci].rest_g)
            k = max(mine, key=lambda k: taken[k][1])
            taken[k] = taken[k][0], taken[k][1] + left - want
    runs: list[Run] = []
    for p, g in taken:
        lo, hi = segment_range(inst, p.coil, p.strips, g, p.remnant_nm)
        if lo > hi:
            return None, False
        runs.append(Run(p.coil, g, p.strips, p.remnant_nm, lo))
    return below_maximum(inst, runs, fixed), finished


def below_maximum(inst: Instance, runs: list[Run], fixed: Sequence[Run]) -> list[Run]:
    """Shorten partial runs by the few grams that rounding may put an order above its maximum."""
    got: dict[int, int] = defaultdict(int)
    left = {r.coil: inst.coils[r.coil].weight_g for r in runs}
    for r in runs:
        left[r.coil] -= r.consumed_g
    for r in [*fixed, *runs]:
        for o, n in r.strips:
            got[o] += ceil_div(r.consumed_g * n * inst.orders[o].width_nm, inst.coils[r.coil].width_nm)
    out = list(runs)
    for i, r in enumerate(out):
        c = inst.coils[r.coil]
        over = max(
            (ceil_div((got[o] - inst.orders[o].max_g) * c.width_nm, n * inst.orders[o].width_nm) for o, n in r.strips), default=0
        )
        if over <= 0 or over > 1000 or not left[r.coil]:
            continue
        q = r.consumed_g - over
        a, b = segment_range(inst, r.coil, r.strips, q, r.remnant_nm)
        if q >= max(1, c.min_run_g) and a <= b:
            out[i] = Run(r.coil, q, r.strips, r.remnant_nm, a)
            left[r.coil] += over
            for o, n in r.strips:
                w = n * inst.orders[o].width_nm
                got[o] += ceil_div(q * w, c.width_nm) - ceil_div(r.consumed_g * w, c.width_nm)
    return out


def _key(inst: Instance, r: Run) -> tuple:
    from .evaluate import setup_key

    return setup_key(inst, r)
