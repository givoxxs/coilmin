"""How much better do plans for the demo data get with more time?

    CPUS=7 ./dev.sh python benchmarks/demo.py [metric inch] [--seconds 5 20 60] [--seeds 3] [--workers 7]

Every search starts from nothing. The table shows the middle one of the plans by total cost, and in brackets the least and the
most metal lost.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))
sys.path.insert(0, str(ROOT / "server"))

from coilmin.compile import Compiled, compile_instance, to_runs
from coilmin.domain import CoilRow, OrderRow, RunRow, Settings
from coilmin.search import solve
from coilmin.view import plan_view
from coilmin_server.demo import demo_columns


def load(name: str) -> tuple[Compiled, list[RunRow]]:
    raw = {
        k: json.loads(v)
        for k, v in demo_columns(ROOT / "samples", name).items()
        if k in ("settings", "coils", "orders", "actual")
    }
    coils, orders = [CoilRow.model_validate(c) for c in raw["coils"]], [OrderRow.model_validate(o) for o in raw["orders"]]
    comp = compile_instance(Settings.model_validate(raw["settings"]), coils, orders)
    return comp, [RunRow.model_validate(r) for r in raw["actual"]]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("names", nargs="*", default=["metric", "inch"])
    p.add_argument("--seconds", nargs="+", type=float, default=[5, 20, 60])
    p.add_argument("--seeds", type=int, default=3)
    p.add_argument("--workers", type=int, default=7)
    a = p.parse_args()
    print(
        "| Demo | Seconds | Metal lost, with charge for short orders | Proven floor | Total cost | Orders short | Setups |\n"
        + "|---" * 7
        + "|"
    )
    for name in a.names:
        comp, actual = load(name)
        hand = plan_view(comp, to_runs(comp, actual)[0])["totals"]
        row(name, "by hand (made up)", hand, "", "")
        for seconds in a.seconds:
            views = []
            for seed in range(1, a.seeds + 1):
                res = solve(comp.instance, seconds, workers=a.workers, seed=seed)
                views.append(plan_view(comp, res.runs, res.total_floor, res.metal_floor)["totals"])
            views.sort(key=lambda t: t["total_cost"])
            pcts = [t["metal_pct"] for t in views]
            middle = views[len(views) // 2]
            row(name, f"{seconds:g}", middle, f" ({min(pcts):.2f} to {max(pcts):.2f})", f"{middle['metal_floor_pct']:.2f}%")


def row(name: str, seconds: str, t: dict, spread: str, floor: str) -> None:
    cells = [name, seconds, f"{t['metal_pct']:.2f}%{spread}", floor, f"{t['total_cost']:,.0f}", t["orders_short"], t["setups"]]
    print("|", " | ".join(map(str, cells)), "|", flush=True)


if __name__ == "__main__":
    main()
