"""Best strip pattern per coil for given order prices, and the exact floor built from it (spec section 5)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np

from .evaluate import ceil_div, setup_key
from .kernel import NEG, knap, knap_count, knap_rent, top_states, top_states_count
from .model import Instance, Run

Pattern = tuple[tuple[tuple[int, int], ...], int]  # (((order, count), ...), remnant_nm)
MAX_LEVELS = 24
RENT_ROUNDS = 8
DRAFT_CELLS = 1500


@dataclass(slots=True)
class Priced:
    bound: int  # B of the spec, in units per kg and grid step; a little above it when not exact
    patterns: list[Pattern]  # best first
    exact: bool = True


@dataclass(frozen=True, slots=True)
class Klass:
    """One knapsack: which orders, how many strips of each at most. Coils and levels that agree share it."""

    coil: int  # representative
    orders: tuple[int, ...]
    caps: tuple[int, ...]
    keep_from: int | None  # narrowest leftover that may earn the remnant value
    least: int  # grid steps that must be covered when every strip place is taken


@dataclass(frozen=True, slots=True)
class Level:
    """One way to use a coil: consume at most `top` grams, with a pattern allowed for `low` grams or more."""

    low: int
    top: int
    klass: int


def partial_window(inst: Instance, coil: int) -> tuple[int, int]:
    """Grams a run may consume when it leaves a rest; low > top means never."""
    c = inst.coils[coil]
    if not c.allow_partial:
        return 1, 0
    return max(1, c.min_run_g), c.weight_g - max(1, c.min_return_g)


class _Lazy[T](dict[int, T]):
    """Values per coil, computed when first asked for."""

    def __init__(self, make: Callable[[int], T]) -> None:
        self._make = make

    def __missing__(self, coil: int) -> T:
        self[coil] = self._make(coil)
        return self[coil]

    def forget(self, coil: int) -> None:
        self.pop(coil, None)


class Pricer:
    def __init__(self, inst: Instance, threads: int = 1, levels: int = 3):
        self.inst = inst
        self.single = inst.rules.max_runs_per_coil == 1
        self.levels = levels
        self.klasses: list[Klass] = []
        self._index: dict[tuple, int] = {}
        # A big batch has millions of (coil, order) pairs, and hardly any task looks at all of them.
        self.full: _Lazy = _Lazy(self._whole)
        self.partial: _Lazy = _Lazy(self._parts)
        self._cuts: dict[int, list[int]] = {}
        self._lists: dict[tuple[int, ...], tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
        self._bonus: dict[tuple, np.ndarray] = {}
        self._pool = ThreadPoolExecutor(threads) if threads > 1 else None

    # -- structure ----------------------------------------------------------------------------------------------

    def _klass(self, coil: int, low: int, top: int) -> int:
        """The knapsack for runs that consume between `low` and `top` grams."""
        inst, c, key = self.inst, self.inst.coils[coil], self.inst.eligible[coil]
        grid = inst.grid[coil]
        m = c.cap // grid
        if key not in self._lists:
            rows = [(o, inst.orders[o].width_nm, inst.orders[o].max_g) for o in key]
            self._lists[key] = tuple(np.array(v, np.int64) for v in zip(*rows, strict=True))  # type: ignore[assignment]
        orders, width, most = self._lists[key]
        units = width // grid
        fit = np.where(units > 0, m // np.maximum(units, 1), c.max_strips)
        fit = np.minimum(c.max_strips, np.maximum(fit, width == c.width_nm))
        if self.single:
            if int(most.max()) * c.width_nm < 1 << 62 and low * int(width.max()) < 1 << 62:
                fit = np.minimum(fit, most * c.width_nm // (low * width))
            else:
                reach = [int(g) * c.width_nm // (low * int(w)) for g, w in zip(most, width, strict=True)]
                fit = np.array([min(int(f), r) for f, r in zip(fit, reach, strict=True)], np.int64)
        some = fit > 0
        orders, caps = tuple(orders[some].tolist()), tuple(fit[some].tolist())
        keep_from = inst.rules.min_remnant_nm
        if keep_from is not None:
            keep_from = max(keep_from, ceil_div(inst.rules.min_remnant_g * c.width_nm, top))
        least = 0
        if c.max_edge_nm is not None:
            spill = int((width % grid).max())
            least = max(0, ceil_div(c.width_nm - 2 * c.max_edge_nm - c.max_strips * spill, grid))
        sig = (orders, caps, c.width_nm, c.edge_nm, c.max_edge_nm, c.max_strips,
               c.cost_rate, c.scrap_rate, c.remnant_rate, grid, keep_from, least)  # fmt: skip
        k = self._index.setdefault(sig, len(self.klasses))
        if k == len(self.klasses):
            self.klasses.append(Klass(coil, orders, caps, keep_from, least))
        return k

    def _whole(self, coil: int) -> Level | None:
        if not self.inst.eligible[coil]:
            return None
        g = self.inst.coils[coil].weight_g
        return Level(g, g, self._klass(coil, g, g))

    def _parts(self, coil: int) -> list[Level]:
        low, top = partial_window(self.inst, coil)
        if not self.single or low > top or not self.inst.eligible[coil]:
            return []
        out = []
        for q in [*self.cuts(coil), top]:
            out.append(Level(low, q, self._klass(coil, low, q)))
            low = q + 1
        return out

    def cuts(self, coil: int) -> list[int]:
        """Where the consumption range of this coil is divided."""
        if coil not in self._cuts:
            low, top = partial_window(self.inst, coil)
            fine = self.single and low <= top and bool(self.inst.eligible[coil])
            ratio = (top / low) ** (1 / self.levels) if fine else 1.0
            self.set_cuts(coil, [int(low * ratio**j) for j in range(1, self.levels)] if fine else [])
        return list(self._cuts[coil])

    def set_cuts(self, coil: int, cuts: Iterable[int]) -> None:
        low, top = partial_window(self.inst, coil)
        self._cuts[coil] = sorted({q for q in cuts if low <= q < top}) if self.single else []
        self.partial.forget(coil)

    # -- pricing ------------------------------------------------------------------------------------------------

    def price(self, prices: Sequence[int], coils: Iterable[int], top: int = 2, quick: bool = False) -> dict[int, Priced]:
        """Bounds and patterns for every class these coils use. `quick` may return bounds slightly above the exact ones,
        which proves a slightly lower floor; `settle` makes them exact where it matters."""
        need = set()
        for c in coils:
            if self.full[c] is not None:
                need.add(self.full[c].klass)
                need.update(lv.klass for lv in self.partial[c])
        return self._run(sorted(need), prices, top, quick)

    def draft(self, prices: Sequence[int], coils: Iterable[int], top: int = 2) -> dict[int, Priced]:
        """Good patterns at a fraction of the effort, from strip widths rounded up to about a millimetre. No bounds."""
        need = set()
        for c in coils:
            if self.full[c] is not None:
                need.add(self.full[c].klass)
                need.update(lv.klass for lv in self.partial[c])
        return self._run(sorted(need), prices, top, True, True)

    def _draft_step(self, coil: int) -> int:
        return max(1, self.inst.coils[coil].cap // self.inst.grid[coil] // DRAFT_CELLS)

    def settle(
        self, priced: dict[int, Priced], prices: Sequence[int], coils: Iterable[int], handling: bool, top: int = 2
    ) -> None:
        """Compute exact bounds until every `coil_term` is exact: the level that decides a coil's term must be exact, the
        others only have to be no better than it, and a term of 0 needs nothing."""
        coils = [c for c in coils if self.full[c] is not None]
        while True:
            need = set()
            for c in coils:
                value, k = min((level_value(self.inst, c, lv, priced[lv.klass].bound, handling), lv.klass)
                               for lv in (self.full[c], *self.partial[c]))  # fmt: skip
                if value < 0 and not priced[k].exact:
                    need.add(k)
            if not need:
                return
            priced.update(self._run(sorted(need), prices, top, False))

    def _run(self, work: list[int], prices: Sequence[int], top: int, quick: bool, draft: bool = False) -> dict[int, Priced]:
        if self._pool and len(work) > 4:
            step = max(1, len(work) // 64)
            parts = [work[i : i + step] for i in range(0, len(work), step)]
            res = [
                r
                for part in self._pool.map(lambda p: [self._price(k, prices, top, quick, draft) for k in p], parts)
                for r in part
            ]
        else:
            res = [self._price(k, prices, top, quick, draft) for k in work]
        return dict(zip(work, res, strict=True))

    def _get_bonus(self, kl: Klass, step: int) -> np.ndarray:
        """What the leftover earns when s steps are covered; `step` is the grid of the coil or a multiple of it."""
        c, grid = self.inst.coils[kl.coil], self.inst.grid[kl.coil]
        credit = max(0, c.remnant_rate - c.scrap_rate)
        key = (c.cap, grid, step, credit, kl.keep_from)
        b = self._bonus.get(key)
        if b is None:
            m = c.cap // step
            b = np.zeros(m + 1, np.int64)
            if credit and kl.keep_from is not None:
                x = c.cap - step * np.arange(m + 1, dtype=np.int64)
                keep = x >= kl.keep_from
                if c.cap * credit < 1 << 62:
                    b[keep] = -((-x[keep] * credit) // grid)
                else:
                    b[keep] = [ceil_div(int(v) * credit, grid) for v in x[keep]]
            self._bonus[key] = b
        return b

    def _price(self, k: int, prices: Sequence[int], top: int, quick: bool, draft: bool = False) -> Priced:
        inst, kl = self.inst, self.klasses[k]
        c, grid = inst.coils[kl.coil], inst.grid[kl.coil]
        step = grid * self._draft_step(kl.coil) if draft else grid
        m = c.cap // step
        bonus = self._get_bonus(kl, step)
        least = ceil_div(kl.least * grid, step)
        bound, patterns = int(bonus[0]), []
        units, gains, mult, owner = [], [], [], []
        coarse = False
        for o, cap in zip(kl.orders, kl.caps, strict=True):
            od = inst.orders[o]
            gain = ceil_div(od.width_nm * (c.trim_loss + prices[o] - od.fill_rate), grid)
            if gain <= 0:
                continue
            if od.width_nm == c.width_nm and gain > bound:
                bound, patterns = gain, [(((o, 1),), 0)]
            u = ceil_div(od.width_nm, step) if draft else od.width_nm // grid
            if u > m:
                continue
            coarse = coarse or (not draft and od.width_nm % grid != 0)
            left, b = cap, 1
            while left > 0:
                b = min(b, left)
                if u * b <= m:
                    units.append(u * b)
                    gains.append(gain * b)
                    mult.append(b)
                    owner.append(o)
                left -= b
                b *= 2
        if not units:
            return Priced(bound, patterns)
        ua, ga, ma = (np.array(v, np.int64) for v in (units, gains, mult))
        value, found, exact = self._best(ua, ga, ma, owner, m, bonus, c.max_strips, least, top, quick)
        bound = max(bound, value)
        if coarse:  # widths rounded down prove the bound, but its strips may not fit; those from widths rounded up do
            up = np.array([ceil_div(inst.orders[o].width_nm, grid) * b for o, b in zip(owner, mult, strict=True)], np.int64)
            ok = up <= m
            _, sure, _ = self._best(
                up[ok],
                ga[ok],
                ma[ok],
                [o for o, f in zip(owner, ok, strict=True) if f],
                m,
                bonus,
                c.max_strips,
                least,
                top,
                quick,
            )
            found = [*sure, *found]
        for strips in found:
            p = self.finish(kl.coil, strips, kl.keep_from)
            if p:
                patterns.append(p)
        return Priced(bound, patterns, exact)

    @staticmethod
    def _best(
        units: np.ndarray, gain: np.ndarray, mult: np.ndarray, owner: list[int],
        m: int, bonus: np.ndarray, slots: int, least: int, top: int, quick: bool,
    ) -> tuple[int, list[tuple[tuple[int, int], ...]], bool]:  # fmt: skip
        """Optimum, the best few strip sets, and whether the optimum is exact or only an upper bound (`quick`).

        Tries the cheap table first and only counts strips if it must."""
        if len(units) == 0:
            return 0, [], True
        best, take = knap(units, gain, m)
        found: list[tuple[tuple[int, int], ...]] = []
        value = None
        many = strips = 0
        for rank, s in enumerate(top_states(best, bonus, top)):
            if s < 0:
                break
            n: dict[int, int] = defaultdict(int)
            total, at = 0, int(s)
            for j in range(len(units) - 1, -1, -1):
                if take[j, at]:
                    n[owner[j]] += int(mult[j])
                    total += int(mult[j])
                    at -= int(units[j])
            fits = total < slots or (total == slots and bonus[s] == 0 and s >= least)
            if rank == 0:
                if not fits:
                    many, strips = int(best[s] + bonus[s]), total
                    break
                value = int(best[s] + bonus[s])
            if fits and n:
                found.append(tuple(sorted(n.items())))
        if value is not None:
            return value, found, True
        if quick and strips > slots:
            bound, values, sets = knap_rent(units, gain, mult, m, bonus, slots, least, many, strips, RENT_ROUNDS)
            order = [int(r) for r in np.argsort(-values)[:top] if values[r] > NEG]
            if order and bound - values[order[0]] <= bound // 100:
                for r in order:
                    n = defaultdict(int)
                    for j in np.flatnonzero(sets[r]):
                        n[owner[j]] += int(mult[j])
                    if n:
                        found.append(tuple(sorted(n.items())))
                return int(bound), list(dict.fromkeys(found)), False
        kmax = min(slots, int(mult.sum()))
        table, take3 = knap_count(units, gain, mult, m, kmax)
        ks, ss = top_states_count(table, bonus, slots, least, top)
        found = []
        for rank, (k, s) in enumerate(zip(ks, ss, strict=True)):
            if s < 0:
                break
            k, s = int(k), int(s)
            if rank == 0:
                value = int(table[k, s]) + (int(bonus[s]) if k < slots else 0)
            n = defaultdict(int)
            for j in range(len(units) - 1, -1, -1):
                if take3[j, k, s]:
                    n[owner[j]] += int(mult[j])
                    k -= int(mult[j])
                    s -= int(units[j])
            if n:
                found.append(tuple(sorted(n.items())))
        return int(value or 0), found, True

    def finish(self, coil: int, strips: tuple[tuple[int, int], ...], keep_from: int | None = None) -> Pattern | None:
        """Decide what happens to the leftover width, or None when the line cannot run this pattern."""
        inst, c = self.inst, self.inst.coils[coil]
        used = sum(n * inst.orders[o].width_nm for o, n in strips)
        n = sum(k for _, k in strips)
        if n == 1 and used == c.width_nm:
            return strips, 0
        left = c.cap - used
        if left < 0 or n > c.max_strips:
            return None
        lim = keep_from if keep_from is not None else inst.rules.min_remnant_nm
        if lim is not None and left >= lim and n < c.max_strips and c.remnant_rate >= c.scrap_rate:
            return strips, left
        if c.max_edge_nm is not None and left + 2 * c.edge_nm > 2 * c.max_edge_nm and n >= c.max_strips:
            return None
        return strips, 0


@dataclass(slots=True)
class Floor:
    value: int
    prices: list[int]
    cuts: list[list[int]]
    final: bool = False  # more time would not raise it


def level_value(inst: Instance, coil: int, lv: Level, bound: int, handling: bool) -> int:
    c = inst.coils[coil]
    w = c.width_nm
    num = lv.top * (w * c.trim_loss - inst.grid[coil] * bound) + (c.weight_g - lv.top) * c.return_rate * w
    return (c.handling_cost if handling else 0) + num // (1000 * w)


def coil_term(inst: Instance, pricer: Pricer, coil: int, priced: dict[int, Priced], handling: bool) -> int:
    full = pricer.full[coil]
    if full is None:
        return 0
    best = min(0, level_value(inst, coil, full, priced[full.klass].bound, handling))
    for lv in pricer.partial[coil]:
        best = min(best, level_value(inst, coil, lv, priced[lv.klass].bound, handling))
    return best


def order_term(inst: Instance, prices: Sequence[int], orders: Iterable[int]) -> int:
    return sum(min(c + prices[o] * g // 1000 for g, c in inst.orders[o].curve) for o in orders)


def floor_value(
    inst: Instance, prices: Sequence[int], priced: dict[int, Priced], pricer: Pricer, kind: str, locked_runs: Sequence[Run] = (),
    coils: Iterable[int] | None = None, orders: Iterable[int] | None = None,
) -> int:  # fmt: skip
    """Exact lower bound for the given prices. `priced` must hold every class in use at exactly these prices.

    `coils` and `orders` narrow it to a part of the instance that shares nothing with the rest. The values of such parts add
    up to the value of the whole, and only that sum is cut off at zero. So this one may be negative."""
    total = kind == "total"
    by_tool: dict[str, int] = defaultdict(int)
    for i in range(len(inst.coils)) if coils is None else coils:
        c = inst.coils[i]
        if not c.locked:
            t = coil_term(inst, pricer, i, priced, total)
            if t:
                by_tool[c.tooling] += t
    fixed: dict[str, set[tuple]] = defaultdict(set)
    rest: dict[int, int] = {}
    for r in locked_runs:
        c = inst.coils[r.coil]
        used = sum(n * inst.orders[o].width_nm for o, n in r.strips)
        num = (c.width_nm - used - r.remnant_nm) * c.trim_loss + r.remnant_nm * c.remnant_loss
        num += sum(n * inst.orders[o].width_nm * (inst.orders[o].fill_rate - prices[o]) for o, n in r.strips)
        by_tool[c.tooling] += (c.handling_cost if total else 0) + r.consumed_g * num // (1000 * c.width_nm)
        fixed[c.tooling].add(setup_key(inst, r))
        rest[r.coil] = rest.get(r.coil, c.weight_g) - r.consumed_g
    for ci, g in rest.items():
        by_tool[inst.coils[ci].tooling] += ceil_div(g * inst.coils[ci].return_rate, 1000)
    value = order_term(inst, prices, range(len(inst.orders)) if orders is None else orders)
    for tool, t in by_tool.items():
        if tool in fixed:
            value += t + (inst.rules.setup_cost * len(fixed[tool]) if total else 0)
        else:
            value += min(0, t + (inst.rules.setup_cost if total else 0))
    return value


def unpriced(inst: Instance, coils: Iterable[int], kind: str) -> int:
    """What `floor_value` gives for free coils without any prices, or less, but without the work.

    It would be 0 if widths and gains were not rounded: a coarse grid lets a pattern be a few steps wider than the coil."""
    by_tool: dict[str, int] = defaultdict(int)
    exact: dict[tuple[tuple[int, ...], int], bool] = {}
    for i in coils:
        c, g = inst.coils[i], inst.grid[i]
        key = (inst.eligible[i], g)
        if key not in exact:
            exact[key] = all(inst.orders[o].width_nm % g == 0 for o in key[0])
        slack = 0 if exact[key] else c.max_strips * g
        most = max(c.trim_loss, c.remnant_rate - c.scrap_rate, 0)
        spare = c.width_nm * c.trim_loss - (c.cap + slack) * most - g * (c.max_strips + 1)
        by_tool[c.tooling] += min(0, c.weight_g * min(spare, -g * (c.max_strips + 1)) // (1000 * c.width_nm))
    start = inst.rules.setup_cost if kind == "total" else 0
    return sum(min(0, start + v) for v in by_tool.values())


def refine(inst: Instance, pricer: Pricer, coils: Iterable[int], priced: dict[int, Priced], handling: bool) -> int:
    """Split consumption levels whose best pattern is not really possible up to the top of the level.

    Such a level promises more than any run can deliver, which is what keeps the floor low. Returns the number of splits.
    """
    n = 0
    for ci in coils:
        lvs = pricer.partial[ci]
        if not lvs or len(lvs) >= MAX_LEVELS:
            continue
        full = pricer.full[ci]
        honest = min(0, level_value(inst, ci, full, priced[full.klass].bound, handling))
        cuts = pricer.cuts(ci)
        add = []
        w = inst.coils[ci].width_nm
        for lv in lvs:
            pr = priced[lv.klass]
            if not pr.patterns or level_value(inst, ci, lv, pr.bound, handling) >= honest:
                continue
            reach = min(inst.orders[o].max_g * w // (k * inst.orders[o].width_nm) for o, k in pr.patterns[0][0])
            if lv.low <= reach < lv.top:
                add.append(reach)
        if add:
            n += len(add)
            pricer.set_cuts(ci, cuts + add)
    return n
