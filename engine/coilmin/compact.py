"""Exact small model that picks strips and consumed weight together, for a handful of coils.

Patterns from column generation are perfect at the current prices but rarely hit an order weight exactly. Here the strip
counts are integer variables, and `weight = consumed * count` is linearised bit by bit, so a hole of a few coils is solved
over every pattern there is. Every coil runs at most once here, also where the rules allow more.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from .evaluate import ceil_div, segment_range
from .master import INF, Demand, _add_orders, _new_highs, below_maximum
from .model import Instance, Run
from .pricing import partial_window

MM = 1_000_000


def solve_compact(
    inst: Instance,
    coils: Sequence[int],
    fixed: Sequence[Run],
    orders: Sequence[int],
    start: Sequence[Run],
    time_limit: float,
    abs_gap: float = 0.0,
) -> list[Run] | None:
    unit = inst.unit
    demand = Demand.after(inst, fixed)
    h = _new_highs(time_limit)
    h.setOptionValue("mip_rel_gap", 1e-4)
    h.setOptionValue("mip_abs_gap", max(1e-6, abs_gap))
    rows = _add_orders(h, inst, orders, demand)
    cost: list[float] = []
    upper: list[float] = []
    ints: list[int] = []
    base = h.getNumCol()
    r_lo: list[float] = []
    r_hi: list[float] = []
    entries: list[list[tuple[int, float]]] = []
    order_entries: dict[int, list[tuple[int, float]]] = {o: [] for o in orders}

    def var(c: float, ub: float, integer: bool = False) -> int:
        cost.append(c)
        upper.append(ub)
        j = base + len(cost) - 1
        if integer:
            ints.append(j)
        return j

    def con(lo: float, hi: float, e: list[tuple[int, float]]) -> None:
        r_lo.append(lo)
        r_hi.append(hi)
        entries.append(e)

    begun = {r.coil: r for r in start}
    if len(begun) < len(start):  # a coil that runs twice has no place in this model
        begun = {}
    x0: dict[int, float] = {}
    build = []
    for ci in coils:
        c = inst.coils[ci]
        kg = c.weight_g / 1000
        w = c.width_nm / MM
        cap = c.cap / MM
        lo, hi = partial_window(inst, ci)
        hi = min(hi, c.weight_g - c.rest_g)
        partial = lo <= hi
        back = c.return_rate / unit
        loss, credit = c.trim_loss / unit, max(0, c.remnant_rate - c.scrap_rate) / unit
        s = begun.get(ci)
        y = var(c.handling_cost / unit + inst.rules.setup_cost / unit + back * kg, 1, True)
        full = var(0.0, 1, True)
        q = var(loss - back, kg)
        con(-INF, 0, [(full, 1), (y, -1)])
        con(0, INF, [(q, 1), (full, -kg)])
        con(-INF, 0, [(q, 1), (y, -(hi / 1000 if partial else 0.0)), (full, -(kg - (hi / 1000 if partial else 0.0)))])
        con(0, INF, [(q, 1), (y, -(lo / 1000 if partial else kg))])
        if s:
            x0.update({y: 1, full: float(s.consumed_g == c.weight_g), q: s.consumed_g / 1000})
        # How often the run is cut across only matters when strip coils have a least weight, and more than once is only
        # needed when some have a most weight.
        limits = [(inst.orders[o].min_strip_g, inst.orders[o].max_strip_g, inst.orders[o].width_nm) for o in inst.eligible[ci]]
        light = any(a for a, _, _ in limits) or (inst.rules.min_remnant_nm is not None and inst.rules.min_remnant_g > 0)
        most_cuts = min(200, max((ceil_div(c.weight_g * wide, c.width_nm * b) for _, b, wide in limits if b), default=1))
        cuts = var(0.0, most_cuts, True) if light and most_cuts > 1 else None
        if cuts is not None and s:
            x0[cuts] = s.segments
        width_e, count_e, got_e = [], [], []
        parts = []
        have = dict(s.strips) if s else {}
        for o in inst.eligible[ci]:
            od = inst.orders[o]
            if od.width_nm > c.cap:
                continue
            open_g = od.max_g - demand.fixed_kg[o] * 1000 + 1  # a coil may fit exactly
            least = lo if partial else c.weight_g
            most = min(c.max_strips, c.cap // od.width_nm, int(open_g * c.width_nm // (least * od.width_nm)) if open_g > 0 else 0)
            if most <= 0:
                continue
            ow = od.width_nm / MM
            share = ow / w
            bits = []
            b = 1
            left = most
            while left > 0:
                b = min(b, left)
                bit = var(0.0, 1, True)
                amt = var(-(loss - od.fill_rate / unit) * share * b, kg)
                con(-INF, 0, [(amt, 1), (bit, -kg)])
                con(-INF, 0, [(amt, 1), (q, -1)])
                con(-kg, INF, [(amt, 1), (q, -1), (bit, -kg)])
                width_e.append((bit, ow * b))
                count_e.append((bit, float(b)))
                got_e.append((amt, share * b))
                order_entries[o].append((amt, share * b))
                if od.min_strip_g and cuts is not None:
                    con(
                        -od.min_strip_g / 1000 * most_cuts,
                        INF,
                        [(q, share), (cuts, -od.min_strip_g / 1000), (bit, -od.min_strip_g / 1000 * most_cuts)],
                    )
                elif od.min_strip_g:
                    con(0, INF, [(q, share), (bit, -od.min_strip_g / 1000)])
                if od.max_strip_g and cuts is not None:
                    con(-INF, kg * share, [(q, share), (cuts, -od.max_strip_g / 1000), (bit, kg * share)])
                bits.append((bit, amt, b))
                left -= b
                b *= 2
            n0 = have.get(o, 0)
            for bit, amt, b in reversed(bits):
                if n0 >= b:
                    n0 -= b
                    x0[bit] = 1
                    x0[amt] = x0[q]
            parts.append((o, bits))
        keep = None
        lim = inst.rules.min_remnant_nm
        if lim is not None and credit > 0 and c.cap >= lim:
            keep = var(0.0, 1, True)
            amt = var(-credit, kg)
            con(-INF, 0, [(amt, 1), (keep, -kg)])
            con(-INF, 0, [(amt, 1), (q, -cap / w), *got_e])
            if inst.rules.min_remnant_g:
                least_g = inst.rules.min_remnant_g / 1000
                if cuts is None:
                    con(0, INF, [(amt, 1), (keep, -least_g)])
                else:
                    con(-least_g * most_cuts, INF, [(amt, 1), (cuts, -least_g), (keep, -least_g * most_cuts)])
            width_e.append((keep, lim / MM))
            count_e.append((keep, 1.0))
            con(-INF, 0, [(keep, 1), (y, -1)])
            if s and s.remnant_nm:
                x0.update({keep: 1, amt: x0[q] * s.remnant_nm / c.width_nm})
        if c.max_edge_nm is not None:
            # a surplus too wide for the scrap winder takes a strip slot of its own
            wide = var(0.0, 1, True)
            spare = (c.width_nm - 2 * c.max_edge_nm) / MM
            e = [(y, spare), (wide, -spare), *[(j, -v) for j, v in width_e if j != keep]]
            if keep is not None:
                e.append((keep, -spare))
            con(-INF, 0, e)
            count_e.append((wide, 1.0))
            if s:
                used = sum(n * inst.orders[o].width_nm for o, n in s.strips)
                if c.width_nm - used - s.remnant_nm > 2 * c.max_edge_nm:
                    x0[wide] = 1
        con(-INF, 0, [*width_e, (y, -cap)])
        con(-INF, 0, [*count_e, (y, -float(c.max_strips))])
        con(0, INF, [*[(j, v) for j, v in count_e if j != keep], (y, -1.0)])
        build.append((ci, y, full, q, parts, keep))
    n = len(cost)
    if not n:
        return None
    none_i, none_f = np.array([], np.int32), np.array([])
    h.addCols(n, np.array(cost), np.zeros(n), np.array(upper, float), 0, np.zeros(n, np.int32), none_i, none_f)
    starts, index, value = [], [], []
    for e in entries:
        starts.append(len(index))
        for j, v in e:
            index.append(j)
            value.append(v)
    h.addRows(
        len(entries), np.array(r_lo), np.array(r_hi), len(index),
        np.array(starts, np.int32), np.array(index, np.int32), np.array(value),
    )  # fmt: skip
    for o, e in order_entries.items():
        for j, v in e:
            h.changeCoeff(rows.row_of[o], j, v)
    h.changeColsIntegrality(len(ints), np.array(ints, np.int32), np.full(len(ints), 1, np.uint8))
    if x0 and start:
        for j in range(base, base + n):
            x0.setdefault(j, 0.0)
        idx = np.array(sorted(x0), np.int32)
        h.setSolution(len(idx), idx, np.array([x0[int(j)] for j in idx]))
    h.run()
    if h.getInfo().primal_solution_status != 2:
        return None
    x = np.array(h.getSolution().col_value)
    runs = []
    for ci, y, full, q, parts, keep in build:
        c = inst.coils[ci]
        if x[y] < 0.5:
            continue
        strips = []
        used = 0
        for o, bits in parts:
            k = sum(b for bit, _, b in bits if x[bit] > 0.5)
            if k:
                strips.append((o, k))
                used += k * inst.orders[o].width_nm
        if not strips:
            return None
        g = c.weight_g if x[full] > 0.5 else int(round(x[q] * 1000))
        remnant = c.cap - used if keep is not None and x[keep] > 0.5 else 0
        # rounding to grams may miss a limit of the strip coils by one
        near = [g] if g == c.weight_g else [v for v in (g, g - 1, g + 1, g - 2, g + 2) if 0 < v <= c.weight_g - c.rest_g]
        for g in near:
            a, b = segment_range(inst, ci, strips, g, remnant)
            if a <= b:
                break
        else:
            return None
        runs.append(Run(ci, g, tuple(strips), remnant, a))
    return below_maximum(inst, runs, fixed)
