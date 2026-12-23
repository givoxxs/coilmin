"""Search for a good plan while tightening the proven floor.

1. Column generation on the full instance gives order prices, hence the floor, and a pool of useful patterns.
2. Worker processes turn the pool into integer plans (restricted MIP and dives).
3. Large neighbourhood search frees a few coils at a time, re-prices patterns for exactly that hole and re-solves it.
"""

from __future__ import annotations

import logging
import multiprocessing as mp
import os
import random
import time
from collections import defaultdict
from collections.abc import Callable, Sequence
from concurrent.futures import FIRST_COMPLETED, BrokenExecutor, Future, ProcessPoolExecutor, wait
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np

from .clusters import all_columns, clusters
from .compact import solve_compact
from .complete import complete
from .evaluate import Evaluation, evaluate, in_cutting_order, segment_range
from .master import Column, Demand, LpMaster, SolverError, lp_grams, make_column, solve_restricted, without_remnant
from .model import Instance, Run
from .pricing import Floor, Pricer, floor_value, refine, unpriced

log = logging.getLogger("coilmin")


@dataclass(slots=True)
class Progress:
    seconds: float
    phase: str
    cost: int | None
    floor: int


@dataclass
class Result:
    runs: list[Run]
    evaluation: Evaluation
    total_floor: Floor
    metal_floor: Floor
    seconds: float
    history: list[Progress] = field(default_factory=list)
    stopped: str = "time"
    moves: dict[str, tuple[int, int, float]] = field(default_factory=dict)  # tries, wins, final size factor


def order_coils(inst: Instance) -> list[list[int]]:
    out: list[list[int]] = [[] for _ in inst.orders]
    for c, idx in enumerate(inst.eligible):
        for o in idx:
            out[o].append(c)
    return out


# Share of the time after which a group may also use parts of coils: where whole coils alone do badly, and everywhere.
WHOLE = 0.2, 0.5

# --- column generation -------------------------------------------------------------------------------------------


def sketch(
    inst: Instance, pricer: Pricer, master: LpMaster, coils: Sequence[int], orders: Sequence[int], handling: bool,
    deadline: float, max_iter: int = 400,
) -> np.ndarray:  # fmt: skip
    """Column generation on a coarse width grid: real patterns and prices close to the final ones, but no floor.
    Returns the last prices, one per order of the instance."""
    full = np.zeros(len(inst.orders))
    for _ in range(max_iter):
        _, price, mu = master.solve()
        full[list(orders)] = price
        priced = pricer.draft([int(round(v * inst.unit)) for v in full], coils)
        if not master.add(_improving(inst, pricer, priced, coils, full, mu, handling)) or time.monotonic() > deadline:
            break
    return full


def generate(
    inst: Instance,
    pricer: Pricer,
    master: LpMaster,
    coils: Sequence[int],
    orders: Sequence[int],
    kind: str,
    deadline: float,
    locked_runs: Sequence[Run] = (),
    on_floor: Callable[[int, list[int]], None] | None = None,
) -> Floor:
    """Column generation on `master` that keeps the best exact floor it meets. `coils` (none locked), `orders` and
    `locked_runs` must be a part of the instance that shares nothing with the rest. For such a part the value can be negative."""
    unit = inst.unit
    n = len(inst.orders)
    best: Floor | None = None
    stable: np.ndarray | None = None
    handling = kind == "total"
    alpha = 0.6
    sketch(inst, pricer, master, coils, orders, handling, deadline)
    beyond = _beyond_lp(inst, coils, locked_runs, handling)
    final = False
    rounds = 0
    effort = 0  # 0: quick bounds, 1: exact where it decides the floor, 2: exact everywhere; raised when it leads nowhere
    while True:
        obj, price, mu = master.solve()
        full = np.zeros(n)
        full[list(orders)] = price
        smooth = stable is not None
        ask = alpha * stable + (1 - alpha) * full if smooth else full
        while True:
            ints = [int(round(v * unit)) for v in ask]
            priced = pricer.price(ints, coils, quick=effort < 2)
            if effort == 1:
                pricer.settle(priced, ints, coils, handling)
            v = floor_value(inst, ints, priced, pricer, kind, locked_runs, coils, orders)
            if best is None or v > best.value:
                best = Floor(v, ints, [])
                stable = np.array(ask)
                if on_floor:
                    on_floor(v, ints)
            added = master.add(_improving(inst, pricer, priced, coils, full, mu, handling))
            if added or not smooth:
                break
            smooth, ask = False, full  # the smoothed prices found nothing: ask again at the true ones
        goal = obj * unit + beyond
        if goal - best.value < max(1e-5 * abs(goal), 0.01 * unit):
            final = True
            break
        if time.monotonic() > deadline:
            break
        if not added:
            if effort and rounds < 60 and refine(inst, pricer, coils, priced, handling):
                rounds += 1
            elif effort < 2:
                effort += 1
            else:
                final = True
                break
    return exact_floor(inst, pricer, coils, orders, best.prices, kind, locked_runs, final)


def exact_floor(
    inst: Instance, pricer: Pricer, coils: Sequence[int], orders: Sequence[int], prices: list[int], kind: str,
    locked_runs: Sequence[Run], final: bool = False,
) -> Floor:  # fmt: skip
    """What these prices prove, to the last unit, as a checker will compute it. See `floor_value` for negative values."""
    priced = pricer.price(prices, coils, quick=True)
    pricer.settle(priced, prices, coils, kind == "total")
    value = floor_value(inst, prices, priced, pricer, kind, locked_runs, coils, orders)
    if value < 0 and any(prices):  # it would pull down the floors of other groups; without prices it is close to zero
        plain = exact_floor(inst, pricer, coils, orders, [0] * len(prices), kind, locked_runs, final)
        if plain.value > value:
            return plain
    return Floor(value, list(prices), [pricer.cuts(i) for i in range(len(inst.coils))], final)


def prove(
    inst: Instance, pricer: Pricer, coils: Sequence[int], orders: Sequence[int], prices: list[int], kind: str,
    locked_runs: Sequence[Run], goal: int, until: float,
) -> Floor:  # fmt: skip
    """The floor of prices that are known to reach `goal`: the levels that somebody else used for it have to be found again."""
    handling = kind == "total"
    for _ in range(60):
        priced = pricer.price(prices, coils, quick=True)
        pricer.settle(priced, prices, coils, handling)
        reached = floor_value(inst, prices, priced, pricer, kind, locked_runs, coils, orders)
        if reached >= goal or time.monotonic() > until or not refine(inst, pricer, coils, priced, handling):
            break
    return exact_floor(inst, pricer, coils, orders, prices, kind, locked_runs)


def _beyond_lp(inst: Instance, coils: Sequence[int], locked_runs: Sequence[Run], handling: bool) -> int:
    """Costs that a floor counts and the relaxation does not: the locked runs themselves, and one setup for every tooling
    group that has none yet."""
    ev = evaluate(inst, list(locked_runs))
    out = (ev.total if handling else ev.metal) - sum(ev.order_cost)
    if handling:
        done = {inst.coils[r.coil].tooling for r in locked_runs}
        out += inst.rules.setup_cost * len({inst.coils[c].tooling for c in coils} - done)
    return out


def _improving(
    inst: Instance, pricer: Pricer, priced: dict, coils: Sequence[int], price: np.ndarray, mu: dict[int, float], handling: bool
) -> list[Column]:
    unit = inst.unit
    out: list[Column] = []
    limit = max(200, 4 * len(inst.orders))
    scored: list[tuple[float, Column]] = []
    for ci in coils:
        c = inst.coils[ci]
        hand = c.handling_cost / unit if handling else 0.0
        for pat in coil_patterns(pricer, priced, ci):
            col = make_column(inst, ci, pat)
            if col is None:
                continue
            g = lp_grams(inst, col)
            kg = g / 1000
            worth = sum(price[o] * n * inst.orders[o].width_nm for o, n in col.strips) / c.width_nm
            red = hand + (c.weight_g - g) / 1000 * c.return_rate / unit + kg * (col.loss - worth) - mu.get(ci, 0.0)
            if red < -1e-7 * max(1.0, kg):
                scored.append((red, col))
    if len(scored) > limit:
        # keep the strongest, but let every order see several coils
        scored.sort(key=lambda t: t[0])
        kept: dict[int, int] = defaultdict(int)
        for _, col in scored:
            if len(out) < limit or any(kept[o] < 3 for o, _ in col.strips):
                out.append(col)
                for o, _ in col.strips:
                    kept[o] += 1
        return out
    return [c for _, c in scored]


def coil_patterns(pricer: Pricer, priced: dict, coil: int) -> list:
    full = pricer.full[coil]
    if full is None:
        return []
    seen = dict.fromkeys(priced[full.klass].patterns)
    for lv in pricer.partial[coil]:
        seen.update(dict.fromkeys(priced[lv.klass].patterns))
    return list(seen)


# --- worker side -------------------------------------------------------------------------------------------------

_W: dict[str, object] = {}


def _init_worker(inst: Instance, floors: Any, prices: Any) -> None:
    os.environ["OMP_NUM_THREADS"] = "1"
    _W["inst"] = inst
    _W["floors"] = floors  # shared with the main process: best total floor so far per group
    _W["prices"] = prices  # and the prices per order that prove it, for when a proof is cut short
    # Simpler plans are nearly as good and found far sooner, so the search starts with them: no coil runs twice ("once"), and
    # no run leaves a part of its coil either ("whole"). "all" is everything the rules allow.
    single = inst.rules.max_runs_per_coil == 1
    once = inst if single else replace(inst, rules=replace(inst.rules, max_runs_per_coil=1))
    whole = replace(once, coils=tuple(c if c.locked else replace(c, allow_partial=False) for c in inst.coils))
    _W["whole"], _W["once"] = (whole, Pricer(whole, 1)), (once, Pricer(once, 1))
    _W["all"] = _W["once"] if single else (inst, Pricer(inst, 1))
    _W["coils_of"] = order_coils(inst)
    _W["columns"] = {}


def _warm() -> bool:
    return True


def _plans(kind: str) -> tuple[Instance, Pricer]:
    return _W[kind]  # type: ignore[return-value]


def _task_sketch(
    kind: str, coils: list[int], orders: list[int], runs: list[Run], locked: list[Run], seconds: float
) -> tuple[list[Column], list[Column], bool]:
    """First patterns for a group: (all of them, the ones the relaxation uses, most used first, whether it had enough time)."""
    inst, pricer = _plans(kind)
    end = time.monotonic() + seconds
    m = LpMaster(inst, orders, coils, Demand.after(inst, locked))
    mine = set(coils)
    known = (make_column(inst, r.coil, (r.strips, r.remnant_nm)) for r in runs if r.coil in mine)
    m.add([c for c in known if c])
    sketch(inst, pricer, m, coils, orders, True, end)
    in_time = time.monotonic() < end
    m.solve()
    x = m.fractions()
    return m.columns, [m.columns[int(j)] for j in np.argsort(-x) if x[j] > 1e-7], in_time


def _task_floor(
    group: int, coils: list[int], orders: list[int], locked: list[Run], pool: list[Column], seconds: float, threads: int
) -> tuple[Floor, Floor, list[Column]]:
    """Prove both floors for a group. Returns (total, metal, all columns)."""
    inst: Instance = _W["inst"]  # type: ignore[assignment]
    pricer = Pricer(inst, threads)
    floors: Any = _W["floors"]
    demand = Demand.after(inst, locked)
    began = time.monotonic()

    def show(v: int, prices: list[int]) -> None:
        if v > floors[group]:
            for o in orders:
                _W["prices"][o] = prices[o]  # type: ignore[index]
            floors[group] = v

    # each part ends with a step that makes the result exact and takes a while too
    m = LpMaster(inst, orders, coils, demand)
    m.add(pool)
    total = generate(inst, pricer, m, coils, orders, "total", began + 0.45 * seconds, locked, show)
    pool = m.columns
    m = LpMaster(inst, orders, coils, demand, handling=False)
    m.add(pool)
    metal = generate(inst, pricer, m, coils, orders, "metal", began + 0.85 * seconds, locked)
    return total, metal, m.columns


def _every_column(kind: str, coils: Sequence[int], limit: int) -> list[Column] | None:
    """All patterns of these coils, or None when there are more than `limit` in total."""
    inst, pricer = _plans(kind)
    known: dict[int, list[Column] | None] = _W["columns"].setdefault(kind, {})  # type: ignore[attr-defined]
    out: list[Column] = []
    for c in coils:
        if c not in known:
            known[c] = all_columns(inst, pricer, c, 400)
        if known[c] is None or len(out) + len(known[c]) > limit:  # type: ignore[arg-type]
            return None
        out += known[c]  # type: ignore[arg-type]
    return out


def _with_scrapped(inst: Instance, cols: dict[tuple, Column]) -> list[Column]:
    """These patterns, and those with a side strip to keep once more with it scrapped, which may save a setup."""
    if inst.rules.setup_cost:
        for c in list(cols.values()):
            k = without_remnant(inst, c)
            if k:
                cols.setdefault(k.key, k)
    return list(cols.values())


def _task_pool(
    kind: str, pool: list[Column], fixed: list[Run], orders: list[int], runs: list[Run], seconds: float
) -> list[Run] | None:
    """The best combination of known patterns for a group, starting from the plan it has."""
    inst, _ = _plans(kind)
    cols = {c.key: c for c in pool}
    for r in runs:
        c = make_column(inst, r.coil, (r.strips, r.remnant_nm))
        if c:
            cols.setdefault(c.key, c)
    return solve_restricted(inst, _with_scrapped(inst, cols), fixed, orders, seconds, 0.0, runs)[0]


def _task_dive(
    kind: str, seed: int, pool: list[Column], fixed: list[Run], coils: list[int], orders: list[int], seconds: float
) -> tuple[list[Run], list[Column]]:
    """Fix the most convincing fractional runs, re-price for what is left, repeat. Returns the plan and all patterns seen."""
    inst, pricer = _plans(kind)
    rng = np.random.default_rng(seed)
    end = time.monotonic() + seconds
    free = set(coils)
    runs = list(fixed)
    pool = list(pool)
    while free and time.monotonic() < end:
        dem = Demand.after(inst, runs)
        live = [o for o in orders if dem.fixed_kg[o] * 1000 < inst.orders[o].max_g - 1]
        ls = set(live)
        cols = [c for c in pool if c.coil in free and all(o in ls for o, _ in c.strips)]
        m = LpMaster(inst, orders, sorted(free), dem)
        m.add(cols)
        try:
            sketch(inst, pricer, m, sorted(free), orders, True, end, max_iter=4)
            m.solve()
        except SolverError:
            break
        x = m.fractions()
        if len(x) == 0 or x.max() < 1e-6:
            break
        pool.extend(c for c in m.columns[len(cols) :])
        noise = rng.uniform(0, 0.25 if seed else 0.0, len(x)) * (x > 1e-6)
        took = 0
        for j in np.argsort(-(x + noise)):
            if x[j] < (0.97 if took else 1e-6) or took >= 1 + len(inst.coils) // 60:
                break
            r = fit_run(inst, m.columns[int(j)], runs)
            free.discard(m.columns[int(j)].coil)
            if r is not None:
                runs.append(r)
                took += 1
    return runs[len(fixed) :], pool


def _task_polish(
    kind: str, runs: list[Run], pool: list[Column], fixed: list[Run], orders: list[int], seconds: float
) -> list[Run]:
    return polish(_plans(kind)[0], fixed + runs, fixed, pool, orders, seconds)[len(fixed) :]


def greedy(inst: Instance, support: Sequence[Column], fixed: Sequence[Run]) -> list[Run]:
    """Quick first plan: take the runs the relaxation likes, longest possible, while orders have room."""
    runs = list(fixed)
    busy = {r.coil for r in runs}
    for col in support:
        if col.coil in busy:
            continue
        r = fit_run(inst, col, runs)
        if r is not None:
            runs.append(r)
            busy.add(col.coil)
    return runs


def fit_run(inst: Instance, col: Column, runs: Sequence[Run]) -> Run | None:
    """The largest consumption of this pattern that keeps every order at or below its maximum."""
    c = inst.coils[col.coil]
    have = Demand.after(inst, runs).fixed_kg
    room = float("inf")
    for o, n in col.strips:
        left = inst.orders[o].max_g - have[o] * 1000
        margin = 100 if have[o] else 0  # rounding costs a few grams per run
        room = min(room, (left - margin) * c.width_nm / (n * inst.orders[o].width_nm))
    if col.full and room >= c.weight_g:
        g = c.weight_g
    else:
        g = next((int(min(room - 100, b)) for a, b in reversed(col.parts) if room - 100 >= a), 0)
        if not g:
            return None
    lo, hi = segment_range(inst, col.coil, col.strips, g, col.remnant_nm)
    return Run(col.coil, g, col.strips, col.remnant_nm, lo) if lo <= hi else None


def polish(inst: Instance, runs: list[Run], fixed: list[Run], pool: list[Column], orders: list[int], seconds: float) -> list[Run]:
    """Re-optimise weights and choices among the patterns this plan uses plus its closest relatives."""
    used = {r.coil for r in runs}
    fixed_coils = {r.coil for r in fixed}
    cols = {}
    for r in runs:
        if r.coil not in fixed_coils:
            c = make_column(inst, r.coil, (r.strips, r.remnant_nm))
            if c:
                cols[c.key] = c
    for c in pool:
        if c.coil in used and c.coil not in fixed_coils and len(cols) < 600:
            cols[c.key] = c
    better, _ = solve_restricted(
        inst, _with_scrapped(inst, cols), fixed, orders, seconds, 0.0, [r for r in runs if r.coil not in fixed_coils]
    )
    if better is None:
        return runs
    cand = fixed + better
    a, b = evaluate(inst, runs), evaluate(inst, cand)
    return cand if b.feasible and (not a.feasible or b.total < a.total) else runs


@dataclass(frozen=True, slots=True)
class Move:
    """A way to dig a hole: what to free, how many unused coils to offer, and which model refills it.

    The sizes are only a start: the main loop grows a move that finishes early without finding anything and shrinks one
    that keeps running out of time.
    """

    pick: str  # "loss": coils that waste most; "order": everything feeding a few orders; "quick": many small rebuilds in a row
    exact: bool  # compact model over all patterns, or column generation
    size: float
    spare: float

    def scaled(self, k: float) -> Move:
        return Move(self.pick, self.exact, self.size * k, self.spare * k)


MOVES = (
    Move("loss", False, 3, 12),
    Move("loss", False, 6, 20),
    Move("loss", True, 1, 6),
    Move("loss", True, 2, 3),
    Move("loss", True, 4, 1),
    Move("order", False, 2, 30),
    Move("order", True, 1, 6),
    Move("order", True, 2, 3),
    Move("quick", False, 40, 0),
)


def _task_hole(
    kind: str, seed: int, move: Move, runs: list[Run], frozen: list[int], extra: list[Column], seconds: float
) -> tuple[float, list[int], list[Run] | None, bool]:
    """Free some coils, price patterns for that hole, re-solve it. Returns (share of time used, removed coils, new runs)."""
    t0 = time.monotonic()
    gone, new = _refill(kind, seed, move, runs, frozen, extra, seconds)
    return (time.monotonic() - t0) / seconds, gone, new, False


def _task_first(
    kind: str, coils: list[int], orders: list[int], runs: list[Run], fixed: list[Run], seconds: float, longest: float
) -> list[Run]:
    """A plan for a group that serves all orders it easily can, or `runs` with the orders added that they leave short."""
    mine = set(coils)
    mine_now = [r for r in runs if r.coil in mine]
    return complete(_plans(kind)[0], mine_now, fixed, coils, orders, seconds, longest=longest)


def _task_quick(
    kind: str, seed: int, size: float, coils: list[int], orders: list[int], runs: list[Run], fixed: list[Run], seconds: float
) -> tuple[float, list[int], list[Run] | None, bool]:
    """Many quick rebuilds around a few runs of one group. Returns what changed."""
    t0 = time.monotonic()
    inst, _ = _plans(kind)
    rng = random.Random(seed)
    mine = set(coils) - {r.coil for r in fixed}
    old = [r for r in runs if r.coil in mine]
    window = max(4, round(size))
    if len({r.coil for r in old}) > window:  # several of these run at once: each keeps to its own corner
        near = {o for o, _ in rng.choice(old).strips}
        old.sort(key=lambda r: rng.random() - 0.5 * any(o in near for o, _ in r.strips))
        some = set(list(dict.fromkeys(r.coil for r in old))[:window])
        old = [r for r in old if r.coil in some]
    ours = {r.coil for r in old}
    others = [r for r in runs if r.coil not in ours and (r.coil in mine or r.coil in {f.coil for f in fixed})]
    new = complete(inst, old, others, coils, orders, seconds, seed)
    was: dict[int, list[Run]] = defaultdict(list)
    now: dict[int, list[Run]] = defaultdict(list)
    for r in old:
        was[r.coil].append(r)
    for r in new:
        now[r.coil].append(r)
    gone = sorted(c for c in was if was[c] != now.get(c))
    changed = [r for r in new if was.get(r.coil) != now[r.coil]]
    return (time.monotonic() - t0) / seconds, gone, changed if changed or gone else None, False


def _task_cluster(
    kind: str, coils: list[int], orders: list[int], runs: list[Run], locked: list[Run], limit: int, seconds: float
) -> tuple[float, list[int], list[Run] | None, bool]:
    """Re-plan one independent group over every pattern it has. The last value says the group is settled for good."""
    t0 = time.monotonic()
    inst, _ = _plans(kind)
    pool = _every_column(kind, coils, limit)
    if pool is None:
        return 0.0, [], None, False
    mine = set(coils)
    old = [r for r in runs if r.coil in mine]
    new, finished = solve_restricted(inst, pool, locked, orders, seconds - (time.monotonic() - t0), 0.0, old)
    return (time.monotonic() - t0) / seconds, sorted({r.coil for r in old}), new, finished


def _refill(
    kind: str, seed: int, move: Move, runs: list[Run], frozen: list[int], extra: list[Column], seconds: float
) -> tuple[list[int], list[Run] | None]:
    rng = random.Random(seed)
    if kind == "once" and not move.exact and rng.random() < 0.5:
        kind = "all"
    inst, pricer = _plans(kind)
    coils_of: list[list[int]] = _W["coils_of"]  # type: ignore[assignment]
    end = time.monotonic() + seconds
    ev = evaluate(inst, runs)
    frozen_set = set(frozen)
    movable = [i for i, r in enumerate(runs) if r.coil not in frozen_set]
    alive = [any(c not in frozen_set for c in cs) for cs in coils_of]
    costly = [o for o, c in enumerate(ev.order_cost) if c > 0 and alive[o]]
    chosen: list[int] = []
    waste = [ev.run_metal[i] + inst.coils[runs[i].coil].handling_cost + _rest_cost(inst, runs[i]) + 1 for i in movable]
    hot: set[int] = set()
    if not any(alive):
        return [], None
    if move.pick == "order":
        through = [0] * len(inst.orders)
        for i, w in zip(movable, waste, strict=True):
            for o, _ in runs[i].strips:
                through[o] += w
        weight = [ev.order_cost[o] + through[o] + 1 if alive[o] else 0 for o in range(len(inst.orders))]
        hot = {rng.choices(range(len(inst.orders)), weight)[0]}
        want = max(1, round(move.size))
        while len(hot) < min(want, len(inst.orders)):
            near = {o for h in hot for c in coils_of[h] for o in inst.eligible[c]} - hot
            hot.add(rng.choice(sorted(near or set(range(len(inst.orders))) - hot)))
        chosen = [i for i in movable if any(o in hot for o, _ in runs[i].strips)]
        rng.shuffle(chosen)
        chosen = chosen[: max(2, round(3 * move.size))]
    elif movable:
        chosen = [rng.choices(movable, waste)[0]]
        while len(chosen) < min(round(move.size), len(movable)):
            feed = {o for i in chosen for o in inst.eligible[runs[i].coil]}
            near = [i for i in movable if i not in chosen and any(o in feed for o in inst.eligible[runs[i].coil])]
            near = near or [i for i in movable if i not in chosen]
            chosen.append(rng.choices(near, [waste[movable.index(i)] for i in near])[0])
    hot |= {o for i in chosen for o, _ in runs[i].strips}
    if costly and move.pick != "order":
        hot |= set(rng.sample(costly, min(2, len(costly))))
    gone = {runs[i].coil for i in chosen}
    keep = [r for r in runs if r.coil not in gone]
    spare = sorted({c for o in hot for c in coils_of[o]} - {r.coil for r in keep} - frozen_set - gone)
    liked = [c.coil for c in extra]
    rng.shuffle(spare)
    spare.sort(key=lambda c: rng.random() - (0.5 if c in liked else 0.0))
    free = sorted(gone | set(spare[: round(move.spare)]))
    if not free:
        return [], None
    orders = sorted({o for c in free for o in inst.eligible[c]})  # the cost of the others cannot change
    old = [runs[i] for i in chosen]
    tolerance = 2e-5 * ev.total / inst.unit  # do not spend seconds proving the last cents of one hole
    if move.exact:
        return sorted(gone), solve_compact(inst, free, keep, orders, old, seconds, tolerance)
    every = _every_column(kind, free, 3000)
    if every is not None:
        return sorted(gone), solve_restricted(inst, every, keep, orders, max(0.2, end - time.monotonic()), tolerance, old)[0]
    m = LpMaster(inst, orders, free, Demand.after(inst, keep))
    fs = set(free)
    pool = [c for c in (make_column(inst, r.coil, (r.strips, r.remnant_nm)) for r in old) if c]
    pool += [c for c in extra if c.coil in fs]
    m.add(pool)
    try:
        sketch(inst, pricer, m, free, orders, True, time.monotonic() + seconds * 0.3, max_iter=14)
        _, dual, mu = m.solve()
        price = np.zeros(len(inst.orders))
        price[orders] = dual
        priced = pricer.price([int(v) for v in price * inst.unit], free, quick=True)
        m.add(_improving(inst, pricer, priced, free, price, mu, True))
    except SolverError:
        return [], None
    cols = {c.key: c for c in pool}
    cols.update((c.key, c) for c in m.columns)
    unit = inst.unit
    scale = max(1.0, float(np.abs(price).max()))
    for _ in range(rng.choice([2, 4, 8])):
        # the relaxation only asks for patterns that are perfect at its own prices; whole coils need a few odd ones
        if time.monotonic() > end - 0.5 * seconds or len(cols) > 900:
            break
        width = rng.choice([0.1, 0.3, 0.8])
        ask = [int((p * (1 + rng.uniform(-width, width)) + scale * rng.uniform(-0.05, 0.05)) * unit) for p in price]
        priced = pricer.draft(ask, free, top=3)
        for ci in free:
            for pat in coil_patterns(pricer, priced, ci):
                k = make_column(inst, ci, pat)
                if k:
                    cols.setdefault(k.key, k)
    # a pattern that suits one coil often suits its neighbours, and running it twice saves a setup
    share = list(cols.values())
    rng.shuffle(share)
    for c in share[:40]:
        for ci in rng.sample(free, min(4, len(free))):
            if ci == c.coil or inst.coils[ci].tooling != inst.coils[c.coil].tooling:
                continue
            if {o for o, _ in c.strips} <= set(inst.eligible[ci]):
                p = pricer.finish(ci, c.strips)
                k = make_column(inst, ci, p) if p else None
                if k:
                    cols.setdefault(k.key, k)
    return sorted(gone), solve_restricted(
        inst, _with_scrapped(inst, cols), keep, orders, max(0.2, end - time.monotonic()), tolerance, old
    )[0]


def _rest_cost(inst: Instance, r: Run) -> int:
    c = inst.coils[r.coil]
    return (c.weight_g - r.consumed_g) * c.return_rate // 1000


# --- main loop ---------------------------------------------------------------------------------------------------


@dataclass(slots=True)
class _Group:
    """Coils and orders that nothing else in the instance touches, so they are planned and compared on their own."""

    coils: list[int]  # not locked
    orders: list[int]
    locked: list[Run]
    share: float  # of the free coils of the instance
    pool: list[Column] = field(default_factory=list)
    support: list[Column] = field(default_factory=list)
    total: Floor | None = None
    metal: Floor | None = None
    tries: int = 0  # attempts to solve it outright
    started: bool = False  # dives have been launched
    slow: bool = False  # so big that its relaxation did not finish in time
    proof: bool = False  # the floor has been asked for
    whole: bool = False  # still looking for plans that use up every coil they touch
    rough: bool = False  # has had its first plan with parts of coils

    def learn(self, total: Floor, metal: Floor) -> None:
        if self.total is None or total.value > self.total.value:
            self.total = total
        if self.metal is None or metal.value > self.metal.value:
            self.metal = metal


@dataclass(slots=True)
class _Job:
    kind: str  # "first": quick plan, "sketch", "all": every pattern of a group, "pool", "dive", "polish", "floor", "hole"
    group: int = -1
    move: int = -1
    limit: float = 0.0
    cores: int = 1
    again: int = 0  # how often this was tried before
    plans: str = "once"  # "whole": only plans that use up their coils, "once": also parts of coils, "all": also several runs
    pool: list[Column] = field(default_factory=list)
    runs: list[Run] = field(default_factory=list)

    @property
    def rank(self) -> int:
        """What to start first: something to show for every group, then a proof, then better plans."""
        order = {"first": -1, "sketch": 0, "all": 1, "floor": 2, "dive": 3, "polish": 4, "pool": 5, "hole": 9}
        return order[self.kind] + 5 * min(1, self.again)


def solve(
    inst: Instance,
    seconds: float = 30.0,
    workers: int | None = None,
    seed: int = 0,
    locked_runs: Sequence[Run] = (),
    start: Sequence[Run] | None = None,
    on_progress: Callable[[Progress], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> Result:
    """Plan the instance. Coils flagged `locked` keep exactly `locked_runs`; everything else is up for grabs."""
    t0 = time.monotonic()
    end = t0 + seconds
    workers = workers or max(1, min(12, (os.cpu_count() or 2) - 2))
    locked = list(locked_runs)
    locked_coils = [i for i, c in enumerate(inst.coils) if c.locked]
    if sorted({r.coil for r in locked}) != locked_coils:
        raise ValueError("locked runs and locked coils do not match")
    history: list[Progress] = []
    best_runs = list(locked)
    best_ev = evaluate(inst, best_runs)
    now_runs, now_ev = best_runs, best_ev  # what is being improved: the best plan, but of whole coils in groups that start so
    floor = Floor(0, [0] * len(inst.orders), [[] for _ in inst.coils])

    def report(phase: str) -> None:
        p = Progress(time.monotonic() - t0, phase, best_ev.total, floor.value)
        history.append(p)
        if on_progress:
            on_progress(p)

    def offer(runs: list[Run], phase: str) -> bool:
        """Go on from this plan if it is better."""
        nonlocal now_runs, now_ev
        ev = evaluate(inst, runs)
        if not ev.feasible or ev.total >= now_ev.total:
            return False
        now_runs, now_ev = list(runs), ev
        if any(g.whole for g in groups):
            take_better_groups(now_runs, now_ev, phase)
        else:
            keep(now_runs, now_ev, phase)
        return True

    def keep(runs: list[Run], ev: Evaluation, phase: str) -> None:
        nonlocal best_runs, best_ev
        if ev.feasible and ev.total < best_ev.total:
            best_runs, best_ev = runs, ev
            report(phase)

    def take_better_groups(runs: list[Run], ev: Evaluation, phase: str) -> None:
        """Groups share nothing, so the best plan takes each from where it is cheapest."""
        old, new = spent(best_runs, best_ev), spent(runs, ev)
        better = {k for k in range(len(groups)) if new[k] < old[k]}
        if better:
            mixed = [r for r in best_runs if group_of.get(r.coil) not in better]
            mixed += [r for r in runs if group_of.get(r.coil) in better]
            keep(mixed, evaluate(inst, mixed), phase)

    def spent(runs: list[Run], ev: Evaluation) -> list[int]:
        """What a plan costs per group, without locked runs."""
        out = [sum(ev.order_cost[o] for o in g.orders) for g in groups]
        setups: set[tuple] = {key for r, key in zip(runs, ev.setup_keys, strict=True) if r.coil not in group_of}
        for r, metal, key in zip(runs, ev.run_metal, ev.setup_keys, strict=True):
            k = group_of.get(r.coil)
            if k is not None:
                out[k] += metal + inst.coils[r.coil].handling_cost + _rest_cost(inst, r)
                if key not in setups:
                    setups.add(key)
                    out[k] += inst.rules.setup_cost
        return out

    def worth() -> list[int]:
        """What each group costs above its floor so far: the most that more work on it could save."""
        return [max(0, v - low) for v, low in zip(spent(now_runs, now_ev), shown, strict=True)]

    def offer_group(g: _Group, new: list[Run] | None, phase: str, plans: str) -> bool:
        if new is None:
            return False
        mine = set(g.coils)
        runs = [r for r in now_runs if r.coil not in mine] + [r for r in new if r.coil in mine]
        if g.whole and plans != "whole":  # good to have, but not what this group goes on from yet
            ev = evaluate(inst, runs)
            if ev.feasible:
                take_better_groups(runs, ev, phase)
            return False
        return offer(runs, phase)

    groups: list[_Group] = []
    group_of: dict[int, int] = {}
    if start:
        offer(_still_possible(inst, locked, start), "start")

    free = {i for i, c in enumerate(inst.coils) if not c.locked and inst.eligible[i]}
    coils = sorted(free)
    orders = list(range(len(inst.orders)))
    if not coils:
        # nothing to decide: every plan is the locked one, so its order costs are the only thing left to bound
        pricer = Pricer(inst, 1)
        floor, metal = (_fixed_floor(inst, pricer, locked, orders, kind) for kind in ("total", "metal"))
        floor.value, metal.value = max(0, floor.value), max(0, metal.value)
        report("done")
        return Result(best_runs, best_ev, floor, metal, time.monotonic() - t0, history, "settled")
    for g in clusters(inst):
        mine = [c for c in g if c in free]
        if mine:
            held = [r for r in locked if r.coil in set(g)]
            mixed = not start and any(inst.coils[c].allow_partial for c in mine)
            groups.append(
                _Group(mine, sorted({o for c in g for o in inst.eligible[c]}), held, len(mine) / len(free), whole=mixed)
            )
    group_of |= {c: k for k, g in enumerate(groups) for c in g.coils}
    # groups of locked coils only: nothing to plan, but their cost belongs to the floor
    planned = {o for g in groups for o in g.orders}
    rest = [r for r in locked if not any(r in g.locked for g in groups)]
    still = [o for o in orders if o not in planned]
    idle = Pricer(inst, 1)
    fixed = {kind: _fixed_floor(inst, idle, rest, still, kind) for kind in ("total", "metal")}
    floor.value = max(0, fixed["total"].value)
    ctx = mp.get_context("fork" if "fork" in mp.get_all_start_methods() else "spawn")
    shown = ctx.Array("q", len(groups), lock=False)
    asked = ctx.Array("q", len(orders), lock=False)
    stopped = ""
    before = {p.pid for p in mp.active_children()}
    ex = ProcessPoolExecutor(workers, mp_context=ctx, initializer=_init_worker, initargs=(inst, shown, asked))
    try:
        live: dict[Future, _Job] = {}
        extra: list[Column] = []
        # most urgent first; a job for a big group may use several cores
        big_first = sorted(range(len(groups)), key=lambda k: -groups[k].share)
        waiting: list[_Job] = [_Job("first", k) for k in big_first]
        waiting += [_Job("first", k, plans="whole") for k in big_first if groups[k].whole]
        waiting += [_Job("sketch", k) for k in big_first]
        open_groups = set(range(len(groups)))
        frozen = set(locked_coils)
        usable = range(len(MOVES))
        score = dict.fromkeys(usable, 1.0)  # share of recent tries that helped, optimistic at first
        saved, took = dict.fromkeys(usable, 0.0), dict.fromkeys(usable, 1e-3)  # lately: money and seconds per kind of move
        scale = dict.fromkeys(usable, 1.0)
        tries, wins = dict.fromkeys(usable, 0), dict.fromkeys(usable, 0)
        rng = random.Random(seed)
        ticket = 0
        since = 0
        failed: set[str] = set()
        hurry = False  # the user wants to finish
        slow = False  # some group is so big that its relaxation did not finish in time

        def needed(job: _Job) -> bool:
            """Also worth waiting for when the user wants to finish: without it a group may have no plan at all."""
            return job.kind == "first" and job.plans != "whole" and not groups[job.group].rough

        def launch(job: _Job) -> None:
            g = groups[job.group]
            left = max(0.3, end - time.monotonic())
            if g.whole and job.kind != "first":
                job.plans = "whole"
            if job.kind == "first":
                most = 0.05 * seconds * min(1.0, workers * g.share)
                limit = min(0.1 if hurry else 2.0, most)
                f = ex.submit(
                    _task_first, job.plans, g.coils, g.orders, job.runs or now_runs, locked, limit, min(8 * most, 0.5 * left)
                )
            elif job.kind == "sketch":
                f = ex.submit(_task_sketch, job.plans, g.coils, g.orders, now_runs, g.locked, min(left, 0.15 * seconds))
            elif job.kind == "all":
                if job.again and not g.whole:
                    job.plans = "all"
                f = ex.submit(_task_cluster, job.plans, g.coils, g.orders, now_runs, locked, 6000, min(job.limit, left))
            elif job.kind == "pool":
                mine = set(g.coils)
                now_in = [r for r in now_runs if r.coil in mine]
                f = ex.submit(_task_pool, job.plans, job.pool, locked, g.orders, now_in, min(job.limit, left))
            elif job.kind == "dive":
                f = ex.submit(_task_dive, job.plans, job.move, job.pool, locked, g.coils, g.orders, min(job.limit, left))
            elif job.kind == "polish":
                f = ex.submit(_task_polish, job.plans, job.runs, job.pool, locked, g.orders, min(job.limit, left))
            else:
                limit = min(job.limit, 0.9 * left)
                f = ex.submit(_task_floor, job.group, g.coils, g.orders, g.locked, g.pool, limit, job.cores)
            live[f] = job

        def build(g: _Group, k: int) -> None:
            """First real plans for a group that is too big to solve outright."""
            g.started = True
            share = len(g.coils) / sum(len(groups[i].coils) for i in open_groups)
            dives = max(1, round(share * (workers // 2)))
            left = max(1.0, end - time.monotonic())
            limit = max(1.0, min(0.35 * left, 0.4 * left * workers * share / (dives + 1)))
            best_first = list({c.key: c for c in g.support + g.pool[::-1]}.values())
            pool = best_first[: max(1500, len(g.support))]
            waiting.append(_Job("pool", k, limit=limit, pool=pool))
            # the first dive follows the relaxation exactly, the others are shaken a little
            waiting.extend(_Job("dive", k, move=i and seed * 1000 + i, limit=limit, pool=pool) for i in range(dives))

        def go_on(k: int) -> None:
            """Parts of coils from here on: from the better plan of the two, with new patterns."""
            nonlocal now_runs, now_ev
            g = groups[k]
            g.whole = g.started = False
            g.tries = 0
            open_groups.add(k)
            frozen.difference_update(g.coils)
            mine = set(g.coils)
            whole = [r for r in now_runs if r.coil in mine]
            now_runs = [r for r in now_runs if r.coil not in mine] + [r for r in best_runs if r.coil in mine]
            now_ev = evaluate(inst, now_runs)
            waiting[:] = [j for j in waiting if j.group != k or j.kind == "floor"]
            if not any(x.whole for x in groups):  # what helped so far says little about the harder models from here on
                score.update(dict.fromkeys(usable, 1.0))
                scale.update(dict.fromkeys(usable, 1.0))
            # what whole coils left short is served from parts of others, which often gives a better plan than any so far
            waiting.append(_Job("first", k, runs=whole))
            waiting.append(_Job("all" if g.slow else "sketch", k, limit=1.0))

        [f.result() for f in [ex.submit(_warm) for _ in range(workers)]]
        while not stopped:
            now = time.monotonic()
            v = fixed["total"].value + sum(shown)
            if v > floor.value:
                floor.value = v
                report("floor")
            hurry = bool(should_stop and should_stop())
            if hurry:  # a rough plan for every group that has none yet, and nothing else
                waiting = [j for j in waiting if needed(j)]
            if now >= end - 0.1:
                stopped = "time"
            elif hurry and not any(needed(j) for j in [*waiting, *live.values()]):
                stopped = "user"
            elif best_ev.total - floor.value <= max(min(inst.units_per_currency, inst.unit) // 100, floor.value // 100_000):
                stopped = "proven"
            elif not open_groups and not any(j.kind in ("sketch", "floor") for j in [*waiting, *live.values()]):
                stopped = "settled"
            elif since > 60 * workers and since > 12 * len(now_runs):
                stopped = "stalled"
            if stopped in ("settled", "stalled") and any(g.whole for g in groups):
                stopped = ""
                since = 0
                for k in [k for k, g in enumerate(groups) if g.whole]:
                    go_on(k)
            if stopped:
                break
            if any(g.whole for g in groups) and now > t0 + WHOLE[0] * seconds:
                have, could = spent(best_runs, best_ev), spent(now_runs, now_ev)
                for k in [k for k, g in enumerate(groups) if g.whole and (could[k] > have[k] or now > t0 + WHOLE[1] * seconds)]:
                    go_on(k)
            for k in sorted(open_groups, key=lambda k: -len(groups[k].coils)):
                if groups[k].tries and not groups[k].started:
                    build(groups[k], k)
            # Improving piece by piece gets a third of the cores as soon as there is something to improve. The relaxation usually
            # leads to far better plans, so it goes first unless it is slow.
            doing = {j.kind for j in [*waiting, *live.values()]}
            early = not start and "sketch" in doing and now < t0 + 0.2 * seconds
            ready = open_groups and len(now_runs) > len(locked) and "first" not in doing and not early
            holes = sum(j.kind == "hole" for j in live.values())
            spare = max(0, max(1, workers // (2 if slow else 3)) - holes) if ready else 0
            busy = sum(j.cores for j in live.values()) + spare
            proving = sum(j.cores for j in live.values() if j.kind == "floor")
            retried = sum(j.kind == "all" and j.again > 0 for j in live.values())
            held_back = []
            gain = worth() if waiting else []
            for job in sorted(waiting, key=lambda j: (j.rank, -gain[j.group])):
                proof = job.kind == "floor"
                # proofs may use half of the cores while plans still improve, a quarter when they were tried before
                most = max(1, workers // (4 if job.again else 2)) if open_groups else workers
                if proof and proving < most:  # with fewer cores rather than never
                    job.cores = max(1, min(job.cores, workers - busy, most - proving))
                # groups that did not give in at once must leave room for improving them piece by piece
                again = job.kind == "all" and job.again > 0
                if (
                    busy + job.cores > workers + (job.cores == 1)
                    or (proof and proving and proving + job.cores > most)
                    or (again and retried >= max(1, workers // 3))
                ):
                    held_back.append(job)
                else:
                    launch(job)
                    retried += again
                    busy += job.cores
                    proving += job.cores * proof
            waiting = held_back
            # one spare job keeps every worker busy while results are being applied
            while ready and sum(j.cores for j in live.values()) <= workers:
                ticket += 1
                budget = max(0.3, min(6.0, max(1.5, 0.08 * seconds), end - now))
                # half of the time what has saved most per second lately, otherwise whatever has helped now and then
                if not any(tries.values()) and not any(j.kind == "hole" for j in live.values()):
                    j = next(j for j in usable if MOVES[j].pick == "quick")
                elif rng.random() < 0.5 and any(saved.values()):
                    j = max(usable, key=lambda j: saved[j] / took[j])
                else:
                    j = rng.choices(usable, [0.08 + score[j] for j in usable])[0]
                chance, move = seed * 7919 + ticket, MOVES[j].scaled(scale[j])
                left_over = worth()
                at = sorted(open_groups)
                g = groups[rng.choices(at, [max(1, left_over[k]) for k in at])[0]]
                kind = "whole" if g.whole else "once"
                if move.pick == "quick":
                    f = ex.submit(_task_quick, kind, chance, move.size, g.coils, g.orders, now_runs, locked, min(1.0, budget))
                else:
                    others = {c for x in groups if x.whole != g.whole for c in x.coils}
                    f = ex.submit(_task_hole, kind, chance, move, now_runs, sorted(frozen | others), extra, budget)
                live[f] = _Job("hole", move=j, limit=min(1.0, budget) if move.pick == "quick" else budget)
            done, _ = wait(live, timeout=0.25, return_when=FIRST_COMPLETED)
            for f in done:
                job = live.pop(f)
                g = groups[job.group]
                err = f.exception()
                if err and not isinstance(err, BrokenExecutor):  # this one task went wrong; there are others
                    if job.kind not in failed:
                        failed.add(job.kind)
                        log.error("a task of kind %s failed", job.kind, exc_info=err)
                    if job.kind == "sketch":
                        g.started = g.slow = slow = True
                        if not g.proof:
                            g.proof = True
                            waiting.append(_Job("floor", job.group, limit=0.35 * seconds))
                    elif job.kind == "all":
                        g.tries += 1
                    elif job.kind == "hole":
                        since += 1
                        score[job.move] *= 0.9
                    continue
                if job.kind == "first":
                    g.rough = g.rough or job.plans != "whole"
                    offer_group(g, f.result(), "build", job.plans)
                elif job.kind == "sketch":
                    g.pool, g.support, in_time = f.result()
                    # when even the relaxation is slow, dives that solve it again and again lead nowhere
                    g.started = g.slow = not in_time
                    slow = slow or not in_time
                    extra += g.support[: max(20, round(400 * g.share))]
                    offer_group(g, greedy(inst, g.support, locked), "build", job.plans)
                    cores = max(1, min(8, round(workers * g.share / 2)))
                    limit = max(1.0, 0.35 * seconds * min(1.0, workers * g.share / cores))
                    if not g.proof:
                        g.proof = True
                        waiting.append(_Job("floor", job.group, limit=limit, cores=cores))
                    waiting.append(_Job("all", job.group, limit=max(0.5, min(3.0, 0.03 * seconds))))
                elif job.kind == "floor":
                    total, metal, g.pool = f.result()
                    g.learn(total, metal)
                    shown[job.group] = max(shown[job.group], g.total.value)
                    if not (total.final and metal.final):
                        waiting.append(_Job("floor", job.group, limit=2 * job.limit, cores=job.cores, again=job.again + 1))
                elif job.kind == "dive":
                    new, pool = f.result()
                    offer_group(g, new, "build", job.plans)
                    if (job.plans == "whole") == g.whole:
                        waiting.append(_Job("polish", job.group, limit=min(4.0, 0.15 * seconds), pool=pool, runs=new))
                elif job.kind in ("pool", "polish"):
                    offer_group(g, f.result(), "build", job.plans)
                elif job.kind == "all":
                    used, _, new, finished = f.result()
                    offer_group(g, new, "build", job.plans)
                    if (job.plans == "whole") != g.whole:
                        continue  # from the time before parts of coils were allowed
                    g.tries += 1
                    if finished and g.whole:
                        go_on(job.group)
                    elif finished and job.plans == "once" and inst.rules.max_runs_per_coil > 1:
                        waiting.append(_Job("all", job.group, limit=2 * job.limit, again=job.again + 1))
                    elif finished:
                        open_groups.discard(job.group)
                        frozen |= set(g.coils)
                    elif used > 0:
                        waiting.append(_Job("all", job.group, limit=2 * job.limit, again=job.again + 1))
                else:
                    j = job.move
                    used, gone, new, _ = f.result()
                    since += 1
                    score[j] *= 0.9
                    saved[j], took[j] = 0.8 * saved[j], 0.8 * took[j] + used * job.limit
                    tries[j] += 1
                    before_it = now_ev.total
                    # many quick holes first; once they dry up, let the holes grow until they need the full time limit
                    eager = since < 6 * workers
                    if MOVES[j].pick == "quick":
                        pass  # it always uses its time
                    elif used < (0.1 if eager else 0.4):
                        scale[j] = min(scale[j] * 1.15, 60.0)
                    elif used > (0.35 if eager else 0.95):
                        scale[j] = max(scale[j] * 0.9, 0.4)
                    if new is None:
                        continue
                    base = [r for r in now_runs if r.coil not in set(gone)]
                    if {r.coil for r in new} & {r.coil for r in base}:
                        continue
                    if offer(base + new, "improve"):
                        since = 0
                        score[j] += 0.1
                        saved[j] += before_it - now_ev.total
                        wins[j] += 1
        # floors still being computed are worth a short wait: without them their group counts as 0
        missing = {f: j.group for f, j in live.items() if j.kind == "floor" and f.running()}
        if any(g.total is None for g in groups):
            wait(missing, timeout=3.0 if stopped == "user" else max(3.0, 0.1 * seconds))
        for f, k in missing.items():
            if f.done() and not f.exception():
                groups[k].learn(*f.result()[:2])
    except BrokenExecutor:  # the system has killed a process, most likely for its memory, and with it the whole pool
        if len(best_runs) == len(locked):
            raise
        log.error("a search process was killed; keeping the best plan so far")
        stopped = "broken"
    finally:
        # jobs still running have nothing to add any more; waiting for them would overrun the time limit
        ex.shutdown(wait=False, cancel_futures=True)
        for p in mp.active_children():
            if p.pid not in before:
                p.kill()
    helpers = Pricer(inst, workers)
    until = time.monotonic() + max(1.0, 0.03 * seconds)
    for k, g in enumerate(groups):
        if shown[k] > (g.total.value if g.total else 0):  # a proof that was cut short leaves its prices
            mine = set(g.orders)
            prices = [p if o in mine else 0 for o, p in enumerate(asked)]
            total = prove(inst, helpers, g.coils, g.orders, prices, "total", g.locked, shown[k], until)
            g.learn(total, exact_floor(inst, helpers, g.coils, g.orders, prices, "metal", g.locked))
        if g.total and g.metal and g.metal.value > g.total.value:  # no plan costs less than its metal
            g.learn(exact_floor(inst, helpers, g.coils, g.orders, g.metal.prices, "total", g.locked), g.metal)
    for g in groups:
        if g.total is None:  # out of time: claim what follows without any prices, which is nothing unless runs are locked
            none = [0] * len(orders)
            if g.locked:
                g.learn(*(exact_floor(inst, idle, g.coils, g.orders, none, kind, g.locked) for kind in ("total", "metal")))
            else:
                cuts = [idle.cuts(i) for i in range(len(inst.coils))]
                g.learn(*(Floor(unpriced(inst, g.coils, kind), none, cuts) for kind in ("total", "metal")))
    floor = _join(inst, groups, fixed["total"], still, [g.total for g in groups])
    metal = _join(inst, groups, fixed["metal"], still, [g.metal for g in groups])
    report("done")
    best_runs = in_cutting_order(inst, best_runs)
    moves = {
        f"{MOVES[j].pick}/{'exact' if MOVES[j].exact else 'patterns'}/{MOVES[j].size}": (tries[j], wins[j], round(scale[j], 2))
        for j in usable
    }
    moves["groups"] = (len(groups), len(groups) - len(open_groups), 0.0)
    return Result(best_runs, evaluate(inst, best_runs), floor, metal, time.monotonic() - t0, history, stopped, moves)


def _still_possible(inst: Instance, locked: Sequence[Run], start: Sequence[Run]) -> list[Run]:
    """An earlier plan without the runs that its data or the rules no longer allow."""

    def add(runs: list[Run], more: Sequence[Run]) -> list[Run]:
        if not more or evaluate(inst, [*runs, *more]).feasible:
            return [*runs, *more]
        if len(more) == 1:
            return runs
        half = len(more) // 2
        return add(add(runs, more[:half]), more[half:])

    held = {r.coil for r in locked}
    return add(list(locked), [r for r in start if r.coil not in held])


def _join(inst: Instance, groups: Sequence[_Group], fixed: Floor, still: Sequence[int], parts: Sequence[Floor | None]) -> Floor:
    """One floor for the whole instance from the floors of its independent groups."""
    prices, cuts = [0] * len(inst.orders), [[] for _ in inst.coils]
    value = fixed.value
    for o in still:
        prices[o] = fixed.prices[o]
    for g, part in zip(groups, parts, strict=True):
        assert part is not None
        value += part.value
        for o in g.orders:
            prices[o] = part.prices[o]
        for c in g.coils:
            cuts[c] = part.cuts[c]
    return Floor(max(0, value), prices, cuts, all(p.final for p in parts))  # type: ignore[union-attr]


def _fixed_floor(inst: Instance, pricer: Pricer, locked: Sequence[Run], orders: Sequence[int], kind: str) -> Floor:
    """Floor when no coil is free: price every order at the slope of its curve where the locked runs leave it."""
    kg = Demand.after(inst, locked).fixed_kg
    prices = [0] * len(inst.orders)
    for o in orders:
        od = inst.orders[o]
        seg = max(i for i in range(len(od.curve) - 1) if i == 0 or od.curve[i][0] <= kg[o] * 1000)
        (g0, c0), (g1, c1) = od.curve[seg], od.curve[seg + 1]
        prices[o] = -(c1 - c0) * 1000 // (g1 - g0)
    value = floor_value(inst, prices, {}, pricer, kind, locked, (), orders)
    return Floor(value, prices, [[] for _ in inst.coils], True)
