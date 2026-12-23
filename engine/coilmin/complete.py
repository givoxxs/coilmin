"""A complete plan within seconds, however big the batch, and quick repairs of it.

Runs are added one by one. Each is built around the open order that would cost the most if it stayed short: pick a coil and a
weight that finish it, then fill the rest of the width with other open orders. Then a few runs at a time are taken out and
built anew with a slightly different taste, which costs milliseconds. The search proper starts from this plan; it finds the
combinations that no such rule of thumb sees.
"""

from __future__ import annotations

import math
import random
import time
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from heapq import heapify, heappop, heappush

import numpy as np

from .evaluate import segment_range, setup_key
from .kernel import fill_rest
from .model import Instance, Run

CELLS = 400  # width steps when the rest of a coil is filled
OTHERS = 24  # orders considered for the rest of a coil
TRIES = 8  # coils and weights looked at per run


@dataclass(frozen=True, slots=True)
class Taste:
    """What the builder values. Different tastes give different plans, and the cheapest one stays."""

    serve: float = 0.15  # serving an order in passing, as a share of the metal's price
    finish: float = 0.7  # finishing one in passing, as a share of the effort of a run
    waste: float = 0.3  # how much of the width beside the first order stays empty, as far as one can tell beforehand
    noise: float = 0.0  # how far the choice between similar runs, and the sequence of orders, is left to chance

    @staticmethod
    def any(rng: random.Random) -> Taste:
        return Taste(rng.uniform(0.03, 0.4), rng.uniform(0.2, 1.6), rng.uniform(0.1, 0.8), rng.choice([0.0, 0.1, 0.3]))


def complete(
    inst: Instance, runs: Sequence[Run], fixed: Sequence[Run], coils: Sequence[int], orders: Sequence[int],
    seconds: float, seed: int = 0, patience: int = 400, longest: float = 0.0,
) -> list[Run]:  # fmt: skip
    """Better runs for `coils` than `runs`, next to the `fixed` ones: first serve what is still short, then improve.

    Returns the new runs on `coils` without the fixed ones. Stops early after `patience` changes in a row that did not help.
    The first plan alone may take up to `longest` seconds, should that be more."""
    began = time.monotonic()
    end = began + seconds
    rng = random.Random(seed)
    shop = _Shop(inst, runs, fixed, coils, orders, seed)
    shop.grow(Taste(), rng, max(end, began + longest))
    if not runs:  # nothing to respect yet: a few plans from scratch, orders that were left short before the others
        for _ in range(8):
            if time.monotonic() - began > 0.3 * seconds:
                break
            shop.rebuild(list(shop.runs), Taste.any(rng), rng, end)
    idle = 0
    while idle < patience and time.monotonic() < end and shop.runs:
        idle = 0 if shop.rebuild(shop.some(rng), Taste.any(rng), rng, end) else idle + 1
    return list(shop.runs.values())


class _Shop:
    """The open orders and free coils of one independent group, and the plan so far."""

    def __init__(
        self, inst: Instance, runs: Sequence[Run], fixed: Sequence[Run], coils: Sequence[int], orders: Sequence[int], seed: int
    ) -> None:
        self.inst = inst
        busy = {r.coil for r in fixed}
        self.coils = [c for c in coils if c not in busy and not inst.coils[c].locked and inst.eligible[c]]
        self.at = {c: k for k, c in enumerate(self.coils)}
        cs = [inst.coils[c] for c in self.coils]
        self.width = np.array([c.width_nm for c in cs], float)
        self.cap = np.array([c.cap for c in cs], float)
        self.weight = np.array([c.weight_g for c in cs], float)
        self.strips = np.array([c.max_strips for c in cs], int)
        self.loss = np.array([c.trim_loss for c in cs], float) / 1000  # per gram, like all rates here
        self.back = np.array([c.return_rate for c in cs], float) / 1000
        self.effort = np.array([c.handling_cost + inst.rules.setup_cost for c in cs], float)
        self.low = np.array([max(1, c.min_run_g) for c in cs], float)
        self.high = np.array([c.weight_g - c.rest_g if c.allow_partial else 0 for c in cs], float)
        self.free = np.ones(len(cs), bool)

        self.orders = list(orders)
        self.nr = {o: i for i, o in enumerate(self.orders)}
        os_ = [inst.orders[o] for o in self.orders]
        self.wide = np.array([o.width_nm for o in os_], float)
        self.least = np.array([o.min_g for o in os_], float)
        self.most = np.array([o.max_g for o in os_], float)
        self.fine = np.array([o.curve[0][1] / o.min_g if o.min_g else 0.0 for o in os_])  # per missing gram
        self.fill = np.array([o.fill_rate for o in os_], float) / 1000
        self.heavy = np.array([o.max_strip_g or math.inf for o in os_], float)
        self.light = np.array([o.min_strip_g or 0 for o in os_], float)
        self.got = np.zeros(len(os_))
        self.push = np.ones(len(os_))  # raised for orders that were left short, so that they come first next time

        # which coils may serve an order and the reverse; most coils of a group allow the same orders
        kinds: dict[tuple[int, ...], list[int]] = {}
        for k, c in enumerate(self.coils):
            kinds.setdefault(inst.eligible[c], []).append(k)
        self.may: list[np.ndarray] = [np.zeros(0, int)] * len(self.coils)
        by_kinds: list[list[int]] = [[] for _ in os_]
        members = [np.array(ks, int) for ks in kinds.values()]
        for j, key in enumerate(kinds):
            mine = np.array([self.nr[o] for o in key if o in self.nr], int)
            for k in kinds[key]:
                self.may[k] = mine
            for i in mine:
                by_kinds[i].append(j)
        joined: dict[tuple[int, ...], np.ndarray] = {(): np.zeros(0, int)}
        for js in map(tuple, by_kinds):
            if js not in joined:
                joined[js] = np.concatenate([members[j] for j in js])
        self.reach = [joined[tuple(js)] for js in by_kinds]

        self.shake = np.random.default_rng(seed)
        self.taste = Taste()
        self.pace = 0.0  # seconds per run looked at
        self.setups: Counter[tuple] = Counter()
        self.runs: dict[int, Run] = {}  # by coil
        self.price: dict[int, float] = {}
        for r in fixed:
            self._count(r, 1)
        for r in runs:
            if r.coil in self.at and r.coil not in self.runs:
                self.take(r)

    # -- the plan -----------------------------------------------------------------------------------------------

    def _count(self, r: Run, sign: int) -> None:
        w = self.inst.coils[r.coil].width_nm
        for o, n in r.strips:
            i = self.nr.get(o)
            if i is not None:
                self.got[i] += sign * -(-r.consumed_g * n * self.inst.orders[o].width_nm // w)
        self.setups[setup_key(self.inst, r)] += sign

    def take(self, r: Run) -> None:
        self._count(r, 1)
        self.runs[r.coil] = r
        self.price[r.coil] = self.cost_of(r)
        self.free[self.at[r.coil]] = False

    def drop(self, r: Run) -> None:
        self._count(r, -1)
        del self.runs[r.coil], self.price[r.coil]
        self.free[self.at[r.coil]] = True

    def missing(self) -> np.ndarray:
        return np.maximum(0.0, self.least - self.got) * self.fine

    def total(self) -> float:
        setups = sum(1 for n in self.setups.values() if n > 0)
        return sum(self.price.values()) + setups * self.inst.rules.setup_cost + float(self.missing().sum())

    def cost_of(self, r: Run) -> float:
        """Metal, handling and return of this run, without its setup."""
        c = self.inst.coils[r.coil]
        used = sum(n * self.inst.orders[o].width_nm for o, n in r.strips)
        fill = sum(n * self.inst.orders[o].width_nm * self.inst.orders[o].fill_rate for o, n in r.strips)
        lost = (c.width_nm - used - r.remnant_nm) * c.trim_loss + r.remnant_nm * c.remnant_loss + fill
        return r.consumed_g * lost / c.width_nm / 1000 + c.handling_cost + (c.weight_g - r.consumed_g) * c.return_rate / 1000

    # -- changes ------------------------------------------------------------------------------------------------

    def some(self, rng: random.Random) -> list[int]:
        """Coils whose runs are worth another try: a costly one, or one near a short order, and others with similar orders."""
        coils = list(self.runs)
        size = min(len(coils), rng.choice([1, 2, 3, 4, 6, 9, 14]))
        missing = self.missing()
        if missing.any() and rng.random() < 0.6:
            i = rng.choices(range(len(missing)), missing)[0]
            near = [c for c in coils if i in self.may[self.at[c]]] or coils
            first = rng.choice(near)
        else:
            first = rng.choices(coils, [self.price[c] + 1 for c in coils])[0]
        wants = {o for o, _ in self.runs[first].strips}
        width = self.inst.coils[first].width_nm

        def far(c: int) -> float:
            r = self.runs[c]
            return rng.random() - 0.5 * any(o in wants for o, _ in r.strips) - 0.2 * (self.inst.coils[c].width_nm == width)

        others = [c for c in coils if c != first]
        if len(others) > 200:
            others = rng.sample(others, 200)
        return [first, *sorted(others, key=far)[: size - 1]]

    def rebuild(self, coils: Iterable[int], taste: Taste, rng: random.Random, end: float) -> bool:
        """Take these runs out and serve what is open again. Goes back unless that is cheaper."""
        cost = self.total()
        old = [self.runs[c] for c in coils]
        for r in old:
            self.drop(r)
        kept = set(self.runs)
        self.grow(taste, rng, end)
        if self.total() < cost - 1:
            return True
        self.push[self.got < self.least] *= 1.5
        for r in [r for c, r in self.runs.items() if c not in kept]:
            self.drop(r)
        for r in old:
            self.take(r)
        return False

    def grow(self, taste: Taste, rng: random.Random, end: float) -> None:
        """Add runs until no open order is worth one more."""
        self.taste = taste

        def urgency(i: int) -> float:
            return -max(0.0, self.least[i] - self.got[i]) * self.fine[i] * self.push[i] * (1 + rng.uniform(-1, 1) * taste.noise)

        queue = [(urgency(i), int(i)) for i in np.flatnonzero(self.got < self.least)]
        heapify(queue)
        while queue:
            now = time.monotonic()
            if now > end:
                break
            _, i = heappop(queue)
            if self.got[i] >= self.least[i]:
                continue
            # as much care per run as the time allows
            allowed = (end - now) / (len(queue) + 1)
            tries = int(min(TRIES, max(1, allowed / self.pace))) if self.pace else TRIES
            run, tried = self.best_run(i, tries, allowed > 0.3 * self.pace)
            if tried:
                took = (time.monotonic() - now) / tried
                self.pace = 0.9 * self.pace + 0.1 * took if self.pace else took
            if run is None:
                continue  # nothing serves it for less than leaving it short
            self.take(run)
            if self.got[i] < self.least[i]:
                heappush(queue, (urgency(i), i))

    # -- one run ------------------------------------------------------------------------------------------------

    def best_run(self, i: int, tries: int, fill: bool) -> tuple[Run | None, int]:
        """The run that serves order `i` at the lowest cost per useful gram, and how many were looked at."""
        best, found = math.inf, None
        openings = self.openings(i, tries)
        for k, n, q in openings:
            run = self.fill_up(i, k, n, q) if fill else self.finish(k, {self.orders[i]: n}, q)
            score = self.score(run) if run else math.inf
            if score < best:
                best, found = score, run
        return found, len(openings)

    def openings(self, i: int, count: int) -> list[tuple[int, int, int]]:
        """Promising (coil, strips of this order, grams to consume), judged by this order alone."""
        ks = self.reach[i]
        ks = ks[self.free[ks]]
        if not len(ks):
            return []
        w, need, room = self.wide[i], self.least[i] - self.got[i], self.most[i] - self.got[i]
        n = np.arange(1, int(min(self.strips[ks].max(), max(1, self.cap[ks].max() // w))) + 1)[:, None]
        fits = ((n * w <= self.cap[ks]) | ((n == 1) & (self.width[ks] == w))) & (n <= self.strips[ks])
        share = n * w / self.width[ks]
        whole = np.broadcast_to(self.weight[ks], share.shape)
        part = np.minimum(self.high[ks], room / share)
        # strip coils that would be too light in this many lengths and too heavy in one length less: stop at the lengths before
        lengths = np.ceil(part * w / self.width[ks] / self.heavy[i])
        few = (lengths > 1) & (part * w / self.width[ks] < self.light[i] * lengths)
        part = np.floor(np.where(few, self.heavy[i] * (lengths - 1) * self.width[ks] / w, part) if few.any() else part)
        out = []
        for q, ok in ((whole, fits & (whole * share <= room + 0.5)), (part, fits & (part >= self.low[ks]))):
            each = q * w / self.width[ks]
            ok = ok & (each >= self.light[i] * np.maximum(1, np.ceil(each / self.heavy[i])))
            made = q * share
            # other orders will use most of the free width, but never all of it
            cost = self.effort[ks] * (1 + 0.5 * (made < need)) + (whole - q) * self.back[ks]
            cost = cost + self.taste.waste * q * (1 - share) * self.loss[ks]
            value = np.where(ok, cost / np.maximum(np.minimum(made, need), 1), math.inf)
            if self.taste.noise:
                value = value * self.shake.uniform(1 - self.taste.noise, 1 + self.taste.noise, value.shape)
            flat = value.ravel()
            top = np.argpartition(flat, count)[:count] if len(flat) > count else np.arange(len(flat))
            top = np.union1d(top, value.argmin(axis=1) + np.arange(len(value)) * len(ks))
            out += [
                (float(flat[t]), int(ks[t % len(ks)]), int(t // len(ks)) + 1, int(q.flat[t])) for t in top if flat[t] < math.inf
            ]
        out.sort()
        # the best coil for every number of strips goes first: many equal coils must not crowd out the other numbers
        ahead: dict[int, tuple] = {}
        for x in out:
            ahead.setdefault(x[2], x)
        return [x[1:] for x in [*ahead.values(), *(x for x in out if ahead[x[2]] is not x)][:count]]

    def fill_up(self, i: int, k: int, n: int, q: int) -> Run | None:
        c, o = self.inst.coils[self.coils[k]], self.orders[i]
        left = int(c.cap - n * self.wide[i])
        slots = c.max_strips - n
        alone = {o: n}
        if left <= 0 or slots <= 0:
            return self.finish(k, alone, q)
        cuts, _ = segment_range(self.inst, self.coils[k], ((o, n),), q, 0)
        near, counts = fill_rest(
            self.may[k], i, self.wide, self.least - self.got, self.most - self.got, self.loss[k] - self.fill,
            self.heavy, self.light, q / c.width_nm, cuts, left, slots,
            self.taste.serve * c.cost_rate / 1000, self.taste.finish * self.effort[k], CELLS, OTHERS,
        )  # fmt: skip
        more = {self.orders[j]: int(m) for j, m in zip(near, counts, strict=True) if m}
        return (self.finish(k, alone | more, q) if more else None) or self.finish(k, alone, q)

    def finish(self, k: int, counts: dict[int, int], q: int) -> Run | None:
        """The run with its leftover kept or scrapped, or None when the line cannot do it."""
        inst, coil = self.inst, self.coils[k]
        c = inst.coils[coil]
        for o, m in counts.items():
            i = self.nr[o]
            if self.got[i] - (-q * m * inst.orders[o].width_nm // c.width_nm) > self.most[i]:
                return None
        strips = tuple(sorted(counts.items()))
        used = sum(n * inst.orders[o].width_nm for o, n in strips)
        n = sum(counts.values())
        keep = 0
        if n > 1 or used != c.width_nm:
            left = c.cap - used
            if left < 0:
                return None
            lim = inst.rules.min_remnant_nm
            if lim is not None and left >= lim and n < c.max_strips and c.remnant_rate > c.scrap_rate:
                keep = left if q * left >= inst.rules.min_remnant_g * c.width_nm else 0
            if not keep and c.max_edge_nm is not None and c.width_nm - used > 2 * c.max_edge_nm and n >= c.max_strips:
                return None
        for remnant in dict.fromkeys((keep, 0)):
            lo, hi = segment_range(inst, coil, strips, q, remnant)
            if lo > hi:
                continue
            if q < c.weight_g and not self.low[k] <= q <= self.high[k]:
                continue
            if remnant == 0 and c.max_edge_nm is not None and c.width_nm - used > 2 * c.max_edge_nm and n >= c.max_strips:
                continue
            return Run(coil, q, strips, remnant, lo)
        return None

    def score(self, r: Run) -> float:
        """What the run costs beyond the use it has, per gram that an order needs; infinite when it is not worth it."""
        c = self.inst.coils[r.coil]
        useful = saved = 0.0
        closed = opened = 0
        for o, n in r.strips:
            i = self.nr[o]
            need = self.least[i] - self.got[i]
            if need > 0:
                made = r.consumed_g * n * self.wide[i] / c.width_nm
                useful += min(made, need)
                saved += min(made, need) * self.fine[i]
                closed += made >= need
                opened += made < need
        cost = self.cost_of(r)
        if self.setups[setup_key(self.inst, r)] <= 0:
            cost += self.inst.rules.setup_cost
        if useful <= 0 or cost >= saved:
            return math.inf
        return (cost + (0.5 * opened - closed) * self.taste.finish * self.effort[self.at[r.coil]]) / useful
