"""The floor must never exceed the cost of any feasible plan, whatever prices and levels it is built from."""

from __future__ import annotations

import random
import time

import pytest
from coilmin.evaluate import evaluate
from coilmin.master import Demand, LpMaster
from coilmin.model import Coil, Instance, Order, Rules, Run
from coilmin.pricing import Pricer, floor_value
from coilmin.search import _beyond_lp, generate, solve
from instances import MM, plans, random_instance, runs_on


@pytest.mark.parametrize("seed", range(400))
def test_no_plan_beats_the_floor(seed: int) -> None:
    rng = random.Random(seed)
    inst = random_instance(rng, odd=seed % 5 == 0)
    cheapest = {"total": None, "metal": None}
    pool = []
    for p in plans(inst, rng, limit=1500):
        ev = evaluate(inst, p)
        if ev.feasible:
            pool.append(p)
            for k, v in (("total", ev.total), ("metal", ev.metal)):
                cheapest[k] = v if cheapest[k] is None else min(cheapest[k], v)
    assert pool, "doing nothing is always feasible"
    coils = range(len(inst.coils))
    pricer = Pricer(inst, 1)
    for _ in range(12):
        scale = rng.choice([0, 200_000, 1_000_000, 6_000_000])
        prices = [int(rng.uniform(-0.2, 1) * scale) for _ in inst.orders]
        for c in coils:
            if inst.eligible[c]:
                pricer.set_cuts(c, [rng.randint(1, inst.coils[c].weight_g) for _ in range(rng.choice([0, 1, 4]))])
        priced = pricer.price(prices, coils)
        for kind in ("total", "metal"):
            assert floor_value(inst, prices, priced, pricer, kind) <= cheapest[kind]


@pytest.mark.parametrize("seed", range(120))
def test_no_plan_with_the_locked_runs_beats_the_locked_floor(seed: int) -> None:
    rng = random.Random(10_000 + seed)
    inst = random_instance(rng)
    options = [p for p in plans(inst, rng, limit=400) if p and evaluate(inst, p).feasible]
    if not options:
        return
    held = [rng.choice(options)[0]]
    locked = inst.with_locks({held[0].coil})
    costs = [evaluate(inst, p) for p in options if held[0] in p]
    coils = [i for i, c in enumerate(locked.coils) if not c.locked]
    pricer = Pricer(locked, 1)
    for _ in range(8):
        prices = [int(rng.uniform(-0.2, 1) * rng.choice([0, 500_000, 5_000_000])) for _ in inst.orders]
        priced = pricer.price(prices, coils)
        assert floor_value(locked, prices, priced, pricer, "total", held) <= min(e.total for e in costs)
        assert floor_value(locked, prices, priced, pricer, "metal", held) <= min(e.metal for e in costs)


@pytest.mark.parametrize("seed", range(400))
def test_the_best_prices_we_can_find_stay_below_every_plan(seed: int) -> None:
    """Random prices give weak floors. These come from the planner and are then pushed further uphill at random."""
    rng = random.Random(20_000 + seed)
    inst = random_instance(rng, odd=seed % 5 == 0)
    coils = [c for c in range(len(inst.coils)) if inst.eligible[c]]
    orders = list(range(len(inst.orders)))
    costs = [e for e in (evaluate(inst, p) for p in plans(inst, rng, samples=2, limit=2500)) if e.feasible]
    if not coils:
        return
    for kind in ("total", "metal"):
        least = min(getattr(e, kind) for e in costs)
        pricer = Pricer(inst, 1)
        master = LpMaster(inst, orders, coils, Demand.after(inst, []), kind == "total")
        floor = generate(inst, pricer, master, coils, orders, kind, time.monotonic() + 5)
        assert floor.value <= least
        best, at = floor.value, floor.prices
        for c, cuts in enumerate(floor.cuts):
            if inst.eligible[c]:
                pricer.set_cuts(c, cuts)
        for _ in range(40):
            step = 10 ** rng.uniform(2, 6)
            ask = [int(p + rng.uniform(-1, 1) * step) for p in at]
            v = floor_value(inst, ask, pricer.price(ask, coils), pricer, kind)
            assert v <= least
            if v > best:
                best, at = v, ask


@pytest.mark.parametrize("seed", range(150))
def test_the_relaxation_is_never_below_the_floor(seed: int) -> None:
    """Column generation stops when the two meet, so a relaxation that is too cheap would stop it too early."""
    rng = random.Random(60_000 + seed)
    inst = random_instance(rng)
    locked = []
    if seed % 2:
        one = [p for p in plans(inst, rng, limit=300) if len(p) == 1 and evaluate(inst, p).feasible]
        if one:
            locked = rng.choice(one)
            inst = inst.with_locks({locked[0].coil})
    coils = [i for i, c in enumerate(inst.coils) if not c.locked and inst.eligible[i]]
    orders = list(range(len(inst.orders)))
    if not coils:
        return
    for kind in ("total", "metal"):
        master = LpMaster(inst, orders, coils, Demand.after(inst, locked), kind == "total")
        floor = generate(inst, Pricer(inst, 1), master, coils, orders, kind, time.monotonic() + 5, locked_runs=locked)
        goal = master.solve()[0] * inst.unit + _beyond_lp(inst, coils, locked, kind == "total")
        assert floor.value <= goal + 0.01 * inst.units_per_currency


@pytest.mark.parametrize("seed", range(48))
def test_the_planner_is_at_least_as_good_as_trying_everything(seed: int) -> None:
    rng = random.Random(30_000 + seed)
    inst = random_instance(rng, coils=3, orders=3)
    costs = [e.total for e in (evaluate(inst, p) for p in plans(inst, rng, samples=2, limit=4000)) if e.feasible]
    res = solve(inst, 2.5, workers=2, seed=seed)
    assert res.evaluation.feasible
    assert res.total_floor.value <= res.evaluation.total
    assert res.metal_floor.value <= res.evaluation.metal
    # the planner stops 60 g short of each order limit, which may cost up to that much metal per order
    slack = 0.001 * min(costs) + 2 * inst.units_per_currency
    assert res.evaluation.total <= min(costs) + slack


@pytest.mark.parametrize("seed", range(300))
def test_no_single_run_earns_more_than_the_bound_of_its_range(seed: int) -> None:
    """The heart of the floor, run by run: section 5 promises that no run in a range earns more than g * B per kilogram."""
    rng = random.Random(40_000 + seed)
    inst = random_instance(rng, coils=2, orders=3, odd=seed % 4 == 0)
    pricer = Pricer(inst, 1)
    for c in range(len(inst.coils)):
        if inst.eligible[c]:
            pricer.set_cuts(c, [rng.randint(1, inst.coils[c].weight_g) for _ in range(rng.choice([0, 2, 5]))])
    prices = [int(rng.uniform(-0.1, 1) * rng.choice([200_000, 1_000_000, 4_000_000])) for _ in inst.orders]
    priced = pricer.price(prices, range(len(inst.coils)))
    for ci, c in enumerate(inst.coils):
        if not inst.eligible[ci]:
            continue
        for r in runs_on(inst, ci, rng, 3):
            if not evaluate(inst, [r]).feasible:
                continue
            if r.consumed_g == c.weight_g or not pricer.single:
                level = pricer.full[ci]
            else:
                level = next(lv for lv in pricer.partial[ci] if lv.low <= r.consumed_g <= lv.top)
            used = sum(n * inst.orders[o].width_nm for o, n in r.strips)
            loss = (c.width_nm - used - r.remnant_nm) * c.trim_loss + r.remnant_nm * c.remnant_loss
            loss += sum(n * inst.orders[o].width_nm * (inst.orders[o].fill_rate - prices[o]) for o, n in r.strips)
            assert loss >= c.width_nm * c.trim_loss - inst.grid[ci] * priced[level.klass].bound


@pytest.mark.parametrize("seed", range(40))
def test_a_leftover_exactly_as_wide_as_the_winder_takes_is_not_priced_out(seed: int) -> None:
    """Every strip place taken, two scrap edges at their limit, and widths fine enough to force the rounded grid."""
    rng = random.Random(50_000 + seed)
    a, b = (rng.randint(60_000_000, 300_000_000) for _ in range(2))
    na, nb = rng.randint(1, 3), rng.randint(1, 3)
    edge, widest = 5 * MM, 40 * MM
    width = na * a + nb * b + 2 * widest
    coil = Coil("C", "t", width, 5_000_000, edge, na + nb, 1_000_000, 200_000, 700_000, max_edge_nm=widest, allow_partial=False)
    order = [Order(i, w, 9_000_000, 0, 9_000_000, ((0, 0), (9_000_000, 0))) for i, w in (("A", a), ("B", b))]
    inst = Instance((coil,), tuple(order), ((0, 1),), Rules())
    run = Run(0, coil.weight_g, ((0, na), (1, nb)))
    assert evaluate(inst, [run]).feasible
    # prices that make exactly this strip set the best one: every strip is worth the same
    prices = [10**15 // a, 10**15 // b]
    pricer = Pricer(inst, 1)
    bound = pricer.price(prices, [0])[pricer.full[0].klass].bound
    earned = na * a * (coil.trim_loss + prices[0]) + nb * b * (coil.trim_loss + prices[1])
    assert inst.grid[0] > 1
    assert inst.grid[0] * bound >= earned
