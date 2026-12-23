"""The quick way of pricing may only ever err on the safe side, and the settled one must equal the plain exact one."""

from __future__ import annotations

import random

import pytest
from coilmin.evaluate import evaluate, segment_range
from coilmin.model import Coil, Instance, Order, Rules, Run
from coilmin.pricing import Pricer, floor_value

MM = 1_000_000


def shop(rng: random.Random, coils: int = 5, orders: int = 14) -> Instance:
    """Wide coils, many narrow orders and few knives, so that the strip count decides."""
    cs = [
        Coil(
            f"C{i}", rng.choice("ab"), rng.choice([1000, 1219, 1250, 1500]) * MM, rng.randint(6000, 22_000) * 1000, 6 * MM,
            rng.choice([4, 9, 14, 25]), rng.randint(900_000, 1_500_000), rng.randint(100_000, 450_000), rng.randint(500_000, 1_000_000),
            handling_cost=60 * MM, return_rate=rng.choice([0, 10_000]), max_edge_nm=rng.choice([None, 20 * MM, 65 * MM]),
            allow_partial=True, min_run_g=1_000_000, min_return_g=2_000_000,
        )
        for i in range(coils)
    ]  # fmt: skip
    os_ = []
    for i in range(orders):
        kg = rng.randint(400, 9000)
        w = rng.choice([rng.randint(300, 3500), rng.randint(6, 60) * 50]) * MM // 10
        os_.append(Order(f"O{i}", w, kg * 1000, kg * 900, kg * 1100, ((0, kg * 900 * 8000), (kg * 900, 0), (kg * 1100, 0))))
    rules = Rules(rng.choice([None, 100 * MM]), rng.choice([0, 500_000]), 90 * MM, 1)
    return Instance(tuple(cs), tuple(os_), tuple(tuple(range(orders)) for _ in cs), rules)


@pytest.mark.parametrize("seed", range(40))
def test_quick_bounds_are_safe_and_settled_floors_are_exact(seed: int) -> None:
    rng = random.Random(seed)
    inst = shop(rng)
    pricer = Pricer(inst, 1)
    coils = range(len(inst.coils))
    for _ in range(3):
        level = rng.choice([100_000, 600_000, 3_000_000])
        prices = [int(rng.uniform(0.3, 1) * level) for _ in inst.orders]
        exact = pricer.price(prices, coils)
        quick = pricer.price(prices, coils, quick=True)
        assert all(p.exact for p in exact.values())
        for k, p in quick.items():
            assert p.bound == exact[k].bound if p.exact else p.bound >= exact[k].bound
            assert p.bound <= exact[k].bound * 1.05
        for kind in ("total", "metal"):
            true = floor_value(inst, prices, exact, pricer, kind)
            assert floor_value(inst, prices, quick, pricer, kind) <= true
            settled = dict(quick)
            pricer.settle(settled, prices, coils, kind == "total")
            assert floor_value(inst, prices, settled, pricer, kind) == true


def test_the_quick_way_was_really_taken() -> None:
    rough = 0
    for seed in range(4):
        inst = shop(random.Random(seed))
        priced = Pricer(inst, 1).price([3_000_000] * len(inst.orders), range(len(inst.coils)), quick=True)
        rough += sum(not p.exact for p in priced.values())
    assert rough > 10


def test_drafts_are_patterns_the_line_can_run() -> None:
    for seed in range(10):
        rng = random.Random(100 + seed)
        inst = shop(rng)
        pricer = Pricer(inst, 1)
        found = pricer.draft([int(rng.uniform(0.3, 1) * 2_000_000) for _ in inst.orders], range(len(inst.coils)))
        for ci, c in enumerate(inst.coils):
            for strips, remnant in found[pricer.full[ci].klass].patterns:
                lo, hi = segment_range(inst, ci, strips, c.weight_g, remnant)
                bad = {b.code for b in evaluate(inst, [Run(ci, c.weight_g, strips, remnant, max(1, lo))]).problems}
                assert lo <= hi and bad <= {"R8"}
