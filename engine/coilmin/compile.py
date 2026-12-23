"""Turn shop data and rules into the exact integer instance the planner and the checkers work on."""

from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from functools import cache, lru_cache

import numpy as np

from .domain import Band, CoilRow, Constraints, OrderRow, RunRow, Settings
from .evaluate import segment_range
from .model import Coil, Instance, Order, Rules, Run

PRIORITY = {"must": 10.0, "normal": 1.0, "low": 0.2}


@dataclass(slots=True)
class Issue:
    """Something the planner should know about the data. The screen translates `code` with `params`; `message` is English."""

    level: str  # "error": this coil or order cannot be planned; "warning": it can, but look at it; "info"
    scope: str  # "coil" or "order"
    id: str
    code: str
    message: str
    params: dict[str, str | float | int] = field(default_factory=dict)


@dataclass
class Compiled:
    instance: Instance
    settings: Settings
    coils: list[CoilRow]  # same positions as instance.coils
    orders: list[OrderRow]  # same positions as instance.orders
    usable_kg: list[float]  # coil weight without head and tail
    issues: list[Issue]
    coil_at: dict[str, int]
    order_at: dict[str, int]
    head_tail: list[int]  # money units lost with head and tail in every run; part of the coil's handling cost
    stock: list[CoilRow]  # every coil the line can run, also those that no order matches
    unserved: list[OrderRow]  # orders that no coil can serve
    aside: list[tuple[str, str]]  # scope and id of the rows that the planner set aside
    forbidden: int  # pairs of these coils and orders that must not meet


@dataclass(slots=True)
class _Ready:
    """A coil the line can run, with what the matching needs worked out once."""

    row: CoilRow
    band: Band
    edge: float
    kg: float  # without head and tail
    thickness: float
    width_nm: int
    cap_nm: int  # between the edges
    finish: str
    kg_per_mm: float


class _Pool:
    """Coils of matching grades as columns, so that thousands of orders can be matched with thousands of coils."""

    def __init__(self, at: Sequence[int], usable: Sequence[_Ready]):
        rows = [usable[i] for i in at]
        self.at = np.array(at, np.int64)
        self.ids = [u.row.id for u in rows]
        self.thickness = np.array([u.thickness for u in rows])
        self.least = np.array([u.band.min_strip_mm for u in rows])
        self.width_nm = np.array([u.width_nm for u in rows], np.int64)
        self.cap_nm = np.array([u.cap_nm for u in rows], np.int64)
        self.between = np.array([u.row.width_mm - 2 * u.edge for u in rows])
        self.finish = np.array([u.finish for u in rows], object)
        self.kg_per_mm = np.array([u.kg_per_mm for u in rows])


def nm(mm: float) -> int:
    return round(mm * 1_000_000)


def grams(kg: float) -> int:
    return round(kg * 1000)


@lru_cache(maxsize=4096)
def same_name(s: str) -> str:
    return re.sub(r"[\s_\-./]+", "", s).casefold()


def band_for(settings: Settings, thickness_mm: float) -> Band | None:
    for b in settings.bands:
        if b.max_thickness_mm is None or thickness_mm <= b.max_thickness_mm + 1e-9:
            return b
    return None


def head_tail_kg(settings: Settings, c: CoilRow) -> float:
    return settings.head_tail_m * c.width_mm * c.thickness_mm * settings.density_g_cm3 / 1000


def money_scale(prices: Iterable[float]) -> int:
    """Units per currency unit so that a metal price is a number of about seven digits in any currency."""
    top = max(prices)
    return 10 ** max(0, min(9, 6 - math.floor(math.log10(top)))) if top > 0 else 1_000_000


def tolerance(settings: Settings, o: OrderRow) -> tuple[float, float]:
    small = o.weight_kg < settings.small_order_kg
    under = o.under_pct if o.under_pct is not None else settings.small_under_pct if small else settings.under_pct
    over = o.over_pct if o.over_pct is not None else settings.small_over_pct if small else settings.over_pct
    return under, over


def compile_instance(
    settings: Settings,
    coils: Sequence[CoilRow],
    orders: Sequence[OrderRow],
    constraints: Constraints | None = None,
    title: str = "",
) -> Compiled:
    """Coils and orders that can never meet are left out of the instance and explained in `issues`."""
    constraints = constraints or Constraints()
    _unique("coil", [c.id for c in coils])
    _unique("order", [o.id for o in orders])
    s = settings
    issues: list[Issue] = []
    skip_c, skip_o = set(constraints.skip_coils), set(constraints.skip_orders)
    forbidden: dict[str, set[str]] = defaultdict(set)  # coils by order
    for f in constraints.forbidden:
        forbidden[f.order].add(f.coil)
    upc = money_scale([s.price_per_kg, *(c.price_per_kg for c in coils if c.price_per_kg)])
    # a very high weight of shortages can make sums too large for the numbers of a certificate
    owed = sum(PRIORITY[o.priority] * o.weight_kg for o in orders if o.kind == "order") * s.shortage_factor
    dearest = max([s.price_per_kg, *(c.price_per_kg for c in coils if c.price_per_kg)])
    while upc > 1 and (owed + sum(c.weight_kg for c in coils)) * dearest * upc > 2**52:
        upc //= 10
    minute = s.line_cost_per_hour / 60 * upc

    usable: list[_Ready] = []
    away: list[_Ready] = []  # coils set aside, only to explain why an order has none
    for c in coils:
        if c.id in skip_c:
            ready = _ready(s, c)
            away += [ready] if isinstance(ready, _Ready) else []
            continue
        ready = _ready(s, c)
        if isinstance(ready, Issue):
            issues.append(ready)
        else:
            usable.append(ready)

    grades = {(same_name(x.order_grade), same_name(x.coil_grade)) for x in s.substitutions}
    by_grade: dict[str, list[int]] = defaultdict(list)
    everything = [*usable, *away]
    for i, u in enumerate(everything):
        by_grade[same_name(u.row.grade)].append(i)
    for name in by_grade:
        grades.add((name, name))

    @cache
    def pool(grade: str, stop: int) -> _Pool:
        """Coils an order of this grade may use, among the first `stop` of `everything`."""
        return _Pool(sorted(i for name, idx in by_grade.items() if (grade, name) in grades for i in idx if i < stop), everything)

    partners: list[tuple[OrderRow, np.ndarray]] = []
    unserved = []
    for o in orders:
        if o.id in skip_o:
            continue
        g = same_name(o.grade)
        found, issue = _match(s, o, pool(g, len(usable)), forbidden.get(o.id))
        if issue and away and not _match(s, o, pool(g, len(everything)), forbidden.get(o.id))[1]:
            issue = Issue("error", "order", o.id, "order_coils_aside", "every coil that would match was set aside")
        if issue:
            issues.append(issue)
            unserved.append(o)
        else:
            partners.append((o, found))

    match = np.zeros((len(usable), len(partners)), bool)
    for k, (_, found) in enumerate(partners):
        match[found, k] = True
    used = np.flatnonzero(match.any(axis=1)).tolist()
    # coils of one grade mostly allow the same orders: keep one copy
    shared: dict[bytes, tuple[int, ...]] = {}
    eligible = []
    for i in used:
        key = match[i].tobytes()
        if key not in shared:
            shared[key] = tuple(np.flatnonzero(match[i]).tolist())
        eligible.append(shared[key])
    prices = np.array([u.row.price_per_kg or s.price_per_kg for u in usable])
    weights = np.array([u.kg for u in usable])
    out_orders = []
    for o, idx in partners:
        price = float(prices[idx].mean())
        out_orders.append(_order(s, o, price * upc))
        under, _ = tolerance(s, o)
        have = float(weights[idx].sum())
        need = o.weight_kg * (1 - under / 100)
        if o.kind == "order" and have < need:
            text = f"all matching coils together hold {have:.0f} kg, the order needs at least {need:.0f} kg"
            issues.append(
                Issue("warning", "order", o.id, "order_short_metal", text, {"have_kg": round(have, 1), "need_kg": round(need, 1)})
            )

    out_coils, head_tail = [], []
    spelling: dict[str, str] = {}  # one grade is one set of knives, however it is written
    for i in used:
        c, band, edge, kg = usable[i].row, usable[i].band, usable[i].edge, usable[i].kg
        price = (c.price_per_kg or s.price_per_kg) * upc
        head_tail.append(round((c.weight_kg - kg) * price * (1 - s.scrap_value_pct / 100)))
        out_coils.append(
            Coil(
                id=c.id,
                tooling=f"{spelling.setdefault(same_name(c.grade), c.grade)} | {c.thickness_mm:g} mm",
                width_nm=nm(c.width_mm),
                weight_g=grams(kg),
                edge_nm=nm(edge),
                max_strips=band.max_cuts - 1,
                cost_rate=round(price),
                scrap_rate=round(price * s.scrap_value_pct / 100),
                remnant_rate=round(price * s.remnant_value_pct / 100),
                handling_cost=round(s.handling_minutes * minute) + head_tail[-1],
                return_rate=round(price * s.return_cost_pct / 100),
                max_edge_nm=None if s.max_edge_mm is None else max(nm(edge), nm(s.max_edge_mm)),
                allow_partial=s.allow_partial,
                min_run_g=grams(s.partial_min_run_kg),
                min_return_g=grams(s.partial_min_return_kg),
            )
        )
    busy = set(used)
    idle = [u.row.id for i, u in enumerate(usable) if i not in busy]
    issues += [Issue("info", "coil", c, "coil_no_order", "no open order matches this coil") for c in idle]

    inst = Instance(
        coils=tuple(out_coils),
        orders=tuple(out_orders),
        eligible=tuple(eligible),
        rules=Rules(
            min_remnant_nm=nm(s.remnant_min_mm) if s.keep_remnants else None,
            min_remnant_g=grams(s.remnant_min_kg),
            setup_cost=round(s.setup_minutes * minute),
            max_runs_per_coil=s.max_runs_per_coil,
        ),
        currency=s.currency,
        units_per_currency=upc,
        title=title,
        display={"width": s.width_unit, "weight": s.weight_unit},
    )
    ids_c, ids_o = {c.id for c in coils}, {o.id for o in orders}
    rows_c, rows_o = [usable[i].row for i in used], [o for o, _ in partners]
    return Compiled(
        instance=inst,
        settings=s,
        coils=rows_c,
        orders=rows_o,
        usable_kg=[usable[i].kg for i in used],
        issues=issues,
        coil_at={c.id: i for i, c in enumerate(rows_c)},
        order_at={o.id: i for i, o in enumerate(rows_o)},
        head_tail=head_tail,
        stock=[u.row for u in usable],
        unserved=unserved,
        aside=[("coil", c.id) for c in coils if c.id in skip_c] + [("order", o.id) for o in orders if o.id in skip_o],
        forbidden=sum(len(cs & ids_c) for o, cs in forbidden.items() if o in ids_o),
    )


def _ready(s: Settings, c: CoilRow) -> _Ready | Issue:
    def fail(code: str, message: str, **params: float) -> Issue:
        return Issue("error", "coil", c.id, code, message, params)

    band = band_for(s, c.thickness_mm)
    if band is None:
        return fail("coil_too_thick", "thicker than any thickness band of the line")
    if c.width_mm > s.max_coil_width_mm + 1e-9:
        return fail("coil_too_wide", f"wider than the line takes ({s.max_coil_width_mm:g} mm)", max_mm=s.max_coil_width_mm)
    edge = band.edge_trim_mm if c.edge_trim_mm is None else c.edge_trim_mm
    kg = c.weight_kg - head_tail_kg(s, c)
    if 2 * edge >= c.width_mm:
        return fail("coil_all_edge", "nothing is left between the two edge trims")
    if kg < 1:
        return fail("coil_all_head", "the head and tail loss uses up the whole coil")
    w = nm(c.width_mm)
    finish = same_name(c.finish) if c.finish else ""
    return _Ready(c, band, edge, kg, c.thickness_mm, w, w - 2 * nm(edge), finish, kg / c.width_mm)


def _unique(what: str, ids: list[str]) -> None:
    seen: set[str] = set()
    for i in ids:
        if i in seen:
            raise ValueError(f"{what} id {i!r} appears more than once")
        seen.add(i)


def _match(s: Settings, o: OrderRow, p: _Pool, forbidden: set[str] | None) -> tuple[np.ndarray, Issue | None]:
    """Coils that can serve the order. Filters run one after the other, so the first one that empties the list is the reason."""

    def fail(code: str, message: str, **params: str | float | int) -> tuple[np.ndarray, Issue]:
        return p.at[:0], Issue("error", "order", o.id, code, message, params)

    if not len(p.at):
        return fail("order_no_grade", f"no coil of grade {o.grade} in stock", grade=o.grade)
    away = np.abs(p.thickness - o.thickness_mm)
    ok = away <= s.thickness_tolerance_mm + 1e-9
    if not ok.any():
        near = float(p.thickness[away.argmin()])
        return fail("order_no_gauge", f"nearest thickness in stock is {near:g} mm", nearest_mm=near)
    if o.finish:
        ok &= (p.finish == "") | (p.finish == same_name(o.finish))
        if not ok.any():
            return fail("order_no_finish", f"no matching coil has finish {o.finish}", finish=o.finish)
    # a coil exactly as wide as the order needs no cut, so no limit of the line applies to it
    w = nm(o.width_mm)
    before, uncut = ok, p.width_nm == w
    ok = before & (uncut | (o.width_mm + 1e-9 >= p.least))
    if not ok.any():
        least = float(p.least[before].min())
        return fail("order_too_narrow", f"the line cuts strips from {least:g} mm at this thickness", min_mm=least)
    before = ok
    ok = before & (uncut | (w <= p.cap_nm))
    if not ok.any():
        widest = float(p.between[before].max())
        return fail(
            "order_too_wide", f"the widest matching coil gives {widest:g} mm between its edges", widest_mm=round(widest, 3)
        )
    if o.min_strip_kg:
        before, strip = ok, p.kg_per_mm * o.width_mm
        ok = before & (strip >= o.min_strip_kg)
        if not ok.any():
            best = float(strip[before].max())
            text = f"the heaviest strip coil any matching coil gives is {best:.0f} kg"
            return fail("order_strip_too_heavy", text, best_kg=round(best, 1))
    left = np.flatnonzero(ok)
    if forbidden:
        left = left[[p.ids[k] not in forbidden for k in left]]
        if not len(left):
            return fail("order_all_forbidden", "every matching coil is forbidden for this order")
    return p.at[left], None


def _order(s: Settings, o: OrderRow, price: float) -> Order:
    """`price` is money units per kg of the metal this order would use."""
    under, over = tolerance(s, o)
    target = grams(o.weight_kg)
    low = 0 if o.kind == "stock" else math.ceil(target * (100 - under) / 100)
    high = target if o.kind == "stock" else max(low, math.floor(target * (100 + over) / 100), 1)
    miss = round(s.shortage_factor * PRIORITY[o.priority] * price * low / 1000)
    curve = [(0, miss), (low, 0), (high, 0)] if low else [(0, 0), (high, 0)]
    if low == high:
        curve = [(0, miss), (high, 0)]
    return Order(
        id=o.id,
        width_nm=nm(o.width_mm),
        target_g=target,
        min_g=low,
        max_g=high,
        curve=tuple(curve),
        fill_rate=round(price * s.stock_strip_cost_pct / 100) if o.kind == "stock" else 0,
        min_strip_g=grams(o.min_strip_kg) if o.min_strip_kg else None,
        max_strip_g=grams(o.max_strip_kg) if o.max_strip_kg else None,
    )


@dataclass(slots=True)
class RunProblem:
    """A typed-in run that cannot even be expressed in this instance."""

    run: int
    code: str
    message: str
    params: dict[str, str] = field(default_factory=dict)


def to_runs(comp: Compiled, rows: Sequence[RunRow]) -> tuple[list[Run], list[RunProblem]]:
    """Runs as people describe them -> exact runs. Anything unknown is reported, not guessed."""
    inst = comp.instance
    runs: list[Run] = []
    bad: list[RunProblem] = []
    spent = _spent(comp, rows)
    for k, r in enumerate(rows):
        ci = comp.coil_at.get(r.coil)
        if ci is None:
            bad.append(RunProblem(k, "run_unknown_coil", f"coil {r.coil} is not part of this plan's data", {"coil": r.coil}))
            continue
        counts: dict[int, int] = defaultdict(int)
        for x in r.strips:
            oi = comp.order_at.get(x.order)
            if oi is None:
                bad.append(
                    RunProblem(k, "run_unknown_order", f"order {x.order} is not part of this plan's data", {"order": x.order})
                )
            else:
                counts[oi] += x.count
        if not counts:
            continue
        c = inst.coils[ci]
        strips = tuple(sorted(counts.items()))
        g = c.weight_g if r.consumed_kg is None else grams(r.consumed_kg) - spent.get(k, 0)
        left = c.cap - sum(n * inst.orders[o].width_nm for o, n in strips)
        remnant = max(0, left) if r.keep_remnant else 0
        lo, _ = segment_range(inst, ci, strips, g, remnant)
        runs.append(Run(ci, g, strips, remnant, lo))
    return runs, bad


def _spent(comp: Compiled, rows: Sequence[RunRow]) -> dict[int, int]:
    """What to take off the weights people typed in so that the runs of a used-up coil weigh as much as the coil.

    Their books know a coil only by its full weight, so head and tail are often counted as used, and every weight is
    rounded to the kilogram. The heaviest run takes the difference. Returns grams per position in `rows`.
    """
    of: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for k, r in enumerate(rows):
        if r.coil in comp.coil_at and r.consumed_kg is not None:
            of[comp.coil_at[r.coil]].append((grams(r.consumed_kg), k))
    out = {}
    for ci, used in of.items():
        over = sum(g for g, _ in used) - comp.instance.coils[ci].weight_g
        ends = grams(comp.coils[ci].weight_kg) - comp.instance.coils[ci].weight_g
        rounding = 500 * len(used)
        most, k = max(used)
        # a missing weight that the rules, or the planner on its own, would leave as a rest is a rest
        if -rounding <= over <= ends + rounding and over < most and -over < comp.instance.coils[ci].rest_g:
            out[k] = over
    return out


def to_rows(comp: Compiled, runs: Sequence[Run]) -> list[RunRow]:
    inst = comp.instance
    return [
        RunRow(
            coil=inst.coils[r.coil].id,
            strips=[{"order": inst.orders[o].id, "count": n} for o, n in r.strips],
            consumed_kg=None if r.consumed_g == inst.coils[r.coil].weight_g else r.consumed_g / 1000,
            keep_remnant=r.remnant_nm > 0,
        )
        for r in runs
    ]
