"""Which master coil width would waste least on the open orders?

For every grade and gauge this solves a small linear program per candidate width: cover the orders from as much metal of
that one width as needed. It ignores setups and whole-coil rounding, so it compares widths; it does not promise a plan.
All open orders count, also those that no coil in stock can serve: they are the ones somebody has to buy for.
"""

from __future__ import annotations

import multiprocessing as mp
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from typing import Any

import highspy
import numpy as np

from .compile import Compiled, band_for, grams, nm, same_name, tolerance
from .domain import OrderRow, Settings
from .kernel import best_with_each
from .master import INF, _new_highs
from .model import Coil, Instance, Order, Rules
from .pricing import Pattern, Pricer

UNIT = 1_000_000  # value of a kilogram of metal; only shares of it matter here
PRECISION = 2e-5  # of the share lost
ALIKE = 1.5  # how often a round may use an order, on average over the orders of a pattern
CELLS = 1600  # width steps of the first, rough comparison
EXACT = 100  # so many order widths, those with the most metal; orders of other widths count as the nearest of them, to save time
Strips = tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class _Material:
    """The open orders of one grade and gauge, and the coil widths to try for them."""

    grade: str
    thickness_mm: float
    orders: list[OrderRow]
    never: list[OrderRow]  # the line cannot make these from any width
    edge_mm: float
    max_strips: int
    stock: set[float]
    widths: list[float]


def advise(comp: Compiled, step_mm: float = 10, limit: int = 160, workers: int = 1, seconds: float = 60) -> list[dict[str, Any]]:
    """One entry per grade and gauge with the loss for each width, best widths first in `best`.

    When `seconds` do not suffice for every width, those between the ones already done are left out and counted in `skipped`."""
    end = time.monotonic() + seconds
    materials = _materials(comp, step_mm, limit)
    ctx = mp.get_context("fork" if "fork" in mp.get_all_start_methods() else "spawn")
    with ProcessPoolExecutor(workers, mp_context=ctx, initializer=_init, initargs=(comp.settings, materials, end)) as ex:
        # for every material: widths in stock and a rough scale first, then what lies between
        todo = sorted(
            (0 if w in m.stock else next(r for r, n in enumerate((8, 4, 2, 1)) if i % n == 0), i, k)
            for k, m in enumerate(materials)
            for i, w in enumerate(m.widths)
        )
        found = {(k, i): ex.submit(_try, k, i) for _, i, k in todo}
        loss = {at: f.result() for at, f in found.items()}
    lost = {o.id for o in comp.unserved}
    out = []
    for k, m in enumerate(materials):
        table = [
            {"width_mm": w, "loss_pct": round(x * 100, 4), "in_stock": w in m.stock}
            for i, w in enumerate(m.widths)
            if (x := loss[k, i]) is not None
        ]
        waiting = [o for o in m.orders if o.id in lost]
        if table:
            out.append(
                {
                    "grade": m.grade,
                    "thickness_mm": m.thickness_mm,
                    "orders": len(m.orders),
                    "weight_kg": _kg(m.orders),
                    "unserved_orders": len(waiting),  # no coil in stock fits
                    "unserved_kg": _kg(waiting),
                    "left_out_orders": len(m.never),
                    "left_out_kg": _kg(m.never),
                    "stock_widths_mm": sorted(m.stock),
                    "widths": table,
                    "skipped": len(m.widths) - len(table),
                    "best": sorted(table, key=lambda r: (r["loss_pct"], r["width_mm"]))[:5],
                }
            )
    return out


def _materials(comp: Compiled, step_mm: float, limit: int) -> list[_Material]:
    """The one with the most metal on order comes first."""
    s, top = comp.settings, comp.settings.max_coil_width_mm
    groups: dict[tuple[str, float], list[OrderRow]] = defaultdict(list)
    for row in [*comp.orders, *comp.unserved]:
        if row.kind == "order":
            groups[(same_name(row.grade), round(row.thickness_mm, 3))].append(row)
    out = []
    for (grade, thickness), rows in sorted(groups.items(), key=lambda kv: -_kg(kv[1])):
        band = band_for(s, thickness)
        if band is None:
            continue
        edge = band.edge_trim_mm
        fits = [o for o in rows if o.width_mm >= band.min_strip_mm - 1e-9 and o.width_mm + 2 * edge <= top + 1e-9]
        if not fits:
            continue
        stock = {c.width_mm for c in comp.stock if _serves(s, c.grade, grade) and abs(c.thickness_mm - thickness) <= _slack(s)}
        least = max(o.width_mm for o in fits) + 2 * edge
        step = step_mm * max(1, -(-(int((top - least) // step_mm) + 1) // limit))
        first = -(-least // step) * step
        widths = {round(first + k * step, 3) for k in range(max(0, int((top - first) // step) + 1))} or {round(least, 3)}
        widths |= {w for w in stock if w >= least}
        never = [o for o in rows if o not in fits]
        out.append(_Material(fits[0].grade, thickness, fits, never, edge, band.max_cuts - 1, stock, sorted(widths)))
    return out


_W: dict[str, Any] = {}


def _init(s: Settings, materials: list[_Material], end: float) -> None:
    _W.update(settings=s, materials=materials, end=end, orders={}, good=defaultdict(dict))


def _try(k: int, i: int) -> float | None:
    if time.monotonic() > _W["end"]:
        return None
    s, m = _W["settings"], _W["materials"][k]
    if k not in _W["orders"]:
        _W["orders"][k] = _orders(s, m.orders)
    good: dict[int, list[Strips]] = _W["good"][k]  # what served one width serves its neighbours well
    near = good[min(good, key=lambda j: abs(j - i))] if good else []
    loss, used = _loss(s, _W["orders"][k], nm(m.widths[i]), nm(m.edge_mm), m.max_strips, near, _W["end"] + 20)
    if loss is not None:
        good[i] = used
    return loss


def _kg(rows: list[OrderRow]) -> float:
    return round(sum(o.weight_kg for o in rows), 3)


def _slack(s: Settings) -> float:
    return s.thickness_tolerance_mm + 1e-9


def _serves(s: Settings, coil: str, grade: str) -> bool:
    name = same_name(coil)
    return name == grade or any(same_name(x.order_grade) == grade and same_name(x.coil_grade) == name for x in s.substitutions)


def _orders(s: Settings, rows: list[OrderRow]) -> tuple[Order, ...]:
    """Orders of one width are one order here: their strips come from the same patterns."""
    least: dict[int, int] = defaultdict(int)
    most: dict[int, int] = defaultdict(int)
    metal: Counter[float] = Counter()
    for o in rows:
        metal[o.width_mm] += o.weight_kg
    exact = {w for w, _ in metal.most_common(EXACT)} | {max(metal)}  # the widest decides which coils are wide enough
    for o in rows:
        under, over = tolerance(s, o)
        w = nm(o.width_mm if o.width_mm in exact else min(exact, key=lambda x: (abs(x - o.width_mm), x)))
        least[w] += max(1, round(grams(o.weight_kg) * (100 - under) / 100))
        most[w] += max(1, round(grams(o.weight_kg) * (100 + over) / 100))
    return tuple(Order(str(w), w, least[w], least[w], most[w], ((0, 0), (most[w], 0))) for w in sorted(least))


def _loss(
    s: Settings, orders: tuple[Order, ...], width_nm: int, edge_nm: int, max_strips: int, good: list[Strips], stop: float
) -> tuple[float | None, list[Strips]]:
    """Least share of metal value lost when the orders are cut from unlimited metal of this width; None if some do not fit
    or if it is not known by the time `stop`. Starts from the strips in `good` and returns those that it used."""
    coil = Coil(
        id="new",
        tooling="",
        width_nm=width_nm,
        weight_g=10**12,
        edge_nm=edge_nm,
        max_strips=max_strips,
        cost_rate=UNIT,
        scrap_rate=round(UNIT * s.scrap_value_pct / 100),
        remnant_rate=round(UNIT * s.remnant_value_pct / 100),
        max_edge_nm=None if s.max_edge_mm is None else max(edge_nm, nm(s.max_edge_mm)),
    )
    cap, wide = coil.cap, np.array([o.width_nm for o in orders], np.int64)
    if wide.max() > cap:
        return None, good
    rules = Rules(min_remnant_nm=nm(s.remnant_min_mm) if s.keep_remnants else None, max_runs_per_coil=2)
    inst = Instance(coils=(coil,), orders=orders, eligible=(tuple(range(len(orders))),), rules=rules)
    pricer = Pricer(inst, 1)
    keep_from = pricer.klasses[pricer.full[0].klass].keep_from
    h = _new_highs()
    h.setOptionValue("simplex_strategy", 4)  # primal: new patterns keep the last solution feasible
    none_i, none_f = np.array([], np.int32), np.array([])
    for o in orders:
        h.addRow(o.min_g / 1000, o.max_g / 1000, 0, none_i, none_f)
    scrap, leftover = coil.trim_loss / UNIT, coil.remnant_loss / UNIT
    seen: set[Pattern] = set()
    patterns: list[Pattern] = []  # one per column

    def add(p: Pattern | None) -> bool:
        if not p or p in seen:
            return False
        seen.add(p)
        patterns.append(p)
        strips, remnant = p
        idx, n = np.array([o for o, _ in strips], np.int32), np.array([n for _, n in strips])
        cost = ((width_nm - int(n @ wide[idx]) - remnant) * scrap + remnant * leftover) / width_nm
        h.addCol(cost, 0.0, INF, len(idx), idx, n * wide[idx] / width_nm)
        return True

    for o, w in enumerate(wide.tolist()):
        add(pricer.finish(0, ((o, min(max_strips, cap // w)),)) or pricer.finish(0, ((o, 1),)))
    for strips in good:
        add(pricer.finish(0, strips))
    # no pattern loses less than the two edges, and with many orders this is reached long before the prices settle
    least = 2 * edge_nm * scrap / width_nm
    # a fine width grid is slow, so it is only asked when a rough one has nothing new
    fine = inst.grid[0]
    rough = max(fine, -(-cap // CELLS))
    while True:
        h.run()
        if h.getModelStatus() != highspy.HighsModelStatus.kOptimal:
            return None, good
        x = np.array(h.getSolution().col_value)
        share = h.getInfo().objective_function_value / float(x.sum())
        if share <= least + PRECISION:
            break
        gain = wide / width_nm * (scrap + np.array(h.getSolution().row_dual))
        new = 0
        # Strips are taken as a little wider than they are when the grid is too coarse for them, so that they fit for sure. If
        # that leads to nothing new, they count as a little narrower: a set that fills the coil exactly may still be missing.
        for step, down in dict.fromkeys([(rough, False), (fine, False), (fine, bool((wide % fine).any()))]):
            if time.monotonic() > stop:
                return None, good
            m = cap // step
            units = wide // step if down else -(-wide // step)
            use = np.flatnonzero((gain > 0) & (units <= m))
            left = cap - step * np.arange(m + 1)
            bonus = np.where(left >= keep_from, left * (scrap - leftover) / width_nm, 0.0) if keep_from else np.zeros(m + 1)
            full = 0 if coil.max_edge_nm is None else max(0, -(-(width_nm - 2 * coil.max_edge_nm) // step) - down * max_strips)
            value, sets = best_with_each(units[use], gain[use], m, bonus, max_strips, full)
            often: Counter[int] = Counter()  # patterns of this round per order: a few that differ help more than many alike
            for j in np.argsort(-value).tolist():
                if value[j] <= scrap + PRECISION / 2:
                    break
                strips = Counter(use[i] for i in sets[j].tolist() if i >= 0)
                if sum(often[o] for o in strips) < ALIKE * len(strips) and add(
                    pricer.finish(0, tuple(sorted((int(o), n) for o, n in strips.items())))
                ):
                    often.update(strips.keys())
                    new += 1
            if new:
                break
        if not new:
            break
    return share, [p[0] for p, kg in zip(patterns, x, strict=False) if kg > 1e-6]
