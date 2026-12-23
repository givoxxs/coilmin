"""Exact feasibility check and cost of a plan. Integer arithmetic only; mirrors sections 3 and 4 of the spec."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from .model import Instance, Order, Run


def ceil_div(a: int, b: int) -> int:
    return -(-a // b)


@dataclass(slots=True)
class Problem:
    code: str
    where: str
    message: str


@dataclass(slots=True)
class Evaluation:
    problems: list[Problem]
    run_metal: list[int]
    trim_cost: int
    remnant_cost: int
    fill_cost: int
    rest_cost: int
    order_cost: list[int]
    handling_cost: int
    setups: int
    setup_cost: int
    delivered_lo: list[int]
    delivered_hi: list[int]
    short_g: list[int]
    metal: int = 0
    total: int = 0
    setup_keys: list[tuple] = field(default_factory=list)

    @property
    def feasible(self) -> bool:
        return not self.problems


def curve_cost(order: Order, lo: int, hi: int) -> int:
    hi = min(hi, order.max_g)
    lo = min(lo, hi)
    best = max(_curve_at(order.curve, lo), _curve_at(order.curve, hi))
    for g, c in order.curve:
        if lo < g < hi:
            best = max(best, c)
    return best


def _curve_at(curve: Sequence[tuple[int, int]], d: int) -> int:
    for (g0, c0), (g1, c1) in zip(curve, curve[1:], strict=False):
        if d <= g1:
            return c0 + ceil_div((c1 - c0) * (d - g0), g1 - g0)
    return curve[-1][1]


def setup_key(inst: Instance, run: Run) -> tuple:
    widths: Counter[int] = Counter()
    for o, n in run.strips:
        widths[inst.orders[o].width_nm] += n
    return (inst.coils[run.coil].tooling, tuple(sorted(widths.items())), run.remnant_nm)


def in_cutting_order(inst: Instance, runs: Sequence[Run]) -> list[Run]:
    """By material and coil, with all runs that share their knives behind each other: a plan pays for these knives once."""
    order = sorted(runs, key=lambda r: (inst.coils[r.coil].tooling, r.coil, r.strips))
    first: dict[tuple, int] = {}
    for k, r in enumerate(order):
        first.setdefault(setup_key(inst, r), k)
    return sorted(order, key=lambda r: first[setup_key(inst, r)])


def is_uncut(inst: Instance, run: Run) -> bool:
    return (
        run.remnant_nm == 0
        and len(run.strips) == 1
        and run.strips[0][1] == 1
        and inst.orders[run.strips[0][0]].width_nm == inst.coils[run.coil].width_nm
    )


def segment_range(
    inst: Instance, coil: int, strips: Iterable[tuple[int, int]], consumed: int, remnant_nm: int
) -> tuple[int, int]:
    """Allowed number of equal cross-cut segments (lo, hi) for this run; lo > hi means impossible."""
    w = inst.coils[coil].width_nm
    lo, hi = 1, 10_000
    for o, _ in strips:
        od = inst.orders[o]
        if od.max_strip_g is not None:
            lo = max(lo, ceil_div(consumed * od.width_nm, w * od.max_strip_g))
        if od.min_strip_g is not None:
            hi = min(hi, consumed * od.width_nm // (w * od.min_strip_g))
    if remnant_nm and inst.rules.min_remnant_g:
        hi = min(hi, consumed * remnant_nm // (w * inst.rules.min_remnant_g))
    return lo, hi


def evaluate(inst: Instance, runs: Sequence[Run]) -> Evaluation:
    rules = inst.rules
    problems: list[Problem] = []

    def bad(code: str, where: str, msg: str) -> None:
        problems.append(Problem(code, where, msg))

    no = len(inst.orders)
    lo, hi = [0] * no, [0] * no
    run_metal: list[int] = []
    trim_cost = remnant_cost = fill_cost = handling = 0
    keys: list[tuple] = []
    by_coil: dict[int, list[Run]] = defaultdict(list)

    for k, r in enumerate(runs):
        where = f"run {k + 1}"
        if not 0 <= r.coil < len(inst.coils):
            bad("R1", where, "unknown coil")
            continue
        c = inst.coils[r.coil]
        where = f"run {k + 1}, coil {c.id}"
        by_coil[r.coil].append(r)
        idx = [o for o, _ in r.strips]
        if not idx or r.consumed_g < 1 or r.segments < 1 or any(n < 1 for _, n in r.strips) or idx != sorted(set(idx)):
            bad("R1", where, "the run is empty or malformed")
            continue
        allowed = set(inst.eligible[r.coil])
        for o in idx:
            if o not in allowed:
                bad("R2", where, f"order {inst.orders[o].id} is not allowed on this coil")
        used = sum(n * inst.orders[o].width_nm for o, n in r.strips)
        trim = c.width_nm - used - r.remnant_nm
        uncut = is_uncut(inst, r)
        if trim < 2 * c.edge_nm and not uncut:
            bad("R3", where, f"strips are too wide for the coil by {2 * c.edge_nm - trim} nm")
        scrap_strip = c.max_edge_nm is not None and trim > 2 * c.max_edge_nm
        slots = sum(n for _, n in r.strips) + (r.remnant_nm > 0) + scrap_strip
        if slots > c.max_strips:
            bad("R4", where, f"{slots} strips, the line allows {c.max_strips}")
        if r.remnant_nm:
            if rules.min_remnant_nm is None or r.remnant_nm < rules.min_remnant_nm:
                bad("R5", where, "side remnant is too narrow to keep")
            elif r.consumed_g * r.remnant_nm < rules.min_remnant_g * c.width_nm * r.segments:
                bad("R5", where, "side remnant is too light to keep")
        for o, n in r.strips:
            od = inst.orders[o]
            num = r.consumed_g * n * od.width_nm
            lo[o] += num // c.width_nm
            hi[o] += ceil_div(num, c.width_nm)
            one = r.consumed_g * od.width_nm
            den = c.width_nm * r.segments
            if od.max_strip_g is not None and one > od.max_strip_g * den:
                bad("R9", where, f"strip coils for order {od.id} are heavier than allowed")
            if od.min_strip_g is not None and one < od.min_strip_g * den:
                bad("R9", where, f"strip coils for order {od.id} are lighter than allowed")
        fill = sum(n * inst.orders[o].width_nm * inst.orders[o].fill_rate for o, n in r.strips)
        loss = trim * c.trim_loss + r.remnant_nm * c.remnant_loss + fill
        den = 1000 * c.width_nm
        run_metal.append(ceil_div(r.consumed_g * loss, den))
        trim_cost += ceil_div(r.consumed_g * trim * c.trim_loss, den)
        remnant_cost += ceil_div(r.consumed_g * r.remnant_nm * c.remnant_loss, den)
        fill_cost += ceil_div(r.consumed_g * fill, den)
        handling += c.handling_cost
        keys.append(setup_key(inst, r))

    rest_cost = 0
    for ci, rs in by_coil.items():
        c = inst.coils[ci]
        if len(rs) > rules.max_runs_per_coil:
            bad("R6", f"coil {c.id}", f"{len(rs)} runs, {rules.max_runs_per_coil} allowed")
        rest = c.weight_g - sum(r.consumed_g for r in rs)
        if rest < 0:
            bad("R6", f"coil {c.id}", "more metal used than the coil holds")
        elif rest > 0:
            if not c.allow_partial:
                bad("R7", f"coil {c.id}", "partial coils are switched off")
            elif rest < c.min_return_g:
                bad("R7", f"coil {c.id}", "the rest is too light to go back to stock")
            elif any(r.consumed_g < c.min_run_g for r in rs):
                bad("R7", f"coil {c.id}", "the run is too short")
            rest_cost += ceil_div(rest * c.return_rate, 1000)

    order_cost, short = [], []
    for o, od in enumerate(inst.orders):
        if hi[o] > od.max_g:
            bad("R8", f"order {od.id}", f"{hi[o] - od.max_g} g above the maximum")
        order_cost.append(curve_cost(od, lo[o], hi[o]))
        short.append(max(0, od.min_g - lo[o]))

    setups = len(set(keys))
    ev = Evaluation(
        problems=problems,
        run_metal=run_metal,
        trim_cost=trim_cost,
        remnant_cost=remnant_cost,
        fill_cost=fill_cost,
        rest_cost=rest_cost,
        order_cost=order_cost,
        handling_cost=handling,
        setups=setups,
        setup_cost=setups * rules.setup_cost,
        delivered_lo=lo,
        delivered_hi=hi,
        short_g=short,
        setup_keys=keys,
    )
    ev.metal = sum(run_metal) + rest_cost + sum(order_cost)
    ev.total = ev.metal + handling + ev.setup_cost
    return ev
