"""Writes the demo data. Everything here is invented: grades, widths and quantities are typical, no real company is behind them.

The "plan that was run" is simulated. It imitates careful planning by hand: take orders by due date, try some combinations on every
matching coil, keep the one with the least waste, go on to the next order.
"""

from __future__ import annotations

import csv
import random
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))

from coilmin.compile import compile_instance, to_runs
from coilmin.domain import CoilRow, OrderRow, RunRow, Settings
from coilmin.evaluate import evaluate

HERE = Path(__file__).parent
CUSTOMERS = [
    "Tube works A",
    "Tube works B",
    "Shelving Co",
    "Profile Mill",
    "Auto Parts Ltd",
    "Furniture Plant",
    "Drywall Systems",
    "Cable Tray Inc",
]
# grade, finish, thickness, price per kg, coil widths, number of coils, number of orders
MATERIALS = [
    ("S235JR", "pickled", 3.0, 0.92, [1250, 1500], 9, 11),
    ("S235JR", "pickled", 2.0, 0.94, [1000, 1250, 1500], 9, 12),
    ("DC01", "oiled", 1.5, 1.06, [1000, 1219, 1250], 8, 10),
    ("DC01", "oiled", 1.0, 1.10, [1000, 1250], 7, 9),
    ("DX51D Z140", "galvanised", 1.2, 1.21, [1000, 1219, 1250], 8, 11),
    ("DX51D Z140", "galvanised", 0.6, 1.29, [1000, 1200], 6, 7),
    ("S355MC", "pickled", 4.0, 1.02, [1500], 4, 4),
]


def rows(seed: int) -> tuple[list[CoilRow], list[OrderRow]]:
    rng = random.Random(seed)
    coils, orders = [], []
    start = date(2026, 12, 14)
    for grade, finish, t, price, widths, nc, no in MATERIALS:
        for _ in range(nc):
            w = rng.choice(widths)
            kg_per_mm = rng.choice([8.0, 12.0, 14.5, 16.0, 18.0]) * rng.uniform(0.93, 1.03)
            coils.append(
                CoilRow(
                    id=f"C{26000 + len(coils) * 7 + rng.randrange(6)}", grade=grade, thickness_mm=t, width_mm=w,
                    weight_kg=round(w * kg_per_mm / 10) * 10, price_per_kg=round(price * rng.uniform(0.97, 1.03), 3),
                    finish=finish, location=f"{rng.choice('ABCD')}{rng.randint(1, 24):02d}",
                )
            )  # fmt: skip
        supply = sum(c.weight_kg for c in coils[-nc:])
        weights = [rng.choice([2500, 4000, 5000, 6000, 8000, 10000, 12000, 15000]) for _ in range(no)]
        k = min(1.0, 0.62 * supply / sum(weights))
        for kg in weights:
            lo = 60 if t < 3 else 90
            w = rng.choice([rng.randrange(lo, 420), rng.randrange(lo, 240), rng.randrange(lo, 180)])
            orders.append(
                OrderRow(
                    id=f"SO-{7300 + len(orders)}", customer=rng.choice(CUSTOMERS), grade=grade, thickness_mm=t, width_mm=w,
                    weight_kg=max(800, round(kg * k / 100) * 100), finish=finish,
                    max_strip_kg=rng.choice([None, None, round(w * 9 / 50) * 50 or None]),
                    due=start + timedelta(days=rng.randrange(0, 12)), priority=rng.choice(["normal"] * 6 + ["must", "low"]),
                )
            )  # fmt: skip
    # two orders nobody can cut, so the data check has something to say, and one standard width kept for stock
    orders.append(
        OrderRow(
            id="SO-7390",
            customer="Shelving Co",
            grade="S235JR",
            thickness_mm=2.5,
            width_mm=140,
            weight_kg=4000,
            finish="pickled",
            due=start + timedelta(days=3),
        )
    )
    orders.append(
        OrderRow(
            id="SO-7391",
            customer="Profile Mill",
            grade="AISI 304",
            thickness_mm=1.5,
            width_mm=96,
            weight_kg=1500,
            due=start + timedelta(days=5),
        )
    )
    orders.append(
        OrderRow(id="STOCK-60x2", grade="S235JR", thickness_mm=2.0, width_mm=60, weight_kg=6000, finish="pickled", kind="stock")
    )
    return coils, orders


INCH, LB = 25.4, 0.45359237
# the same shop as a service centre in the United States would describe it
US_NAMES = {
    "S235JR": "A1011 CS",
    "DC01": "A1008 CS",
    "DX51D Z140": "A653 CS G60",
    "S355MC": "A1011 HSLAS 50",
    "AISI 304": "304",
    "pickled": "P&O",
    "oiled": "oiled",
    "galvanised": "G60",
    "": "",
}
US_GAUGES = {0.6: 0.024, 1.0: 0.036, 1.2: 0.048, 1.5: 0.06, 2.0: 0.075, 2.5: 0.105, 3.0: 0.12, 4.0: 0.16}
US_WIDTHS = {1000: 36, 1200: 48, 1219: 48, 1250: 48, 1500: 60}


def us_rows(seed: int) -> tuple[list[CoilRow], list[OrderRow]]:
    """The rows of `rows(seed)` with American grades, gauges and widths, strips in sixteenths of an inch, whole pounds."""

    def pounds(kg: float, step: int) -> float:
        return max(step, round(kg / LB / step) * step) * LB

    coils, orders = rows(seed)
    for c in coils:
        w = US_WIDTHS[round(c.width_mm)]
        c.weight_kg = pounds(c.weight_kg * w * INCH / c.width_mm, 10)
        c.width_mm, c.thickness_mm = w * INCH, US_GAUGES[c.thickness_mm] * INCH
        c.grade, c.finish = US_NAMES[c.grade], US_NAMES[c.finish]
        c.price_per_kg = round((c.price_per_kg or 1) * LB, 3) / LB
    for o in orders:
        o.id = o.id.replace("60x2", "2.375x.075")
        o.width_mm = round(o.width_mm / INCH * 16) / 16 * INCH
        o.weight_kg = pounds(o.weight_kg, 100)
        o.max_strip_kg = o.max_strip_kg and pounds(o.max_strip_kg, 100)
        o.thickness_mm = US_GAUGES[o.thickness_mm] * INCH
        o.grade, o.finish = US_NAMES[o.grade], US_NAMES[o.finish]
    return coils, orders


def by_hand(
    settings: Settings, coils: list[CoilRow], orders: list[OrderRow], tries: int = 40, unit_kg: float = 1.0
) -> list[RunRow]:
    """For the most urgent open order, try a few combinations on every matching coil and keep the one with the least waste.
    Part coils are weighed in whole units of `unit_kg`."""
    rng = random.Random(1)
    comp = compile_instance(settings, coils, orders)
    inst = comp.instance
    due = sorted((o for o, row in enumerate(comp.orders) if row.kind == "order"), key=lambda o: (comp.orders[o].due, o))
    got = [0.0] * len(inst.orders)
    free = set(range(len(inst.coils)))
    out: list[RunRow] = []

    def share(c: int, o: int) -> float:
        return inst.orders[o].width_nm / inst.coils[c].width_nm

    for o in due:
        while got[o] < inst.orders[o].min_g:
            best = None
            for ci in sorted(c for c in free if o in inst.eligible[c]):
                c = inst.coils[ci]
                others = [p for p in due if p != o and p in inst.eligible[ci] and got[p] < inst.orders[p].min_g]
                for g in (c.weight_g, (c.weight_g - c.min_return_g) // 2):
                    if g < c.weight_g:
                        g = round(int(g / 1000 / unit_kg) * unit_kg * 1000)
                    if g < c.min_run_g:
                        continue
                    for _ in range(tries):
                        rng.shuffle(others)
                        left, slots, strips = c.cap, c.max_strips - 1, {}  # one place spare for a wide leftover
                        for p in [o, *others]:
                            fit = min(
                                left // inst.orders[p].width_nm, slots, int((inst.orders[p].max_g - got[p]) // (g * share(ci, p)))
                            )
                            n = fit if p != o else rng.randint(1, fit) if fit else 0
                            if n:
                                strips[p] = n
                                left -= n * inst.orders[p].width_nm
                                slots -= n
                        if o not in strips:
                            continue
                        keep = left >= 200_000_000 and g * left / c.width_nm >= inst.rules.min_remnant_g
                        waste = left / c.width_nm * (0.35 if keep else 1.0) + 0.01 * (g < c.weight_g)
                        if best is None or waste < best[0]:
                            best = (waste, ci, g, strips, keep)
            if best is None:
                break
            _, ci, g, strips, keep = best
            free.discard(ci)
            for p, n in strips.items():
                got[p] += n * g * share(ci, p)
            whole = g == inst.coils[ci].weight_g
            rows_ = [{"order": inst.orders[p].id, "count": n} for p, n in sorted(strips.items())]
            out.append(
                RunRow(
                    coil=inst.coils[ci].id,
                    strips=rows_,
                    consumed_kg=None if whole else round(g / 1000 / unit_kg) * unit_kg,
                    keep_remnant=keep,
                )
            )
    runs, bad = to_runs(comp, out)
    ev = evaluate(inst, runs)
    assert not bad and ev.feasible, (bad, ev.problems)
    return out


def write(folder: Path, coils: list[CoilRow], orders: list[OrderRow], plan: list[RunRow], inch: bool) -> None:
    folder.mkdir(parents=True, exist_ok=True)

    def width(mm: float) -> str:
        return f"{mm / INCH:.4f}".rstrip("0").rstrip(".") if inch else f"{mm:g}"

    def weight(kg: float | None) -> str:
        return "" if kg is None else f"{kg / LB:.0f}" if inch else f"{kg:g}"

    wu, mu = ("in", "lb") if inch else ("mm", "kg")

    def save(name: str, head: list[str], body: list[list[object]]) -> None:
        with (folder / name).open("w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows([head, *body])

    save(
        "coils.csv", ["Coil ID", "Grade", "Finish", f"Thickness ({wu})", f"Width ({wu})", f"Weight ({mu})", f"Price per {mu}", "Location"],
        [[c.id, c.grade, c.finish, width(c.thickness_mm), width(c.width_mm), weight(c.weight_kg),
          f"{(c.price_per_kg or 0) * (LB if inch else 1):.{3 if inch else 4}f}", c.location] for c in coils],
    )  # fmt: skip
    save(
        "orders.csv", ["Order", "Customer", "Grade", "Finish", f"Thickness ({wu})", f"Strip width ({wu})", f"Quantity ({mu})",
                       f"Max strip coil ({mu})", "Due date", "Priority", "Type"],
        [[o.id, o.customer, o.grade, o.finish, width(o.thickness_mm), width(o.width_mm), weight(o.weight_kg), weight(o.max_strip_kg),
          o.due or "", o.priority, o.kind] for o in orders],
    )  # fmt: skip
    save(
        "plan_that_was_run.csv", ["Run", "Coil ID", "Order", "Strips", f"Weight used ({mu})", "Leftover kept"],
        [[k + 1, r.coil, s.order, s.count, weight(r.consumed_kg), "yes" if r.keep_remnant else "no"] for k, r in enumerate(plan) for s in r.strips],
    )  # fmt: skip


if __name__ == "__main__":
    coils, orders = rows(5)
    settings = Settings(currency="EUR")
    plan = by_hand(settings, coils, orders)
    write(HERE / "metric", coils, orders, plan, False)
    print(len(coils), "coils,", len(orders), "orders,", len(plan), "runs")
    coils, orders = us_rows(5)
    plan = by_hand(Settings.in_inches(), coils, orders, unit_kg=LB)
    write(HERE / "inch", coils, orders, plan, True)
    print(len(coils), "coils,", len(orders), "orders,", len(plan), "runs")
