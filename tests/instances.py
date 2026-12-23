"""Small random instances and an exhaustive list of plans, to hold the planner and the floor against the truth."""

from __future__ import annotations

import itertools
import random
from collections.abc import Iterator

from coilmin.evaluate import segment_range
from coilmin.model import Coil, Instance, Order, Rules, Run

MM = 1_000_000


def random_instance(
    rng: random.Random, coils: int = 3, orders: int = 3, partial: bool | None = None, odd: bool = False
) -> Instance:
    """`odd` uses widths without a useful common divisor, which forces the coarse grid when they are nanometre-fine."""
    no, nc = rng.randint(1, orders), rng.randint(1, coils)
    unit = 1_000_000
    widths = [rng.randint(8, 60) * 5 * MM + (rng.randint(1, 4_999_999) if odd else 0) for _ in range(no)]
    if no > 1 and rng.random() < 0.3:
        widths[1] = widths[0]
    cs = []
    for i in range(nc):
        w = rng.choice([rng.randint(20, 90) * 5 * MM, rng.choice(widths)])
        cost = rng.randint(800, 1500) * unit // 1000
        edge = rng.choice([0, 0, 2, 5]) * MM if w > 40 * MM else 0
        cs.append(
            Coil(
                id=f"C{i}", tooling=rng.choice(["a", "a", "b"]), width_nm=w, weight_g=rng.randint(500, 9000) * 1000, edge_nm=edge,
                max_strips=rng.choice([1, 2, 3, 4, 6]), cost_rate=cost, scrap_rate=int(cost * rng.uniform(0, 0.4)),
                remnant_rate=int(cost * rng.uniform(0.2, 1.0)), handling_cost=rng.choice([0, 0, 20, 90]) * unit,
                return_rate=rng.choice([0, 0, cost // 100, cost // 10]),
                max_edge_nm=rng.choice([None, None, edge + 5 * MM, edge + 20 * MM]),
                allow_partial=rng.random() < 0.7 if partial is None else partial,
                min_run_g=rng.choice([0, 300_000, 1_000_000]), min_return_g=rng.choice([0, 200_000, 1_500_000]),
            )
        )  # fmt: skip
    os_ = []
    for i, w in enumerate(widths):
        target = rng.randint(200, 9000) * 1000
        low, high = int(target * rng.choice([0, 0.8, 0.9])), int(target * rng.choice([1.0, 1.1, 1.3]))
        miss = rng.choice([1, 3, 8]) * low
        curve = [(0, miss), (low, 0), (high, 0)] if 0 < low < high else [(0, miss), (high, 0)]
        if rng.random() < 0.2 and 0 < low < high:
            curve = [(0, miss + 500 * unit), (low, 300 * unit), (high, rng.randint(0, 400) * unit)]
        one = rng.choice([None, None, rng.randint(100, 3000) * 1000])
        os_.append(
            Order(
                id=f"O{i}", width_nm=w, target_g=target, min_g=low, max_g=high, curve=tuple(curve),
                fill_rate=rng.choice([0, 0, 0, 40_000]), max_strip_g=one,
                min_strip_g=None if one is None or rng.random() < 0.6 else one // rng.randint(2, 5),
            )
        )  # fmt: skip
    rules = Rules(
        min_remnant_nm=rng.choice([None, 20 * MM, 100 * MM]), min_remnant_g=rng.choice([0, 0, 200_000, 900_000]),
        setup_cost=rng.choice([0, 50, 200]) * unit, max_runs_per_coil=rng.choice([1, 1, 1, 2]),
    )  # fmt: skip
    eligible = tuple(tuple(o for o in range(no) if rng.random() < 0.85) for _ in cs)
    return Instance(tuple(cs), tuple(os_), eligible, rules, units_per_currency=unit)


def patterns(inst: Instance, ci: int) -> Iterator[tuple[tuple[tuple[int, int], ...], int]]:
    """Every strip set that fits, with a few choices for the side remnant."""
    c, idx = inst.coils[ci], inst.eligible[ci]
    top = [range(min(c.max_strips, max(1, c.cap // inst.orders[o].width_nm)) + 1) for o in idx]
    for counts in itertools.product(*top):
        strips = tuple((o, n) for o, n in zip(idx, counts, strict=True) if n)
        if not strips:
            continue
        left = c.cap - sum(n * inst.orders[o].width_nm for o, n in strips)
        yield strips, 0
        least = inst.rules.min_remnant_nm
        if least is not None and left >= least:
            yield strips, left
            yield strips, least


def runs_on(inst: Instance, ci: int, rng: random.Random, samples: int) -> list[Run]:
    """Runs of the whole coil, plus partial runs at the ends of the allowed range, at the order limits and at random."""
    c = inst.coils[ci]
    out = []
    for strips, remnant in patterns(inst, ci):
        amounts = {c.weight_g}
        lo, hi = max(1, c.min_run_g), c.weight_g - max(1, c.min_return_g)
        if c.allow_partial and lo <= hi:
            amounts |= {lo, hi, *(rng.randint(lo, hi) for _ in range(samples))}
            for o, n in strips:
                od = inst.orders[o]
                for g in (od.min_g, od.max_g):
                    q = g * c.width_nm // (n * od.width_nm)
                    amounts |= {x for x in (q, q + 1) if lo <= x <= hi}
        for q in amounts:
            a, b = segment_range(inst, ci, strips, q, remnant)
            if a <= b:
                out.append(Run(ci, q, strips, remnant, a))
    return out


def plans(inst: Instance, rng: random.Random, samples: int = 1, limit: int = 4000) -> Iterator[list[Run]]:
    """All combinations of those runs, one per coil at most; a random part of them when there are too many."""
    choices = [[None, *runs_on(inst, ci, rng, samples)] for ci in range(len(inst.coils))]
    size = 1
    for c in choices:
        size *= len(c)
    if size <= limit:  # includes the empty plan
        for combo in itertools.product(*choices):
            yield [r for r in combo if r]
    else:
        yield []
        for _ in range(limit):
            yield [r for r in (rng.choice(c) for c in choices) if r]
