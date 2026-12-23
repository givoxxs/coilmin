"""Everything a screen, a slit ticket or a spreadsheet needs to show about a plan, in millimetres, kilograms and money."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from typing import Any

from .compile import Compiled
from .evaluate import Evaluation, evaluate, is_uncut
from .model import Instance, Run
from .pricing import Floor


def pieces(inst: Instance, r: Run) -> list[tuple[str, int | None, int]]:
    """The coil from edge to edge as (kind, order, width_nm). Kinds: edge, strip, remnant, scrap."""
    c = inst.coils[r.coil]
    strips = [("strip", o, inst.orders[o].width_nm) for o, n in r.strips for _ in range(n)]
    strips.sort(key=lambda t: (-t[2], t[1]))
    if is_uncut(inst, r):
        return strips
    trim = c.width_nm - sum(w for *_, w in strips) - r.remnant_nm
    tail = [("remnant", None, r.remnant_nm)] if r.remnant_nm else []
    left, right, extra = trim // 2, trim - trim // 2, 0
    if c.max_edge_nm is not None and trim > 2 * c.max_edge_nm:  # wider than the scrap winder takes: wound as its own strip
        left = right = c.edge_nm
        extra = trim - 2 * c.edge_nm
    if extra:
        tail.append(("scrap", None, extra))
    return [("edge", None, left), *strips, *tail, ("edge", None, right)]


def plan_view(comp: Compiled, runs: Sequence[Run], total: Floor | None = None, metal: Floor | None = None) -> dict[str, Any]:
    inst = comp.instance
    ev = evaluate(inst, runs)
    upc = inst.units_per_currency
    setup_no: dict[tuple, int] = {}
    delivered_by: dict[int, list[int]] = defaultdict(list)
    coils_in: dict[int, int] = defaultdict(int)  # strip coils per order
    used_g: dict[int, int] = defaultdict(int)
    for r in runs:
        used_g[r.coil] += r.consumed_g
    out_runs = []
    trim_g = remnant_g = 0.0
    value = head_tail = 0
    head_tail_kg = 0.0
    weighed: set[int] = set()
    for k, r in enumerate(runs):
        c, row = inst.coils[r.coil], comp.coils[r.coil]
        at = 0
        parts = []
        for kind, o, w in pieces(inst, r):
            kg = r.consumed_g * w / c.width_nm / 1000
            p: dict[str, Any] = {
                "kind": kind,
                "width_mm": w / 1e6,
                "from_mm": at / 1e6,
                "to_mm": (at + w) / 1e6,
                "kg": round(kg, 1),
            }
            at += w
            if o is not None:
                p["order"] = inst.orders[o].id
                p["coil_kg"] = round(kg / r.segments, 1)
            elif kind == "remnant":
                remnant_g += kg * 1000
            else:
                trim_g += kg * 1000
            parts.append(p)
        for o, n in r.strips:
            delivered_by[o].append(k + 1)
            coils_in[o] += n * r.segments
        key = ev.setup_keys[k] if k < len(ev.setup_keys) else (k,)
        value += r.consumed_g * c.cost_rate // 1000
        head_tail += comp.head_tail[r.coil]
        if r.coil not in weighed:  # taken off the weight of a coil once, however often it runs
            weighed.add(r.coil)
            head_tail_kg += row.weight_kg - c.weight_g / 1000
        out_runs.append(
            {
                "n": k + 1,
                "coil": c.id,
                "grade": row.grade,
                "thickness_mm": row.thickness_mm,
                "width_mm": row.width_mm,
                "location": row.location,
                "gross_kg": row.weight_kg,
                "coil_kg": c.weight_g / 1000,
                "consumed_kg": r.consumed_g / 1000,
                "rest_kg": (c.weight_g - used_g[r.coil]) / 1000,
                "whole": r.consumed_g == c.weight_g,
                "keep_remnant": r.remnant_nm > 0,
                "segments": r.segments,
                "setup": setup_no.setdefault(key, len(setup_no) + 1),
                "strips": [{"order": inst.orders[o].id, "count": n} for o, n in r.strips],
                "slots": sum(n for _, n in r.strips) + (r.remnant_nm > 0) + any(p["kind"] == "scrap" for p in parts),
                "max_strips": c.max_strips,
                "pieces": parts,
                "metal_cost": ev.run_metal[k] / upc if k < len(ev.run_metal) else 0,
                "handling_cost": (c.handling_cost - comp.head_tail[r.coil]) / upc,
                "head_tail_cost": comp.head_tail[r.coil] / upc,
            }
        )
    out_orders = []
    for o, od in enumerate(inst.orders):
        row = comp.orders[o]
        got = ev.delivered_lo[o]
        state = (
            "stock"
            if row.kind == "stock"
            else "none"
            if got == 0
            else "short"
            if got < od.min_g - 500  # half a kilo is weighing noise
            else "over"
            if got > od.max_g
            else "ok"
        )
        out_orders.append(
            {
                "id": od.id,
                "customer": row.customer,
                "grade": row.grade,
                "thickness_mm": row.thickness_mm,
                "width_mm": row.width_mm,
                "due": row.due.isoformat() if row.due else None,
                "kind": row.kind,
                "priority": row.priority,
                "target_kg": od.target_g / 1000,
                "min_kg": od.min_g / 1000,
                "max_kg": od.max_g / 1000,
                "delivered_kg": got / 1000,
                "short_kg": ev.short_g[o] / 1000,
                "strip_coils": coils_in[o],
                "runs": delivered_by[o],
                "state": state,
                "cost": ev.order_cost[o] / upc,
            }
        )
    consumed = sum(r.consumed_g for r in runs)
    sold = sum(d for d, row in zip(ev.delivered_lo, comp.orders, strict=True) if row.kind == "order")
    return {
        "currency": inst.currency,
        "runs": out_runs,
        "orders": out_orders,
        "problems": [{"code": p.code, "where": p.where, "message": p.message} for p in ev.problems],
        "totals": _totals(ev, upc, value, head_tail, total, metal)
        | {
            "coils": len(used_g),
            "setups": ev.setups,
            "consumed_kg": consumed / 1000,
            "delivered_kg": sold / 1000,
            "stock_strips_kg": (sum(ev.delivered_lo) - sold) / 1000,
            "trim_kg": round(trim_g / 1000, 1),
            "remnant_kg": round(remnant_g / 1000, 1),
            "head_tail_kg": round(head_tail_kg, 1),
            "returned_kg": sum(inst.coils[c].weight_g - g for c, g in used_g.items()) / 1000,
            "orders_short": sum(x["state"] in ("short", "none") and x["short_kg"] > 0 for x in out_orders),
            "short_kg": sum(ev.short_g) / 1000,
        },
    }


def _totals(ev: Evaluation, upc: int, value: int, head_tail: int, total: Floor | None, metal: Floor | None) -> dict[str, Any]:
    def pct(cost: int) -> float | None:
        return 100 * cost / value if value else None  # a plan that uses no metal has no share to show

    out: dict[str, Any] = {
        "metal_cost": ev.metal / upc,
        "total_cost": ev.total / upc,
        "metal_value": value / upc,
        "metal_pct": pct(ev.metal),
        "breakdown": {
            "trim": ev.trim_cost / upc,
            "remnant": ev.remnant_cost / upc,
            "stock_strips": ev.fill_cost / upc,
            "returned": ev.rest_cost / upc,
            "shortage": sum(ev.order_cost) / upc,
            "head_tail": head_tail / upc,
            "handling": (ev.handling_cost - head_tail) / upc,
            "setup": ev.setup_cost / upc,
        },
    }
    if metal is not None:
        out |= {"metal_floor": metal.value / upc, "metal_floor_pct": pct(metal.value)}
    if total is not None:
        out["total_floor"] = total.value / upc
    return out
