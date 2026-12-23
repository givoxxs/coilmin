"""Instant answers that need no search: price a plan somebody typed in or edited, against a floor proven earlier."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from typing import Any

from .certificate import build, carry_floor
from .compile import Compiled, compile_instance, to_runs
from .domain import CoilRow, Constraints, OrderRow, RunRow, Settings
from .model import Instance
from .pricing import Floor
from .view import plan_view


def floors_of(certificate: dict[str, Any]) -> tuple[Instance, Floor, Floor]:
    """The instance and the two floors a certificate speaks about."""
    inst = Instance.from_json(certificate)
    total, metal = (
        Floor(c["floor"], list(c["prices"]), [list(x) for x in c["levels"]])
        for c in (certificate["claims"]["total"], certificate["claims"]["metal"])
    )
    return inst, total, metal


def check(
    settings: Settings,
    coils: Sequence[CoilRow],
    orders: Sequence[OrderRow],
    constraints: Constraints,
    runs: Sequence[RunRow],
    proven: dict[str, Any] | None = None,
    title: str = "",
    created_at: str = "",
) -> dict[str, Any]:
    """Evaluate `runs` on this data. `proven` is a certificate from an earlier search on similar data; its prices give a floor
    that is recomputed for the current data, so it stays valid even if a rule or a weight has changed since."""
    comp = compile_instance(settings, coils, orders, constraints, title)
    total = metal = None
    if proven is not None and comp.orders:
        old, t, m = floors_of(proven)
        total, metal = carry_floor(old, comp.instance, t, "total"), carry_floor(old, comp.instance, m, "metal")
    return report(comp, runs, total, metal, title, created_at)


def report(
    comp: Compiled, runs: Sequence[RunRow], total: Floor | None, metal: Floor | None, title: str, created_at: str
) -> dict[str, Any]:
    """The same for data that is compiled already, against floors for exactly this data."""
    exact, bad = to_runs(comp, runs)
    view = plan_view(comp, exact, total, metal)
    zero = Floor(0, [0] * len(comp.orders), [[] for _ in comp.coils])
    return {
        "feasible": not view["problems"] and not bad,
        "view": view,
        "run_problems": [asdict(b) for b in bad],
        "issues": [asdict(i) for i in comp.issues],
        "certificate": build(comp, exact, total or zero, metal or zero, title, created_at),
    }
