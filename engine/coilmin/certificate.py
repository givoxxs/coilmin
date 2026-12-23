"""Write the certificate of docs/CERTIFICATE.md, and carry a proven floor over to a slightly different instance."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from .compile import Compiled
from .evaluate import evaluate
from .model import FORMAT, VERSION, Instance, Run, run_to_json
from .pricing import Floor, Pricer, floor_value


def build(comp: Compiled, runs: Sequence[Run], total: Floor, metal: Floor, title: str, created_at: str) -> dict[str, Any]:
    """The certificate for this plan. Extra keys (`info`, `left_out`, `forbidden_pairs`) are for people; checkers ignore them."""
    inst = comp.instance
    ev = evaluate(inst, runs)
    if ev.feasible and (total.value > ev.total or metal.value > ev.metal):
        raise AssertionError("a feasible plan costs less than its proven floor: the bound or the evaluator is wrong")
    base = inst.to_json()
    out = {"format": FORMAT, "version": VERSION, "created_at": created_at, **base, "title": title}
    out["plan"] = {"runs": [run_to_json(r) for r in runs]}
    out["claims"] = {
        name: {"cost": cost, "floor": f.value, "prices": list(f.prices), "levels": [list(c) for c in f.cuts]}
        for name, cost, f in (("total", ev.total, total), ("metal", ev.metal, metal))
    }
    out["info"] = {
        "coils": [{"grade": c.grade, "thickness_mm": c.thickness_mm, "gross_kg": c.weight_kg} for c in comp.coils],
        "orders": [{"grade": o.grade, "thickness_mm": o.thickness_mm, "kind": o.kind} for o in comp.orders],
    }
    out["left_out"] = [
        *({"scope": i.scope, "id": i.id, "code": i.code, "reason": i.message} for i in comp.issues if i.level == "error"),
        *({"scope": scope, "id": id, "code": "set_aside", "reason": "set aside by the planner"} for scope, id in comp.aside),
    ]
    out["forbidden_pairs"] = comp.forbidden
    return out


def refloor(inst: Instance, floor: Floor, kind: str, locked_runs: Sequence[Run] = ()) -> Floor:
    """Recompute a floor from known prices and levels, for example after a rule or a weight changed. Always valid."""
    pricer = Pricer(inst, 1)
    for i, cuts in enumerate(floor.cuts):
        if inst.eligible[i]:
            pricer.set_cuts(i, cuts)
    priced = pricer.price(floor.prices, [i for i, c in enumerate(inst.coils) if not c.locked and inst.eligible[i]], top=1)
    value = floor_value(inst, floor.prices, priced, pricer, kind, locked_runs)
    return Floor(max(0, value), list(floor.prices), [pricer.cuts(i) for i in range(len(inst.coils))])


def carry_floor(old: Instance, new: Instance, floor: Floor, kind: str) -> Floor:
    """Reuse prices proven on `old` for `new`, matching coils and orders by id. Unknown orders are priced at zero."""
    # the unit of money gets ten times larger or smaller when a price passes a power of ten
    price = {o.id: p * new.units_per_currency // old.units_per_currency for o, p in zip(old.orders, floor.prices, strict=True)}
    cuts = {c.id: k for c, k in zip(old.coils, floor.cuts, strict=True)}
    guess = Floor(0, [price.get(o.id, 0) for o in new.orders], [list(cuts.get(c.id, [])) for c in new.coils])
    return refloor(new, guess, kind)
