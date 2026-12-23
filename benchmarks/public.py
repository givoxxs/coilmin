"""Compare Coilmin with published plans on public slitting instances.

Data: Soto-Sánchez, Sierra-Paradinas, Gallego, Alonso-Ayuso, Martín-Campo and Gortázar, CC BY 4.0,
https://doi.org/10.5281/zenodo.14601246. Download it and unpack it into data/ inside this project, because the container sees
nothing else. Then, with the path relative to the project:

    ./dev.sh python benchmarks/public.py <data/... with SI01, SI04, ...> [--seconds 25] [--workers 6] [SI01 SI04 ...]

Each instance comes with up to three plans: from their mathematical model (Gurobi 9.0.2, at most 12 minutes), their heuristic
and its first solution. We compare with the best of them. All plans are priced by the same evaluator with the cost function of
their paper: metal returned to stock and reusable side strips count once, other leftovers four times, deviations from the
ordered weight 3 to 30 times.

Their model does not count a kept side strip as a strip at the knives, ours does. So some of their plans break our rules.
Orders and coils fall into independent groups, and the fair comparison is over the groups where their plan keeps our rules.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))

from coilmin.clusters import clusters
from coilmin.evaluate import evaluate, segment_range
from coilmin.model import Coil, Instance, Order, Rules, Run
from coilmin.search import solve

UNIT = 1_000_000
EDGE = 10_000_000  # their widths are net of 2 x 5 mm edge trim
UNCUT = "#uncut"
ALL = [f"SI{n:02}" for n in (1, 4, 22, 25, 7, 8, 26, 28, 32, 35, 13, 14, 19, 20, 39, 40, 43, 44, 46, 47)]


def grams(kg: float) -> int:
    return round(kg * 1000)


def load(raw: dict[str, Any]) -> Instance:
    at = {o["pOrderName"]: i for i, o in enumerate(raw["sOrders"])}
    orders = []
    for o in raw["sOrders"]:
        t = grams(o["pWeightOfOrder"])
        five, twenty = 3 * UNIT * (t // 20) // 1000, 3 * UNIT * (t // 20) // 1000 + 30 * UNIT * (3 * t // 20) // 1000
        low, high = int(t * 0.8), int(t * 1.2)
        curve = ((0, twenty + UNIT * low), (low, twenty), (int(t * 0.95), five), (t, 0), (int(t * 1.05), five), (high, twenty))
        width = round(o["pWidthOfOrder"] * 1e6)
        orders.append(Order(o["pOrderName"], width, t, low, high, curve, 0, None, grams(o["pMaxWeightStrip"])))
    coils, eligible = [], []
    for c in raw["sCoils"]:
        net = round(c["pWidthOfCoil"] * 1e6)
        gross, idx = net + EDGE, sorted(at[o] for o in c["sOrdersToCoil"])
        slit = tuple(i for i in idx if orders[i].width_nm <= net)
        whole = tuple(i for i in idx if orders[i].width_nm == gross)
        # a coil that can be slit or run uncut appears twice; plans that use both forms are repaired in `ours`
        for name, width, ids in ((c["pCoilName"], net, slit), (c["pCoilName"] + UNCUT, gross, whole)):
            if not ids:
                continue
            weight, long, back = int(grams(c["pWeightOfCoil"]) * width / gross), c["pLengthOfCoil"], c["pCanBeRewound"]
            coils.append(
                Coil(
                    id=name, tooling="any", width_nm=width, weight_g=weight, edge_nm=0, max_strips=c["pMaximumNumberKnives"] - 1,
                    cost_rate=4 * UNIT, scrap_rate=0, remnant_rate=3 * UNIT, handling_cost=0, return_rate=UNIT, max_edge_nm=None,
                    allow_partial=back, min_run_g=int(weight * c["pMinimumCutLength"] / long) if back else 0,
                    min_return_g=max(0, weight - int(weight * c["pMaximumCutLength"] / long) - 5) if back else 0,
                )
            )  # fmt: skip
            eligible.append(ids)
    return Instance(tuple(coils), tuple(orders), tuple(eligible), Rules(100_000_000, 500_000, 0, 1))


def published(raw: dict[str, Any], plan: dict[str, Any], inst: Instance) -> list[Run]:
    weight = {c["pCoilName"]: c["pWeightOfCoil"] for c in raw["sCoils"]}
    coil, order = ({x.id: i for i, x in enumerate(v)} for v in (inst.coils, inst.orders))
    strips: dict[str, Counter[int]] = defaultdict(Counter)
    for s in plan["sMadeStrips"]:
        if s["orderName"] in order:  # they count a strip once per cross cut section
            strips[s["coilName"]][order[s["orderName"]]] += s["numStrips"] // (s["nCrossCuts"] + 1)
    runs = []
    for u in plan["sUsedCoils"]:
        name = u["coilName"]
        i = coil.get(name + UNCUT) if u["usedKnives"] == 0 and name + UNCUT in coil else coil[name]
        assert i is not None
        c, set_ = inst.coils[i], tuple(sorted(strips[name].items()))
        g = round(c.weight_g * (1 - (u["rolledWeight"] if u["rolledUp"] else 0) / weight[name]))
        left = c.width_nm - sum(n * inst.orders[o].width_nm for o, n in set_)
        keep = left if left >= 100_000_000 and g * left / c.width_nm >= 500_000 else 0
        runs.append(Run(i, g, set_, keep, max(1, segment_range(inst, i, set_, g, keep)[0])))
    return runs


def ours(raw: dict[str, Any], inst: Instance, seconds: float, workers: int) -> tuple[list[Run], float]:
    """Our plan and the seconds it took, including the repairs when a coil was used uncut and slit at the same time."""
    res = solve(inst, seconds, workers=workers, seed=1)
    took, plan, banned = res.seconds, {r.coil: r for r in res.runs}, set()
    at = {c.id: i for i, c in enumerate(inst.coils)}
    while twice := [(i, at[c.id + UNCUT]) for i, c in enumerate(inst.coils) if i in plan and at.get(c.id + UNCUT) in plan]:
        # give up one form, then the other, plan the groups concerned again and keep the cheaper way
        ways = []
        for lost in twice[0]:
            group = {c for g in clusters(inst) if not set(twice[0]).isdisjoint(g) for c in g}
            again, spent = replan(inst, sorted(group - banned - {lost}), workers)
            took += spent
            new = [r for c, r in plan.items() if c not in group] + again
            ways.append((evaluate(inst, new).total, lost, new))
        _, lost, new = min(ways, key=lambda w: w[0])
        banned.add(lost)
        plan = {r.coil: r for r in new}
    return list(plan.values()), took


def replan(inst: Instance, coils: list[int], workers: int) -> tuple[list[Run], float]:
    orders = sorted({o for c in coils for o in inst.eligible[c]})
    new = {o: i for i, o in enumerate(orders)}
    part = Instance(
        tuple(inst.coils[c] for c in coils),
        tuple(inst.orders[o] for o in orders),
        tuple(tuple(new[o] for o in inst.eligible[c]) for c in coils),
        inst.rules,
    )
    res = solve(part, 3, workers=workers, seed=2)
    runs = [replace(r, coil=coils[r.coil], strips=tuple((orders[o], n) for o, n in r.strips)) for r in res.runs]
    return runs, res.seconds


def best_published(folder: Path, raw: dict[str, Any], inst: Instance) -> list[Run]:
    plans = []
    for kind in ("model", "heuristic", "warm_start"):
        if (file := folder / f"{folder.name}_{kind}_solution.json").is_file():
            plans.append(published(raw, json.loads(file.read_text()), inst))
    return min(plans, key=lambda runs: evaluate(inst, runs).total)


def by_group(inst: Instance, runs: list[Run]) -> list[tuple[int, bool]]:
    out = []
    for g in clusters(inst):
        mine, orders = set(g), {o for c in g for o in inst.eligible[c]}
        ev = evaluate(inst, [r for r in runs if r.coil in mine])
        out.append((ev.total - sum(c for o, c in enumerate(ev.order_cost) if o not in orders), ev.feasible))
    return out


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument("names", nargs="*", default=ALL)
    p.add_argument("--seconds", type=float, default=25)
    p.add_argument("--workers", type=int, default=6)
    a = p.parse_args()
    names = (
        "Instance | Orders | Coils | Seconds | Groups compared | Best published | Coilmin | Difference | Better / equal / worse"
    )
    print(f"| {names} | All groups |\n{'|---' * 10}|")
    for name in a.names:
        raw = json.loads((a.folder / name / f"{name}.json").read_text())
        inst = load(raw)
        theirs = best_published(a.folder / name, raw, inst)
        plan, took = ours(raw, inst, a.seconds, a.workers)
        assert evaluate(inst, plan).feasible
        pairs = [(x, y) for (x, keeps), (y, _) in zip(by_group(inst, theirs), by_group(inst, plan), strict=True) if keeps]
        x, y = (sum(v) / UNIT for v in zip(*pairs, strict=True))
        close = [abs(u - v) <= UNIT for u, v in pairs]
        better = sum(v < u and not c for (u, v), c in zip(pairs, close, strict=True))
        score = f"{better} / {sum(close)} / {len(pairs) - better - sum(close)}"
        groups = f"{len(pairs)} of {len(clusters(inst))}"
        whole = evaluate(inst, plan).total / evaluate(inst, theirs).total
        cells = [name, len(inst.orders), len(raw["sCoils"]), f"{took:.0f}", groups, f"{x:,.0f}", f"{y:,.0f}"]
        cells += [f"{100 * (y / x - 1):+.1f}%", score, f"{100 * (whole - 1):+.1f}%"]
        print("|", " | ".join(map(str, cells)), "|", flush=True)


if __name__ == "__main__":
    main()
